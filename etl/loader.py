"""Batch upserts into MySQL via INSERT ... ON DUPLICATE KEY UPDATE.

The classic VALUES(col) form is used (not the 8.0.19 row-alias) so PyMySQL's
executemany can rewrite each group of rows into a single multi-row INSERT.

Resilient to flaky remote/cloud databases AND to six runners writing at once:
each batch is its OWN transaction, rows are ordered so concurrent writers take
locks in the same sequence, and the batch is retried with jittered backoff.
Because the upserts are idempotent, retrying a batch — even one that may have
partially committed — is always safe.
"""
from __future__ import annotations

import os
import random
import sys
import time
from collections import Counter
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import bindparam, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import OperationalError

# Retryable MySQL errors, split by what they MEAN — the right response differs,
# and treating them alike is what made the deadlocks fatal.
#
# Connection-level: the socket is gone. Every pooled connection is dead, so the
# pool has to be thrown away before a retry can possibly succeed.
#   2013 Lost connection during query · 2006 Server has gone away · 1053 Shutdown
_CONNECTION_LOST = {2013, 2006, 1053}

# Lock-level: the connection is perfectly healthy and MySQL has ALREADY rolled
# our transaction back — that is how it breaks the cycle. Only one thing is
# needed here: wait, then try again.
# Disposing the pool for these would be actively harmful, since six parallel
# runners would then all reconnect at once on top of the contention that caused
# the deadlock in the first place.
#   1213 Deadlock found · 1205 Lock wait timeout exceeded
_LOCK_CONTENTION = {1213, 1205}

_RETRYABLE = _CONNECTION_LOST | _LOCK_CONTENTION

# How often the loader reports throughput on stderr during a long write.
HEARTBEAT_SECONDS = 30


def _mysql_errno(exc: BaseException) -> int | None:
    """The numeric MySQL error code inside a wrapped driver exception, if any."""
    orig = getattr(exc, "orig", None)
    args = getattr(orig, "args", None)
    if args and isinstance(args[0], int):
        return args[0]
    return None


def _lock_ordered(rows: list[dict], key_cols: tuple[str, ...]) -> list[dict]:
    """Sort a batch by its conflict key so every writer locks in one order.

    This is the fix that stops deadlocks happening, rather than surviving them.
    InnoDB locks each affected index entry as the multi-row INSERT walks the
    batch. If one runner's batch reaches barcode X then Y while another reaches
    Y then X, each holds what the other needs and MySQL kills one with 1213.
    Sorting on the unique key gives every runner the same acquisition order, so
    the cycle cannot form — the later writer simply waits.

    Retries below are still needed for the cases ordering cannot cover (gap
    locks, and contention with the price/store writers), but they stop being the
    load-bearing part.
    """
    # (is-not-None, value) keeps NULLs from being compared against real values;
    # within a single column the types are homogeneous, so this is total.
    return sorted(rows, key=lambda r: tuple((r.get(c) is not None, r.get(c)) for c in key_cols))

_STORE_UPSERT = text(
    """
    INSERT INTO stores
        (chain_id, chain_name, sub_chain_id, store_code,
         store_name, address, city, zip_code)
    VALUES
        (:chain_id, :chain_name, :sub_chain_id, :store_code,
         :store_name, :address, :city, :zip_code)
    ON DUPLICATE KEY UPDATE
        chain_name = VALUES(chain_name),
        store_name = VALUES(store_name),
        address    = VALUES(address),
        city       = VALUES(city),
        zip_code   = VALUES(zip_code)
    """
)

_PRODUCT_UPSERT = text(
    """
    INSERT INTO products
        (barcode, name, manufacturer, unit_qty, quantity, unit_of_measure, is_weighted)
    VALUES
        (:barcode, :name, :manufacturer, :unit_qty, :quantity, :unit_of_measure, :is_weighted)
    ON DUPLICATE KEY UPDATE
        name            = VALUES(name),
        -- COALESCE, not a plain overwrite. The same barcode arrives once per
        -- branch and the branches disagree about the OPTIONAL fields: measured
        -- on Rami Levy, unit_of_measure differs across repeats of the same
        -- product in 35% of cases, manufacturer in 6% — almost always because
        -- one branch simply omits what another supplies. `= VALUES(col)` let
        -- whichever branch happened to come last wipe a real value with NULL.
        manufacturer    = COALESCE(VALUES(manufacturer), manufacturer),
        unit_qty        = COALESCE(VALUES(unit_qty), unit_qty),
        quantity        = COALESCE(VALUES(quantity), quantity),
        unit_of_measure = COALESCE(VALUES(unit_of_measure), unit_of_measure),
        is_weighted     = VALUES(is_weighted)
    """
)

_PRICE_UPSERT = text(
    """
    INSERT INTO prices
        (product_id, store_id, price, unit_price, allow_discount,
         item_status, price_update_time)
    VALUES
        (:product_id, :store_id, :price, :unit_price, :allow_discount,
         :item_status, :price_update_time)
    ON DUPLICATE KEY UPDATE
        price             = VALUES(price),
        unit_price        = VALUES(unit_price),
        allow_discount    = VALUES(allow_discount),
        item_status       = VALUES(item_status),
        price_update_time = VALUES(price_update_time)
    """
)

_SELECT_IDS_BY_BARCODE = text("SELECT id, barcode FROM products WHERE barcode IN :bcs").bindparams(
    bindparam("bcs", expanding=True)
)

# Staging table for the bulk-merge path. Column types mirror `prices` exactly so
# the merge needs no casts — but it deliberately carries NO unique key, NO
# secondary index and NO foreign keys. That is the entire point: staged inserts
# are append-only and never probe an index that is too big to stay cached, so
# only the merge pays for index maintenance.
# `seq` exists purely to slice the merge into bounded transactions.
_PRICES_STAGE_DDL = """
    CREATE TEMPORARY TABLE {stage} (
      seq               BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
      product_id        INT UNSIGNED    NOT NULL,
      store_id          INT UNSIGNED    NOT NULL,
      price             DECIMAL(10,2)   NOT NULL,
      unit_price        DECIMAL(10,2)   NULL,
      allow_discount    TINYINT(1)      NOT NULL DEFAULT 1,
      item_status       VARCHAR(20)     NULL,
      price_update_time DATETIME        NULL
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
"""

_PRICE_COLUMNS = (
    "product_id", "store_id", "price", "unit_price",
    "allow_discount", "item_status", "price_update_time",
)
_PRICE_UPDATE_COLUMNS = (
    "price", "unit_price", "allow_discount", "item_status", "price_update_time",
)

# ── What is already saved ───────────────────────────────────────────────────
# TiDB Cloud bills every request, and an upsert is billed even when it changes
# nothing: each row is looked up through a unique index and locked. A nightly
# load repeats almost everything from the night before, and on 2026-12-24 that
# used up the month's free quota and closed the database. Reading a branch back
# in one scan is far cheaper, so only rows that differ are sent.

# `price_update_time` is left out: nothing reads it, and some chains stamp a new
# time on every row every day, which would make each row look changed.
_PRICE_COMPARED = (("price", 2), ("unit_price", 2), ("allow_discount", 0), ("item_status", None))
_PRODUCT_OPTIONAL = (
    ("manufacturer", None), ("unit_qty", None), ("quantity", 3), ("unit_of_measure", None),
)

_SELECT_BRANCH_PRICES = text(
    "SELECT product_id, price, unit_price, allow_discount, item_status "
    "FROM prices WHERE store_id = :store"
)
_SELECT_SAVED_PRODUCTS = text(
    "SELECT barcode, name, manufacturer, unit_qty, quantity, unit_of_measure, is_weighted "
    "FROM products WHERE barcode IN :bcs"
).bindparams(bindparam("bcs", expanding=True))


def as_saved(value, places: int | None):
    """`value` as its column would return it, so equal means "nothing to write".

    `places` is the column's number of decimals, or None for text and dates.
    """
    if value is None or places is None:
        return value
    return Decimal(str(int(value) if isinstance(value, bool) else value)).quantize(
        Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP
    )


def fingerprint(values, places) -> int:
    """A 64-bit stand-in for a row: a big chain keeps 1.7M of them in memory."""
    return hash(tuple(as_saved(v, p) for v, p in zip(values, places)))


# Small inputs take the plain path — creating and dropping a table costs more
# than the merge saves.
_UPSERTS = {"prices": _PRICE_UPSERT}

# Recompute `products.availability` for exactly the products this chain just
# staged, entirely server-side.
#
# The `WHERE p.availability <> t.n` is not an optimisation, it is the whole
# point. Blind-updating every row would rewrite ~235k product rows per chain per
# night, and rewriting a row that carries a FULLTEXT index is what generated the
# 34.6M tombstones that made search take 20 seconds. Only genuine changes are
# written, so a night where nothing moved writes nothing.
_REFRESH_AVAILABILITY = """
    UPDATE products p
    JOIN (
        SELECT pr.product_id AS pid, COUNT(DISTINCT pr.store_id) AS n
        FROM prices pr
        WHERE pr.product_id IN (SELECT DISTINCT product_id FROM {stage})
        GROUP BY pr.product_id
    ) t ON t.pid = p.id
    SET p.availability = t.n
    WHERE p.availability <> t.n
"""


class Loader:
    """DB writer with per-batch transactions, deterministic lock ordering and
    jittered retry — built for a flaky WAN to a cloud DB *and* for six matrix
    runners upserting the same national barcodes at the same moment."""

    def __init__(
        self,
        engine: Engine,
        batch_size: int = 250,
        max_retries: int = 12,
        retry_base_delay: float = 1.0,
        retry_max_delay: float = 60.0,
    ):
        # READ COMMITTED, and only for this engine's connections.
        #
        # Sorting each batch fixes the order locks are taken in, which kills the
        # record-lock deadlocks. It cannot touch the other source: under
        # REPEATABLE READ, InnoDB also takes GAP locks around the index range an
        # INSERT ... ON DUPLICATE KEY UPDATE walks, and two writers can deadlock
        # on gaps while their record order is perfectly consistent. READ
        # COMMITTED does not take gap locks.
        #
        # Measured, 10 writers × 25,000 shared barcodes, three runs each:
        #     REPEATABLE READ  107 / 134 / 143 deadlock retries
        #     READ COMMITTED     0 /   0 /   0
        #
        # `execution_options` returns a shallow copy sharing the same pool, so
        # this applies to the loader without changing isolation for the API.
        self.engine = engine.execution_options(isolation_level="READ COMMITTED")
        # TiDB takes a different price path — see `stage_prices`. The staging
        # merge exists to spare MySQL's InnoDB buffer pool; TiDB has none to
        # spare, and its temporary tables live in server memory instead.
        url = getattr(engine, "url", None)
        self.is_tidb = (getattr(url, "host", None) or "").lower().endswith(".tidbcloud.com")
        self.batch_size = batch_size
        self.max_retries = max_retries
        self.retry_base_delay = retry_base_delay
        self.retry_max_delay = retry_max_delay
        self._stage = None
        # Heartbeat state. A giant chain writes for tens of minutes with nothing
        # on stdout, so a run that is merely slow is indistinguishable from one
        # wedged in a retry loop — that ambiguity cost an hour of watching
        # Shufersal do nothing visible. Progress goes to etl_jobs, but nobody
        # reading CI logs can see that table.
        self._beat_at = time.monotonic()
        self._rows_since_beat = 0
        # Per-table, not one running total: the tables are written interleaved,
        # so a single counter labelled with whichever operation happened to be
        # current reports a number that belongs to all three.
        self.rows_written: Counter[str] = Counter()
        self._retries_total = 0
        # store_id → {product_id: fingerprint}, filled on a branch's first row.
        self._saved_prices: dict[int, dict[int, int]] = {}

    def _beat(self, what: str, force: bool = False) -> None:
        """Emit a throughput line at most every HEARTBEAT_SECONDS."""
        now = time.monotonic()
        elapsed = now - self._beat_at
        if not force and elapsed < HEARTBEAT_SECONDS:
            return
        if self._rows_since_beat or force:
            rate = self._rows_since_beat / elapsed if elapsed > 0 else 0.0
            print(
                f"  · {what}: {self.rows_written[what]:,} rows "
                f"({rate:,.0f}/s overall, {self._retries_total} retries so far)",
                file=sys.stderr,
                flush=True,
            )
        self._beat_at = now
        self._rows_since_beat = 0

    def write_summary(self) -> str:
        """One line naming what actually went to each table."""
        return " · ".join(f"{k}: {v:,}" for k, v in sorted(self.rows_written.items())) or "no writes"

    def _backoff(self, attempt: int) -> float:
        """Exponentially growing wait, randomised across its upper half.

        Plain exponential backoff is the wrong tool when the contention is
        BETWEEN six GitHub runners: they fail at the same moment, wait the same
        interval, and collide again on the same rows — the retries themselves
        become the thundering herd. Randomising the interval is what actually
        staggers them.

        Jittering only the upper half (rather than [0, window]) keeps a floor
        under every wait, so a hot batch cannot spin through its whole retry
        budget in a few milliseconds.
        """
        window = min(self.retry_base_delay * (2**attempt), self.retry_max_delay)
        return random.uniform(window / 2, window)

    def _with_retry(self, operation, what: str, *, reconnect: bool = True):
        """Run `operation()`, retrying the DB failures that are worth retrying.

        No explicit rollback appears here because `_commit_batch` always owns a
        transaction context. Its context manager rolls back before the error
        reaches this retry loop, including when it is using the staging
        session's pinned connection.
        """
        for attempt in range(self.max_retries + 1):  # 1 initial try + max_retries
            try:
                return operation()
            except OperationalError as exc:
                errno = _mysql_errno(exc)
                if errno not in _RETRYABLE or attempt >= self.max_retries:
                    raise

                if errno in _CONNECTION_LOST:
                    # Dead socket: the pool holds unusable connections. Drop it.
                    # NOT done for lock errors — see _LOCK_CONTENTION above.
                    self.engine.dispose()
                    # A MySQL temporary table belongs to one physical session.
                    # Reconnecting a pinned staging operation would produce a
                    # new session with an empty namespace, so the only safe
                    # recovery is to fail the chain and rerun it from its file.
                    if not reconnect:
                        raise

                self._retries_total += 1
                delay = self._backoff(attempt)
                kind = "deadlock/lock wait" if errno in _LOCK_CONTENTION else "connection lost"
                print(
                    f"  ! {kind} ({errno}) during {what} — retry "
                    f"{attempt + 1}/{self.max_retries} in {delay:.1f}s",
                    file=sys.stderr,
                )
                time.sleep(delay)

    def run_with_retry(self, operation, what: str = "statement"):
        """Public entry point for callers that own their SQL but want this
        module's deadlock handling — `etl.canonical` writes canonical_products
        and product_map from every chain at once and needs exactly the same
        protection."""
        return self._with_retry(operation, what)

    def _commit_batch(
        self,
        sql,
        params: dict | list[dict],
        *,
        connection: Connection | None = None,
    ) -> None:
        if connection is None:
            # A fresh connection from the pool (pre-ping) + its own short
            # transaction. `begin()` commits on clean exit and rolls back on
            # any exception.
            with self.engine.begin() as conn:
                conn.execute(sql, params)
            return

        # Staging pins one physical connection because MySQL TEMPORARY tables
        # are session-scoped. Keep the transaction bounded to this one batch:
        # one transaction around a million-row full file would retain locks and
        # undo data for the entire parse, defeating the streaming design.
        with connection.begin():
            connection.execute(sql, params)

    def _executemany(self, sql, rows: list[dict], key_cols: tuple[str, ...], what: str) -> None:
        rows = _lock_ordered(rows, key_cols)
        for i in range(0, len(rows), self.batch_size):
            batch = rows[i : i + self.batch_size]
            self._with_retry(lambda b=batch: self._commit_batch(sql, b), what)
            self.rows_written[what] += len(batch)
            self._rows_since_beat += len(batch)
            self._beat(what)

    def upsert_many(self, sql, rows: list[dict], key_cols: tuple[str, ...], what: str) -> None:
        """Run any batched write with this module's protections.

        `etl.promotions` writes promotions and promotion_items and had none of
        them: no lock ordering, no READ COMMITTED, no retry, and — worst — every
        batch inside ONE transaction, so a big chain held locks on all its rows
        at once. Everything that writes concurrently should come through here.
        """
        self._executemany(sql, rows, key_cols, what)

    # ── staging-table bulk merge ─────────────────────────────────────────────
    #
    # Prices arrive as a stream of ~5,000-row chunks, so the merge cannot be a
    # per-call decision: staging only pays off if the WHOLE chain lands in one
    # unindexed table and is merged once. Hence an explicit session —
    # stage_begin / stage_add per chunk / stage_commit at the end of the chain.
    def _stage_name(self, target: str) -> str:
        """A readable name for a connection-local staging table.

        The table is TEMPORARY, so identical process IDs on separate GitHub
        runners cannot collide in Railway's shared schema. The pid remains in
        the name only to make database diagnostics easy to correlate with logs.
        """
        return f"_stage_{target}_{os.getpid()}"

    def stage_begin(
        self, target: str, ddl: str, columns: tuple[str, ...], key_cols: tuple[str, ...]
    ) -> None:
        """Create a staging table and pin its MySQL session for the whole chain."""
        if self._stage is not None:
            raise RuntimeError("a staging session is already active")

        stage = self._stage_name(target)
        insert = text(
            f"INSERT INTO {stage} ({', '.join(columns)}) "
            f"VALUES ({', '.join(':' + c for c in columns)})"
        )

        def setup() -> Connection:
            conn = self.engine.connect()
            try:
                # A pooled physical connection can retain a temporary table if
                # a previous loader was interrupted before cleanup. Both setup
                # statements run on the connection that all later work uses.
                self._commit_batch(
                    text(f"DROP TEMPORARY TABLE IF EXISTS {stage}"), {}, connection=conn
                )
                self._commit_batch(text(ddl.format(stage=stage)), {}, connection=conn)
                return conn
            except BaseException:
                conn.close()
                raise

        connection = self._with_retry(setup, "staging setup")
        self._stage = {
            "target": target,
            "table": stage,
            "columns": columns,
            "key_cols": key_cols,
            "count": 0,
            "insert": insert,
            "connection": connection,
        }

    def stage_add(self, rows: list[dict], what: str) -> None:
        """Append a chunk to the staging table.

        These inserts are the cheap part: the staging table has no unique key,
        no secondary index and no foreign keys, so they are append-only and
        never probe an index too large to stay cached. That is the whole reason
        this path exists.
        """
        if not rows:
            return
        st = self._stage
        rows = _lock_ordered(rows, st["key_cols"])
        for i in range(0, len(rows), self.batch_size):
            batch = rows[i : i + self.batch_size]
            self._with_retry(
                lambda b=batch: self._commit_batch(
                    st["insert"], b, connection=st["connection"]
                ),
                f"{what} (staging)",
                reconnect=False,
            )
            st["count"] += len(batch)
            self._rows_since_beat += len(batch)
            self._beat(f"{what} (staging)")

    def stage_commit(
        self, update_cols: tuple[str, ...], what: str, post_merge: tuple[str, ...] = ()
    ) -> None:
        """Merge the staged rows into the target, then drop the staging table.

        The merge is sliced on the staging primary key rather than run as one
        statement over the whole table. A single INSERT ... SELECT of 1.3M rows
        is one transaction with an enormous undo log holding locks for minutes —
        the same long-transaction mistake that made the promotion writes
        deadlock. Sliced, each transaction is bounded, and the rows still never
        cross the WAN a second time: the server reads its own table.
        """
        st = self._stage
        stage, target, columns = st["table"], st["target"], st["columns"]
        connection = st["connection"]
        total = st["count"]
        try:
            if total:
                merge = text(
                    f"INSERT INTO {target} ({', '.join(columns)}) "
                    f"SELECT {', '.join(columns)} FROM {stage} "
                    "WHERE seq BETWEEN :lo AND :hi "
                    # Walk the target's unique index in order within each slice
                    # instead of jumping around it — the whole reason the target
                    # index thrashes is random access into pages that are not
                    # cached.
                    f"ORDER BY {', '.join(st['key_cols'])} "
                    "ON DUPLICATE KEY UPDATE "
                    + ", ".join(f"{c} = VALUES({c})" for c in update_cols)
                )
                step = max(self.batch_size, 1)
                for lo in range(1, total + 1, step):
                    hi = lo + step - 1
                    self._with_retry(
                        lambda a=lo, b=hi: self._commit_batch(
                            merge, {"lo": a, "hi": b}, connection=connection
                        ),
                        what,
                        reconnect=False,
                    )
                    done = min(step, total - lo + 1)
                    self.rows_written[what] += done
                    self._rows_since_beat += done
                    self._beat(what)
            # Anything that needs the staged rows must run BEFORE the drop.
            for stmt in post_merge:
                self._with_retry(
                    lambda q=stmt: self._commit_batch(
                        text(q.format(stage=stage)), {}, connection=connection
                    ),
                    f"{what} (post-merge)",
                    reconnect=False,
                )
        finally:
            # Never leave one behind: it is invisible to the app and would
            # quietly consume the buffer pool this path exists to protect.
            self._stage = None
            try:
                self._commit_batch(
                    text(f"DROP TEMPORARY TABLE IF EXISTS {stage}"), {}, connection=connection
                )
            except Exception as exc:  # noqa: BLE001 — cleanup must not mask a real error
                print(f"  ! could not drop {stage}: {exc}", file=sys.stderr)
            finally:
                connection.close()

    def upsert_stores(self, rows: list[dict]) -> None:
        self._executemany(
            _STORE_UPSERT, rows, ("chain_id", "sub_chain_id", "store_code"), "stores upsert"
        )

    def upsert_products(self, rows: list[dict]) -> None:
        # The hot one: every chain re-inserts the same national barcodes.
        self._executemany(_PRODUCT_UPSERT, rows, ("barcode",), "products upsert")

    def upsert_prices(self, rows: list[dict]) -> None:
        """Direct upsert — used when not streaming through a staging session."""
        self._executemany(_PRICE_UPSERT, rows, ("product_id", "store_id"), "prices upsert")

    def _read(self, stmt, params: dict, what: str) -> list:
        def op():
            with self.engine.connect() as conn:
                return conn.execute(stmt, params).all()

        return self._with_retry(op, what)

    def changed_prices(self, rows: list[dict]) -> list[dict]:
        """The rows whose price is new or differs from what is saved.

        What is returned counts as saved from here on, so the caller must write
        it. A failed write ends the chain's load, and the next one reads again.
        """
        places = [p for _, p in _PRICE_COMPARED]
        out = []
        for row in rows:
            store = row["store_id"]
            saved = self._saved_prices.get(store)
            if saved is None:
                saved = self._saved_prices[store] = {
                    pid: fingerprint(values, places)
                    for pid, *values in self._read(
                        _SELECT_BRANCH_PRICES, {"store": store}, "saved prices"
                    )
                }
            now = fingerprint([row[c] for c, _ in _PRICE_COMPARED], places)
            if saved.get(row["product_id"]) != now:
                saved[row["product_id"]] = now
                out.append(row)
        return out

    def changed_products(self, rows: list[dict]) -> list[dict]:
        """The products the upsert would really change.

        Mirrors _PRODUCT_UPSERT: the name and the weighted flag are overwritten,
        and an optional field that is missing here keeps its saved value.
        """
        saved = {}
        for i in range(0, len(rows), self.batch_size):
            chunk = [r["barcode"] for r in rows[i : i + self.batch_size]]
            for r in self._read(_SELECT_SAVED_PRODUCTS, {"bcs": chunk}, "saved products"):
                saved[r.barcode] = r

        def differs(row: dict) -> bool:
            old = saved.get(row["barcode"])
            if old is None or old.name != row["name"]:
                return True
            if bool(old.is_weighted) != bool(row["is_weighted"]):
                return True
            return any(
                row[c] is not None and as_saved(row[c], p) != as_saved(getattr(old, c), p)
                for c, p in _PRODUCT_OPTIONAL
            )

        return [r for r in rows if differs(r)]

    def mark_stores_seen(self, store_ids, slice_size: int = 500) -> None:
        """Stamp `stores.last_seen_at` for the branches a chain's price file listed.

        Called once the chain's prices are in, never mid-chain: a load that
        dies halfway must leave the previous stamps alone, or half the chain's
        live branches would look retired. The app hides branches the chain's
        latest load did not list (services/store_filters.py).
        """
        ids = sorted(set(store_ids))
        stmt = text("UPDATE stores SET last_seen_at = NOW() WHERE id IN :ids").bindparams(
            bindparam("ids", expanding=True)
        )
        for i in range(0, len(ids), slice_size):
            chunk = ids[i : i + slice_size]
            self._with_retry(
                lambda c=chunk: self._commit_batch(stmt, {"ids": c}), "stores last_seen"
            )

    def refresh_availability(self, product_ids, slice_size: int = 500) -> None:
        """Recompute `products.availability` for these products, in slices.

        The staging path does this in ONE statement joined to the staging
        table. On TiDB Cloud's free tier that statement hash-joined a full scan
        of `products` and was killed with 8176 (tidb-server memory limit) once
        several chains ran it at once — and the instance-wide memory pressure
        then stalled every other writer until their reads timed out.

        Sliced, each statement touches at most `slice_size` products, reaches
        them by primary key, and counts stores through the
        (product_id, store_id) unique index. Same result, bounded memory, and
        every slice is its own retryable transaction. `availability <> n` keeps
        it from rewriting unchanged rows (see _REFRESH_AVAILABILITY).
        """
        ids = sorted(set(product_ids))
        stmt = text(
            """
            UPDATE products p
            JOIN (
                SELECT product_id AS pid, COUNT(DISTINCT store_id) AS n
                FROM prices
                WHERE product_id IN :ids
                GROUP BY product_id
            ) t ON t.pid = p.id
            SET p.availability = t.n
            WHERE p.id IN :ids AND p.availability <> t.n
            """
        ).bindparams(bindparam("ids", expanding=True))
        for i in range(0, len(ids), slice_size):
            chunk = ids[i : i + slice_size]
            self._with_retry(
                lambda c=chunk: self._commit_batch(stmt, {"ids": c}),
                "availability refresh",
            )

    def record_price_history(self, store_ids, product_ids, slice_size: int = 500) -> int:
        """Append today's chain-level price to `price_history` where it moved.

        For every product this chain priced, the chain's MIN/MAX price and
        branch count are taken over the branches its file listed (`store_ids`),
        compared with the latest history row for that product + chain, and
        written only when min or max changed, or when there is no history yet.
        A night where nothing moved therefore writes nothing.

        Bounded like `refresh_availability`, because TiDB's free tier kills any
        statement that outgrows its memory quota (8176): each slice is two
        small indexed reads and one upsert of at most `slice_size` × chains
        rows, every one its own retryable transaction. `observed_on` is the
        server's CURRENT_DATE and the upsert is keyed on it, so a same-day
        rerun overwrites that day's row instead of adding a second one.

        Returns the number of history rows written.
        """
        sids = sorted(set(store_ids))
        pids = sorted(set(product_ids))
        if not sids or not pids:
            return 0

        current_sql = text(
            """
            SELECT pr.product_id, s.chain_id,
                   MIN(pr.price) AS min_price, MAX(pr.price) AS max_price,
                   COUNT(*) AS store_count
            FROM prices pr
            JOIN stores s ON s.id = pr.store_id
            WHERE pr.store_id IN :sids AND pr.product_id IN :pids
            GROUP BY pr.product_id, s.chain_id
            """
        ).bindparams(bindparam("sids", expanding=True), bindparam("pids", expanding=True))
        latest_sql = text(
            """
            SELECT h.product_id, h.chain_id, h.min_price, h.max_price
            FROM price_history h
            JOIN (
                SELECT product_id, chain_id, MAX(observed_on) AS d
                FROM price_history
                WHERE product_id IN :pids AND chain_id IN :cids
                GROUP BY product_id, chain_id
            ) m ON m.product_id = h.product_id
               AND m.chain_id = h.chain_id
               AND m.d = h.observed_on
            """
        ).bindparams(bindparam("pids", expanding=True), bindparam("cids", expanding=True))
        upsert_sql = text(
            """
            INSERT INTO price_history
                (product_id, chain_id, observed_on, min_price, max_price, store_count)
            VALUES
                (:product_id, :chain_id, :observed_on, :min_price, :max_price, :store_count)
            ON DUPLICATE KEY UPDATE
                min_price   = VALUES(min_price),
                max_price   = VALUES(max_price),
                store_count = VALUES(store_count)
            """
        )

        def read(stmt, params):
            def op():
                with self.engine.connect() as conn:
                    return [tuple(r) for r in conn.execute(stmt, params)]

            return op

        # The SERVER's date, read once and bound as a parameter. Writing
        # CURRENT_DATE inside VALUES (...) looks equivalent but is not: PyMySQL
        # only rewrites executemany into one multi-row INSERT when VALUES holds
        # nothing but placeholders, so it silently fell back to one round trip
        # per row — 13 rows/s against TiDB, measured.
        today = self._with_retry(read(text("SELECT CURRENT_DATE"), {}), "price history (date)")[0][0]

        written = 0
        what = "price history"
        for i in range(0, len(pids), slice_size):
            chunk = pids[i : i + slice_size]
            current = self._with_retry(
                read(current_sql, {"sids": sids, "pids": chunk}), f"{what} (current)"
            )
            if not current:
                continue
            chains = sorted({chain for _, chain, *_ in current})
            latest = {
                (pid, chain): (lo, hi)
                for pid, chain, lo, hi in self._with_retry(
                    read(latest_sql, {"pids": chunk, "cids": chains}), f"{what} (latest)"
                )
            }
            rows = [
                {
                    "product_id": pid,
                    "chain_id": chain,
                    "observed_on": today,
                    "min_price": lo,
                    "max_price": hi,
                    "store_count": min(int(n), 65535),
                }
                for pid, chain, lo, hi, n in current
                if latest.get((pid, chain)) != (lo, hi)
            ]
            if not rows:
                continue
            rows = _lock_ordered(rows, ("product_id", "chain_id"))
            for j in range(0, len(rows), self.batch_size):
                batch = rows[j : j + self.batch_size]
                self._with_retry(lambda b=batch: self._commit_batch(upsert_sql, b), what)
                written += len(batch)
                self.rows_written[what] += len(batch)
                self._rows_since_beat += len(batch)
                self._beat(what)
        return written

    def load_store_map(self) -> dict[tuple[str, str], int]:
        """{(chain_id, store_code): store_id} — store_code already normalized."""

        def op():
            with self.engine.connect() as conn:
                rows = conn.execute(text("SELECT id, chain_id, store_code FROM stores"))
                return {(chain_id, store_code): sid for sid, chain_id, store_code in rows}

        return self._with_retry(op, "load_store_map")

    def load_product_ids(self, barcodes: list[str]) -> dict[str, int]:
        """{barcode: product_id} for the requested barcodes (queried in batches)."""
        out: dict[str, int] = {}
        for i in range(0, len(barcodes), self.batch_size):
            chunk = barcodes[i : i + self.batch_size]

            def op(c=chunk):
                with self.engine.connect() as conn:
                    return list(conn.execute(_SELECT_IDS_BY_BARCODE, {"bcs": c}))

            for pid, barcode in self._with_retry(op, "load_product_ids"):
                out[barcode] = pid
        return out

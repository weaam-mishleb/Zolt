"""Load the price-transparency PROMOTION feed into promotions / promotion_items.

The promotion feed is far less uniform than the price feed: the 28 promo files
in the dataset fall into THREE incompatible families (ITEMS / GROUPS / FLAT).
Format handling therefore lives in `etl.promo_formats`; this module owns only
the streaming, resolution and upsert machinery, and is format-agnostic.

Prerequisite: `python -m etl.canonical` must have populated product_map —
promotion items are linked by canonical_id, which is what lets a promotion
published against one chain's barcode apply to the same product elsewhere.

Run:
    python -m etl.promotions --chains shufersal
    python -m etl.promotions --full            # promo_full_file_*.csv
"""
from __future__ import annotations

import argparse
import sys
import time
from collections import Counter
from pathlib import Path

from sqlalchemy import bindparam, text

from .config import (
    CHAINS,
    CHUNK_SIZE,
    DEFAULT_DATA_DIR,
    PROMOTION_WRITE_BATCH_SIZE,
    promo_file,
)
from .loader import Loader, fingerprint
from .normalize import clean_str, norm_code, parse_dt, product_key
from .promo_formats import EXTRACTORS, classify_reward, detect_family, purchase_limit

_PROMO_UPSERT = text(
    """
    INSERT INTO promotions
        (chain_id, store_id, promo_id_src, description, reward_kind,
         discount_rate, discount_amount, discounted_price, min_qty, max_qty,
         min_basket_amount, allow_stacking, club_id,
         reward_type_src, discount_type_src, starts_at, ends_at)
    VALUES
        (:chain_id, :store_id, :promo_id_src, :description, :reward_kind,
         :discount_rate, :discount_amount, :discounted_price, :min_qty, :max_qty,
         :min_basket_amount, :allow_stacking, :club_id,
         :reward_type_src, :discount_type_src, :starts_at, :ends_at)
    ON DUPLICATE KEY UPDATE
        description       = VALUES(description),
        reward_kind       = VALUES(reward_kind),
        discount_rate     = VALUES(discount_rate),
        discount_amount   = VALUES(discount_amount),
        discounted_price  = VALUES(discounted_price),
        min_qty           = VALUES(min_qty),
        max_qty           = VALUES(max_qty),
        min_basket_amount = VALUES(min_basket_amount),
        allow_stacking    = VALUES(allow_stacking),
        club_id           = VALUES(club_id),
        starts_at         = VALUES(starts_at),
        ends_at           = VALUES(ends_at)
    """
)

# The columns the upsert above overwrites, with each column's decimals.
_PROMO_COMPARED = (
    ("description", None), ("reward_kind", None), ("discount_rate", 3),
    ("discount_amount", 2), ("discounted_price", 2), ("min_qty", 3), ("max_qty", 3),
    ("min_basket_amount", 2), ("allow_stacking", 0), ("club_id", None),
    ("starts_at", None), ("ends_at", None),
)
_SELECT_SAVED_PROMOS = text(
    f"SELECT promo_id_src, {', '.join(c for c, _ in _PROMO_COMPARED)} "
    "FROM promotions WHERE chain_id = :chain AND store_id = :store"
)
_SELECT_SAVED_LINKS = text(
    "SELECT promotion_id, canonical_id, is_gift FROM promotion_items WHERE promotion_id IN :ids"
).bindparams(bindparam("ids", expanding=True))

_ITEM_UPSERT = text(
    "INSERT IGNORE INTO promotion_items (promotion_id, canonical_id, is_gift) "
    "VALUES (:promotion_id, :canonical_id, :is_gift)"
)

_SELECT_PROMO_IDS = text(
    "SELECT id, promo_id_src FROM promotions "
    "WHERE chain_id = :chain AND store_id = :store AND promo_id_src IN :srcs"
).bindparams(bindparam("srcs", expanding=True))

_SELECT_CANONICAL = text(
    "SELECT p.barcode, m.canonical_id FROM products p "
    "JOIN product_map m ON m.product_id = p.id WHERE p.barcode IN :bcs"
).bindparams(bindparam("bcs", expanding=True))


def _clamp(value, limit: int):
    """Never let a long free-text field abort a whole load.

    The feed's text columns have no documented bound — `clubid` turned out to
    carry a 105-char membership expression, not an id. Truncating one oversized
    string is always better than losing the batch it happened to sit in.
    """
    s = clean_str(value)
    return s[:limit] if s and len(s) > limit else s


def _validity(header: dict) -> tuple:
    """Resolve start/end into real DATETIMEs across both column conventions.

    ITEMS/FLAT ship date + hour separately; GROUPS ships a combined datetime.
    """
    def combine(date_val, hour_val):
        d = clean_str(date_val)
        if not d:
            return None
        if " " in d or "T" in d:          # already a full datetime
            return parse_dt(d)
        h = clean_str(hour_val) or "00:00:00"
        return parse_dt(f"{d} {h}") or parse_dt(d)

    if "_start_datetime" in header:
        return (
            combine(header.get("_start_datetime"), header.get("_start_hour")),
            combine(header.get("_end_datetime"), header.get("_end_hour")),
        )
    return (
        combine(header.get("_start_date"), header.get("_start_hour")),
        combine(header.get("_end_date"), header.get("_end_hour")),
    )


# A branch whose feed lists less than this share of its active promotions is
# treated as a truncated publication, and nothing is retired there.
MIN_FEED_COVERAGE = 0.25

_SELECT_ACTIVE_IDS = text(
    "SELECT id, promo_id_src FROM promotions "
    "WHERE chain_id = :chain AND store_id = :store "
    "AND (ends_at IS NULL OR ends_at >= NOW())"
)
_RETIRE = text(
    "UPDATE promotions SET ends_at = NOW() - INTERVAL 1 DAY WHERE id IN :ids"
).bindparams(bindparam("ids", expanding=True))


def _retire_missing(engine, writer, seen: dict, slice_size: int = 500) -> int:
    """End promotions the chain's full catalogue no longer lists.

    The loader only ever upserts, so a deal pulled early stayed "active" until
    its printed end date — 2050 for some chains. Only valid after a FULL file: a
    snapshot lists changes, not the whole catalogue. Nothing is deleted, and a
    promotion that returns gets its real dates back from the next upsert.
    """
    retired = 0
    for (chain, store), srcs in sorted(seen.items()):
        def read(c=chain, s=store):
            with engine.connect() as conn:
                return conn.execute(_SELECT_ACTIVE_IDS, {"chain": c, "store": s}).all()

        active = writer.run_with_retry(read, "active promotions")
        gone = sorted(pid for pid, src in active if src not in srcs)
        if not gone or len(srcs) < len(active) * MIN_FEED_COVERAGE:
            continue
        for i in range(0, len(gone), slice_size):
            chunk = gone[i : i + slice_size]
            writer.run_with_retry(
                lambda c=chunk: writer._commit_batch(_RETIRE, {"ids": c}), "promotions retire"
            )
        retired += len(gone)
    return retired


class _Saved:
    """What the database already holds, so a load sends only what is new.

    TiDB only: it bills every upsert, including one that changes nothing (see
    etl/loader.py). Elsewhere everything passes through as before.
    """

    def __init__(self, writer):
        self.writer = writer
        self._branches: dict[tuple[str, int], dict[str, int]] = {}

    def changed_headers(self, headers: list[dict]) -> list[dict]:
        if not self.writer.is_tidb:
            return headers
        places = [p for _, p in _PROMO_COMPARED]
        out = []
        for h in headers:
            branch = (h["chain_id"], h["store_id"])
            saved = self._branches.get(branch)
            if saved is None:
                saved = self._branches[branch] = {
                    src: fingerprint(values, places)
                    for src, *values in self.writer._read(
                        _SELECT_SAVED_PROMOS,
                        {"chain": branch[0], "store": branch[1]},
                        "saved promotions",
                    )
                }
            now = fingerprint([h[c] for c, _ in _PROMO_COMPARED], places)
            if saved.get(h["promo_id_src"]) != now:
                saved[h["promo_id_src"]] = now
                out.append(h)
        return out

    def new_links(self, links: list[dict], slice_size: int = 500) -> list[dict]:
        if not self.writer.is_tidb:
            return links
        ids = sorted({x["promotion_id"] for x in links})
        saved = {
            (pid, cid, int(gift))
            for i in range(0, len(ids), slice_size)
            for pid, cid, gift in self.writer._read(
                _SELECT_SAVED_LINKS, {"ids": ids[i : i + slice_size]}, "saved promotion items"
            )
        }
        return [
            x for x in links
            if (x["promotion_id"], x["canonical_id"], int(x["is_gift"])) not in saved
        ]


class _CanonicalCache:
    """barcode → canonical_id, batched and memoized (misses cached too).

    Promotions reference the same barcodes repeatedly, and a promo pointing at a
    product no chain currently prices is common — re-querying either case per
    row would dominate runtime.
    """

    def __init__(self, engine, batch_size: int = 500):
        self.engine = engine
        self.batch_size = batch_size
        self._cache: dict[str, int | None] = {}

    def resolve(self, barcodes: set[str]) -> dict[str, int]:
        unknown = [b for b in barcodes if b not in self._cache]
        for i in range(0, len(unknown), self.batch_size):
            chunk = unknown[i : i + self.batch_size]
            with self.engine.connect() as conn:
                found = dict(conn.execute(_SELECT_CANONICAL, {"bcs": chunk}).all())
            for b in chunk:
                self._cache[b] = found.get(b)
        return {b: cid for b in barcodes if (cid := self._cache.get(b)) is not None}


def _resolve_promo_path(data_dir: Path, slug: str, *, full: bool) -> tuple[Path | None, bool]:
    """Return ``(path, fell_back)`` for one chain's promotion input.

    ``--full`` is a preference, not permission to load nothing.  Kaggle does
    not publish a PromoFull CSV for every chain on every release; when it is
    absent, the standard incremental file is still useful and is strictly
    better than a green ETL job that silently loaded zero promotions.

    The fallback is intentionally one-way.  A normal snapshot run must never
    surprise the operator by selecting a multi-gigabyte full catalogue.
    """
    requested = promo_file(data_dir, slug, full=full)
    if requested.exists():
        return requested, False

    if full:
        fallback = promo_file(data_dir, slug, full=False)
        if fallback.exists():
            return fallback, True

    return None, False


def load_chain(
    engine,
    slug: str,
    data_dir: Path,
    *,
    full: bool,
    stats: Counter,
    dry_run: bool = False,
    write_batch_size: int = PROMOTION_WRITE_BATCH_SIZE,
) -> None:
    from .run import _read_csv_chunks           # shared streaming + forward-fill reader

    requested = promo_file(data_dir, slug, full=full)
    path, fell_back = _resolve_promo_path(data_dir, slug, full=full)
    if path is None:
        fallback = promo_file(data_dir, slug, full=False)
        suffix = f"; fallback also missing: {fallback.name}" if full else ""
        print(
            f"  ! missing promo file: {requested.name}{suffix} — skipping {slug}",
            file=sys.stderr,
        )
        return
    if fell_back:
        stats["full_fallbacks"] += 1
        print(
            f"  ! {slug}: {requested.name} is missing — falling back to {path.name}",
            file=sys.stderr,
            flush=True,
        )

    with engine.connect() as conn:
        store_map = {
            (c, sc): sid
            for sid, c, sc in conn.execute(text("SELECT id, chain_id, store_code FROM stores"))
        }

    cache = _CanonicalCache(engine)
    # Same protections as the price loader: batches sorted into a shared lock
    # order, each its OWN transaction, READ COMMITTED, jittered deadlock retry.
    # Loader owns the bounded executemany loop: every 5,000 rows get their own
    # short READ COMMITTED transaction and retry boundary.  Do not turn the
    # whole chain into one transaction — a full feed can approach one million
    # links, which would retain locks/undo until the end and make one timeout
    # replay all of it.
    writer = Loader(engine, batch_size=write_batch_size)
    saved = _Saved(writer)
    family, extract = None, None
    chain_promos = chain_links = 0

    seen_ids: dict[tuple[str, int], set[str]] = {}    # what this file lists, per branch

    # fill_all: blank means "same as the row above" in EVERY column of this feed.
    for batch in _read_csv_chunks(path, CHUNK_SIZE, fill_all=True):
        if extract is None:                     # detect once, from the real header
            family = detect_family(batch[0].keys())
            extract = EXTRACTORS.get(family)
            if extract is None:
                print(f"  ! {slug}: unrecognised promo format — skipping", file=sys.stderr)
                stats["unknown_format"] += 1
                return
            print(f"  · {slug:<12} format={family}", flush=True)

        promos: list[dict] = []
        for raw in batch:
            stats["rows_read"] += 1
            chain_id = clean_str(raw.get("chainid"))
            store_code = norm_code(raw.get("storeid"))
            if not chain_id or not store_code:
                stats["rows_bad"] += 1
                continue
            sid = store_map.get((chain_id, store_code))
            if sid is None:
                stats["no_store"] += 1
                continue

            for header, items in extract(raw):
                if not header.get("promo_id_src"):
                    stats["rows_bad"] += 1
                    continue
                starts_at, ends_at = _validity(header)
                seen_ids.setdefault((chain_id, sid), set()).add(header["promo_id_src"])
                promos.append({
                    "chain_id": chain_id,
                    "store_id": sid,
                    "promo_id_src": header["promo_id_src"],
                    "description": _clamp(header.get("description"), 255),
                    "reward_kind": classify_reward(header),
                    "discount_rate": header.get("discount_rate"),
                    "discount_amount": header.get("discount_amount"),
                    "discounted_price": header.get("discounted_price"),
                    "min_qty": header.get("min_qty") or 1,
                    "max_qty": purchase_limit(raw, header),
                    "min_basket_amount": header.get("min_basket_amount"),
                    # `allowmultiplediscounts` drives conflict resolution downstream
                    "allow_stacking": 1 if clean_str(raw.get("allowmultiplediscounts")) == "1" else 0,
                    "club_id": _clamp(header.get("club_id"), 255),
                    "reward_type_src": header.get("reward_type_src"),
                    "discount_type_src": header.get("discount_type_src"),
                    "starts_at": starts_at,
                    "ends_at": ends_at,
                    "_items": items,
                })

        if not promos:
            continue

        # 1. upsert headers (idempotent on (chain_id, store_id, promo_id_src))
        headers = [{k: v for k, v in p.items() if not k.startswith("_")} for p in promos]
        if not dry_run:
            writer.upsert_many(
                _PROMO_UPSERT, saved.changed_headers(headers), ("chain_id", "store_id", "promo_id_src"),
                "promotions upsert",
            )

        # 2. read back surrogate ids
        #
        # A dry run has none to read back — nothing was written — so the natural
        # key stands in for the surrogate. It is only ever used as a dict key for
        # de-duplicating links, so the counts below come out identical either way.
        id_of: dict[tuple[str, int, str], object] = {}
        if dry_run:
            for p in promos:
                key = (p["chain_id"], p["store_id"], p["promo_id_src"])
                id_of[key] = key
        else:
            by_store: dict[tuple[str, int], list[str]] = {}
            for p in promos:
                by_store.setdefault((p["chain_id"], p["store_id"]), []).append(p["promo_id_src"])
            with engine.connect() as conn:
                for (chain, sid), srcs in by_store.items():
                    # Keep the readback bounded for the same reason as writes:
                    # a full catalogue can carry thousands of source ids for a
                    # branch, and one giant expanding IN list stresses both the
                    # client and MySQL's parser.
                    for i in range(0, len(srcs), write_batch_size):
                        for pid, src in conn.execute(
                            _SELECT_PROMO_IDS,
                            {
                                "chain": chain,
                                "store": sid,
                                "srcs": srcs[i : i + write_batch_size],
                            },
                        ).all():
                            id_of[(chain, sid, src)] = pid

        # 3. barcode → canonical_id, then link.
        #    The promo feed carries raw item codes, but products.barcode stores
        #    non-GTIN codes namespaced per chain, so the same transform has to be
        #    applied on the way in — otherwise every short-code promotion silently
        #    resolves to nothing and only the unresolved counter would show it.
        wanted = {
            key
            for p in promos
            for i in p["_items"]
            if (key := product_key(i.get("itemcode"), p["chain_id"]))
        }
        canon = cache.resolve(wanted)
        stats["items_unresolved"] += len(wanted) - len(canon)

        links, seen = [], set()
        for p in promos:
            pid = id_of.get((p["chain_id"], p["store_id"], p["promo_id_src"]))
            if pid is None:
                continue
            for it in p["_items"]:
                cid = canon.get(product_key(it.get("itemcode"), p["chain_id"]))
                if cid is None:
                    continue
                key = (pid, cid, it.get("is_gift", 0))
                if key in seen:            # the feed repeats items within a promo
                    continue
                seen.add(key)
                links.append({"promotion_id": pid, "canonical_id": cid,
                              "is_gift": it.get("is_gift", 0)})

        # promotion_items is the hottest write in the whole pipeline, for a
        # reason that is easy to miss: its FK points at canonical_products, and
        # canonical rows are SHARED between chains by design. So each INSERT
        # takes a shared lock on a parent row that a sibling runner's
        # etl.canonical may be holding exclusively — a cycle no amount of
        # INSERT IGNORE avoids, because IGNORE suppresses the duplicate-key
        # ERROR, never the lock taken to detect it.
        if not dry_run:
            writer.upsert_many(
                _ITEM_UPSERT, saved.new_links(links), ("promotion_id", "canonical_id", "is_gift"),
                "promotion_items upsert",
            )

        stats["promotions"] += len(promos)
        stats["links"] += len(links)
        chain_promos += len(promos)
        chain_links += len(links)

    retired = 0
    if full and not fell_back and not dry_run and seen_ids:
        retired = _retire_missing(engine, writer, seen_ids)
        stats["retired"] += retired

    print(f"    {slug:<12} promotions={chain_promos:<7} item links={chain_links:,} "
          f"retired={retired:,} written: {writer.write_summary()}")


def run(
    chains: list[str],
    data_dir: Path,
    *,
    full: bool,
    dry_run: bool = False,
    write_batch_size: int = PROMOTION_WRITE_BATCH_SIZE,
) -> Counter:
    from backend.app.db import engine

    t0 = time.time()
    stats: Counter = Counter()
    print(f"Zolt promotions — data_dir={data_dir}  chains={chains}  "
          f"{'full' if full else 'snapshot'}"
          f"{'  [DRY RUN — nothing is written]' if dry_run else ''}", flush=True)
    for slug in chains:
        load_chain(
            engine,
            slug,
            data_dir,
            full=full,
            stats=stats,
            dry_run=dry_run,
            write_batch_size=write_batch_size,
        )

    print("─" * 56)
    print(f"  rows read          : {stats['rows_read']:,}")
    print(f"  rows skipped       : {stats['rows_bad']:,} (unusable)")
    print(f"  promo w/o store    : {stats['no_store']:,}")
    print(f"  full→snapshot fallbacks: {stats['full_fallbacks']:,}")
    print(f"  promotions upserted: {stats['promotions']:,}")
    print(f"  item links         : {stats['links']:,}")
    print(f"  promotions retired : {stats['retired']:,} (no longer in the full catalogue)")
    print(f"  items unresolved   : {stats['items_unresolved']:,} (barcode not in product_map)")
    print(f"  elapsed            : {time.time() - t0:.1f}s")
    return stats


def main() -> None:
    p = argparse.ArgumentParser(description="Zolt promotions loader")
    p.add_argument("--data-dir", default=str(DEFAULT_DATA_DIR))
    p.add_argument("--chains", nargs="*", help="chain slugs (default: all configured)")
    p.add_argument("--full", action="store_true", help="use promo_full_file_*.csv")
    p.add_argument(
        "--write-batch-size",
        type=int,
        default=PROMOTION_WRITE_BATCH_SIZE,
        help="rows per promotion/header executemany transaction (default: 5000)",
    )
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="parse and resolve everything but write nothing — prints the same counters, "
             "so a shortfall can be located without touching the promotions tables",
    )
    args = p.parse_args()
    if args.write_batch_size < 1:
        p.error("--write-batch-size must be >= 1")
    run(
        args.chains or list(CHAINS),
        Path(args.data_dir),
        full=args.full,
        dry_run=args.dry_run,
        write_batch_size=args.write_batch_size,
    )


if __name__ == "__main__":
    main()

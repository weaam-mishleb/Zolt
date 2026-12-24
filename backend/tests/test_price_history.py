"""Change-only price history (db/init/09_price_history.sql).

`Loader.record_price_history` is exercised against an in-memory stand-in for
the three tables it reads and writes, so the change-only rule and the
same-day upsert are pinned without a database. The `load_prices` wiring is
tested with a recording fake, in the style of test_tidb_price_path.py.
"""
from collections import Counter
from decimal import Decimal

from etl import loader as loader_mod
from etl import run as run_mod

D = Decimal


# ── an in-memory database for record_price_history ──────────────────────────
class _Db:
    def __init__(self):
        self.stores = {}  # store_id -> chain_id
        self.prices = {}  # (product_id, store_id) -> price
        self.history = {}  # (product_id, chain_id, day) -> (min, max, count)
        self.today = "2026-12-21"
        self.reads = []

    def price(self, pid, sid, value):
        self.prices[(pid, sid)] = D(value)


class _Conn:
    def __init__(self, db):
        self.db = db

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, stmt, params):
        sql, db = str(stmt), self.db
        if sql.strip() == "SELECT CURRENT_DATE":
            return [(db.today,)]
        db.reads.append(params)
        if "FROM prices pr" in sql:
            groups = {}
            for (pid, sid), price in db.prices.items():
                if sid in params["sids"] and pid in params["pids"]:
                    groups.setdefault((pid, db.stores[sid]), []).append(price)
            return [(p, c, min(v), max(v), len(v)) for (p, c), v in sorted(groups.items())]
        if "FROM price_history h" in sql:
            latest = {}
            for (pid, chain, day), (lo, hi, _) in db.history.items():
                if pid in params["pids"] and chain in params["cids"]:
                    if (pid, chain) not in latest or day > latest[(pid, chain)][0]:
                        latest[(pid, chain)] = (day, lo, hi)
            return [(p, c, lo, hi) for (p, c), (_, lo, hi) in latest.items()]
        raise AssertionError(f"unexpected read: {sql}")


class _Url:
    host = "gateway01.eu-central-1.prod.aws.tidbcloud.com"


class _Engine:
    url = _Url()

    def __init__(self, db):
        self.db = db

    def execution_options(self, **_):
        return self

    def connect(self):
        return _Conn(self.db)


def _loader(db):
    ld = loader_mod.Loader(_Engine(db))
    writes = []

    def commit(stmt, rows, **_):
        sql = str(stmt)
        assert "INSERT INTO price_history" in sql and "ON DUPLICATE KEY UPDATE" in sql
        # Only placeholders inside VALUES (...), or PyMySQL's executemany
        # stops batching and sends one statement per row.
        values = sql.split("VALUES", 1)[1].split(")", 1)[0]
        assert "CURRENT_DATE" not in values
        writes.append([{k: v for k, v in r.items() if k != "observed_on"} for r in rows])
        for r in rows:  # upsert on the primary key
            assert r["observed_on"] == db.today
            db.history[(r["product_id"], r["chain_id"], r["observed_on"])] = (
                r["min_price"], r["max_price"], r["store_count"],
            )

    ld._commit_batch = commit
    return ld, writes


def _two_branch_chain():
    db = _Db()
    db.stores = {1: "c1", 2: "c1", 9: "other"}
    db.price(10, 1, "5.90")
    db.price(10, 2, "6.10")
    db.price(11, 1, "3.00")
    db.price(10, 9, "1.00")  # another chain's branch — not in store_ids
    return db


def test_first_run_records_chain_min_max_and_branch_count():
    db = _two_branch_chain()
    ld, _ = _loader(db)

    assert ld.record_price_history({1, 2}, {10, 11}) == 2

    assert db.history == {
        (10, "c1", "2026-12-21"): (D("5.90"), D("6.10"), 2),
        (11, "c1", "2026-12-21"): (D("3.00"), D("3.00"), 1),
    }


def test_only_changed_prices_get_a_new_row():
    db = _two_branch_chain()
    ld, writes = _loader(db)
    ld.record_price_history({1, 2}, {10, 11})

    db.today = "2026-12-22"
    assert ld.record_price_history({1, 2}, {10, 11}) == 0, "nothing moved, nothing written"

    db.today = "2026-12-23"
    db.price(11, 1, "2.50")  # a sale on product 11 only
    assert ld.record_price_history({1, 2}, {10, 11}) == 1
    assert writes[-1] == [
        {"product_id": 11, "chain_id": "c1", "min_price": D("2.50"),
         "max_price": D("2.50"), "store_count": 1}
    ]
    assert sorted(k for k in db.history if k[0] == 11) == [
        (11, "c1", "2026-12-21"), (11, "c1", "2026-12-23"),
    ]


def test_a_change_at_one_branch_moves_max_and_is_recorded():
    db = _two_branch_chain()
    ld, _ = _loader(db)
    ld.record_price_history({1, 2}, {10})

    db.today = "2026-12-22"
    db.price(10, 2, "6.50")  # min unchanged, max up
    assert ld.record_price_history({1, 2}, {10}) == 1
    assert db.history[(10, "c1", "2026-12-22")] == (D("5.90"), D("6.50"), 2)


def test_same_day_rerun_does_not_duplicate():
    db = _two_branch_chain()
    ld, _ = _loader(db)
    ld.record_price_history({1, 2}, {10, 11})

    # Rerun the same day, unchanged: nothing to write at all.
    assert ld.record_price_history({1, 2}, {10, 11}) == 0

    # Rerun the same day after a correction: the day's row is overwritten.
    db.price(10, 1, "5.50")
    assert ld.record_price_history({1, 2}, {10, 11}) == 1
    assert len(db.history) == 2
    assert db.history[(10, "c1", "2026-12-21")] == (D("5.50"), D("6.10"), 2)


def test_reads_are_sliced_by_product():
    db = _two_branch_chain()
    ld, _ = _loader(db)

    ld.record_price_history({1, 2}, [11, 10, 10], slice_size=1)

    price_reads = [r["pids"] for r in db.reads if "sids" in r]
    assert price_reads == [[10], [11]]


def test_nothing_to_record_without_stores_or_products():
    db = _two_branch_chain()
    ld, writes = _loader(db)
    assert ld.record_price_history(set(), {10}) == 0
    assert ld.record_price_history({1}, set()) == 0
    assert writes == [] and db.reads == []


# ── load_prices wiring ──────────────────────────────────────────────────────
class _RecordingLoader:
    """Stands in for a Loader; `direct` picks the TiDB or staging path."""

    batch_size = 1000

    def __init__(self, *, direct=True, history_error=None):
        self.is_tidb = direct
        self.history_error = history_error
        self.history_calls = []
        self.seen = None

    def changed_products(self, rows):
        return rows

    changed_prices = changed_products

    def upsert_products(self, rows):
        pass

    def load_product_ids(self, barcodes):
        return {b: 100 + i for i, b in enumerate(barcodes)}

    def upsert_prices(self, rows):
        pass

    def refresh_availability(self, ids):
        pass

    def mark_stores_seen(self, ids):
        self.seen = set(ids)

    def record_price_history(self, store_ids, product_ids):
        self.history_calls.append((set(store_ids), set(product_ids)))
        if self.history_error:
            raise self.history_error
        return len(set(product_ids))

    def stage_begin(self, *a, **k):
        pass

    stage_add = stage_commit = stage_begin


def _load(tmp_path, monkeypatch, ld, *, limit_rows=None):
    rows = [
        {"chain_id": "c", "store_code": "1", "barcode": "7290000000001", "price": "5.90"},
        {"chain_id": "c", "store_code": "2", "barcode": "7290000000001", "price": "6.10"},
        {"chain_id": "c", "store_code": "1", "barcode": "7290000000002", "price": "3.00"},
    ]

    def fake_normalize(rec):
        return {
            **rec, "name": "x", "manufacturer": None, "unit_qty": None, "quantity": None,
            "unit_of_measure": None, "is_weighted": False, "unit_price": None,
            "allow_discount": True, "item_status": None, "price_update_time": None,
        }

    path = tmp_path / "prices.csv"
    path.write_text("x\n")
    monkeypatch.setattr(run_mod, "price_file", lambda *a, **k: path)
    monkeypatch.setattr(run_mod, "_read_csv_chunks", lambda *a, **k: iter([rows]))
    monkeypatch.setattr(run_mod, "normalize_price", fake_normalize)
    monkeypatch.setattr(run_mod, "PRODUCT_FIELDS", ("barcode", "name"))
    monkeypatch.setattr(run_mod, "CHAINS", {"c": "C"})

    stats = Counter()
    run_mod.load_prices(
        tmp_path, ["c"], ld, {("c", "1"): 1, ("c", "2"): 2},
        full=True, chunksize=10, limit_rows=limit_rows, stats=stats,
    )
    return stats


def test_a_full_load_records_history_for_every_priced_product(tmp_path, monkeypatch):
    ld = _RecordingLoader(direct=True)
    _load(tmp_path, monkeypatch, ld)
    assert ld.history_calls == [({1, 2}, {100, 101})]


def test_the_staging_path_records_history_too(tmp_path, monkeypatch):
    # `touched` used to be filled on the TiDB path only.
    ld = _RecordingLoader(direct=False)
    _load(tmp_path, monkeypatch, ld)
    assert ld.history_calls == [({1, 2}, {100, 101})]


def test_a_row_limited_smoke_run_records_no_history(tmp_path, monkeypatch):
    ld = _RecordingLoader()
    _load(tmp_path, monkeypatch, ld, limit_rows=1)
    assert ld.history_calls == []


def test_a_history_failure_does_not_fail_the_chain(tmp_path, monkeypatch, capsys):
    ld = _RecordingLoader(history_error=RuntimeError("8176 out of memory"))
    stats = _load(tmp_path, monkeypatch, ld)

    assert stats["prices"] == 3
    assert ld.seen == {1, 2}, "branches are still stamped"
    err = capsys.readouterr().err
    assert "price history NOT recorded" in err and "8176" in err

"""TiDB takes the direct price path, with a sliced availability refresh.

On TiDB Cloud's free tier the staging path failed big chains two ways: its
temporary table lives in tidb-server memory, and its single availability
UPDATE was killed with 8176 (memory limit). These tests pin the replacement.
"""
from collections import Counter

from etl import loader as loader_mod
from etl import run as run_mod


class _Url:
    def __init__(self, host):
        self.host = host


class _Engine:
    def __init__(self, host):
        self.url = _Url(host)

    def execution_options(self, **_):
        return self


def test_tidb_host_is_detected():
    assert loader_mod.Loader(_Engine("gateway01.eu-central-1.prod.aws.tidbcloud.com")).is_tidb
    assert not loader_mod.Loader(_Engine("127.0.0.1")).is_tidb
    assert not loader_mod.Loader(_Engine("viaduct.proxy.rlwy.net")).is_tidb


def test_availability_refresh_is_sliced_and_deduplicated(monkeypatch):
    ld = loader_mod.Loader(_Engine("x.tidbcloud.com"))
    slices = []
    monkeypatch.setattr(ld, "_commit_batch", lambda stmt, params, **_: slices.append(params["ids"]))

    ld.refresh_availability([5, 3, 3, 1, 4, 2], slice_size=2)

    assert slices == [[1, 2], [3, 4], [5]]


class _DirectLoader:
    """Records what load_prices sends, standing in for a TiDB Loader."""

    is_tidb = True
    batch_size = 1000

    def __init__(self):
        self.prices, self.refreshed, self.staged, self.seen = [], None, False, None

    def changed_products(self, rows):
        return rows

    changed_prices = changed_products

    def upsert_products(self, rows):
        pass

    def load_product_ids(self, barcodes):
        return {b: 100 + i for i, b in enumerate(barcodes)}

    def upsert_prices(self, rows):
        self.prices.extend(rows)

    def refresh_availability(self, ids):
        self.refreshed = set(ids)

    def mark_stores_seen(self, ids):
        self.seen = set(ids)

    def stage_begin(self, *a, **k):
        self.staged = True

    stage_add = stage_commit = stage_begin


def _load(tmp_path, monkeypatch, *, limit_rows=None):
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

    ld = _DirectLoader()
    run_mod.load_prices(
        tmp_path, ["c"], ld, {("c", "1"): 1, ("c", "2"): 2},
        full=True, chunksize=10, limit_rows=limit_rows, stats=Counter(),
    )
    return ld


def test_tidb_loads_prices_directly_and_refreshes_what_it_touched(tmp_path, monkeypatch):
    ld = _load(tmp_path, monkeypatch)
    assert not ld.staged, "TiDB must not use the temporary-table staging path"
    assert len(ld.prices) == 3
    assert ld.refreshed == {p["product_id"] for p in ld.prices}


def test_a_full_load_stamps_every_branch_in_the_price_file(tmp_path, monkeypatch):
    assert _load(tmp_path, monkeypatch).seen == {1, 2}


def test_a_row_limited_smoke_run_stamps_nothing(tmp_path, monkeypatch):
    # It sees a fraction of the branches; stamping those would make the rest
    # look retired and hide them from the comparison.
    assert _load(tmp_path, monkeypatch, limit_rows=1).seen is None


def test_a_blank_price_is_the_price_of_the_row_above(tmp_path, monkeypatch):
    """The feed writes a cell equal to the one above it as blank. Read as "no
    price", those rows were dropped and the site kept showing the old price."""
    path = tmp_path / "prices.csv"
    path.write_text(
        "chainid,storeid,itemcode,itemname,bisweighted,itemprice,allowdiscount\n"
        "729,001,7290000000001,חלב,0,5.90,1\n"
        ",,7290000000002,שמנת,,,\n"            # same price as the milk
        ",,7290000000003,,1,7.00,0\n"          # same name as the cream
        ",002,7290000000001,חלב,0,'',1\n"      # '' is a price that is truly absent
        ",,7290000000002,שמנת,,,\n",           # …and it carries down too
        encoding="utf-8",
    )
    monkeypatch.setattr(run_mod, "price_file", lambda *a, **k: path)
    monkeypatch.setattr(run_mod, "CHAINS", {"c": "C"})
    ld = _DirectLoader()
    named = {}
    keep = ld.upsert_products
    monkeypatch.setattr(ld, "upsert_products", lambda rows: (
        named.update({r["barcode"]: r["name"] for r in rows}), keep(rows))[1])
    stats = Counter()
    run_mod.load_prices(
        tmp_path, ["c"], ld, {("729", "1"): 1, ("729", "2"): 2},
        full=True, chunksize=2, limit_rows=None, stats=stats,   # blanks straddle chunks
    )
    assert [(p["store_id"], str(p["price"]), p["allow_discount"]) for p in ld.prices] == [
        (1, "5.90", True), (1, "5.90", True), (1, "7.00", False)]
    assert named["7290000000003"] == "שמנת"
    assert stats["rows_bad"] == 2

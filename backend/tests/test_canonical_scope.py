"""Tests for scoping entity resolution to specific chains.

WHY THIS EXISTS
---------------
The ETL matrix runs one job per chain, and `etl.canonical` took no filter — so
six runners each resolved ALL products, computed identical groupings, and
upserted the same rows simultaneously. The redundant work was not the expensive
part; the lock contention was, and it eventually timed the workflow out.

The subtle risk in fixing it is that canonical products are supposed to be
SHARED across chains. These tests pin the invariant that makes scoping safe:
identity lives in the database's unique blocking key, not in one process happening
to see every chain at once.
"""
from __future__ import annotations

import pytest

from etl.canonical import (
    _REFRESH_MEMBERS,
    _REFRESH_MEMBERS_ALL,
    _SELECT_PRODUCTS,
    _SELECT_CHAIN_PRODUCT_IDS,
    _SELECT_CHAIN_STORES,
    _SELECT_PRODUCTS_BY_IDS,
    _keeps_its_id,
    resolve,
)
from etl.config import chain_id_for


class _FakeConn:
    def __init__(self, sink):
        self.sink = sink

    def execute(self, stmt, params=None):
        self.sink.append((str(stmt), params or {}))
        return self

    def mappings(self):
        return self

    def all(self):
        return []          # no rows → resolve() stops after one pass

    def __iter__(self):
        return iter([])    # no stores / product ids for a scoped run

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False


class _FakeEngine:
    def __init__(self):
        self.calls: list[tuple[str, dict]] = []

    def connect(self):
        return _FakeConn(self.calls)

    def begin(self):
        return _FakeConn(self.calls)

    def execution_options(self, **_kw):
        # Loader wraps the engine for READ COMMITTED; the real one returns a
        # shallow copy over the same pool.
        return self

    def dispose(self):
        pass


# ── which statement gets used ───────────────────────────────────────────────
def test_an_unscoped_run_still_selects_every_product():
    eng = _FakeEngine()
    resolve(eng, chunk=10)
    sql, params = eng.calls[0]
    assert "EXISTS" not in sql
    assert "chain_ids" not in params


def test_a_scoped_run_filters_on_the_chain():
    eng = _FakeEngine()
    resolve(eng, chunk=10, chain_ids=["7290058108879"])
    sql, params = eng.calls[0]
    assert "FROM stores" in sql and "chain_id IN" in sql
    assert params["chain_ids"] == ["7290058108879"]


def test_scoping_reaches_the_chain_through_its_stores_and_prices():
    """`products` deliberately has no chain column — that is what lets one row
    serve every chain. The filter therefore goes stores → prices → products."""
    assert "chain_id IN" in str(_SELECT_CHAIN_STORES)
    assert "FROM prices" in str(_SELECT_CHAIN_PRODUCT_IDS)
    assert "store_id IN" in str(_SELECT_CHAIN_PRODUCT_IDS)
    assert "id IN" in str(_SELECT_PRODUCTS_BY_IDS)


def test_the_scoped_path_never_scans_products_with_exists():
    # EXISTS over prices walked the whole country's price index per chunk and
    # hit TiDB's per-query memory cap (8176) for small chains.
    for stmt in (_SELECT_CHAIN_STORES, _SELECT_CHAIN_PRODUCT_IDS, _SELECT_PRODUCTS_BY_IDS):
        assert "EXISTS" not in str(stmt)


def test_several_chains_can_be_scoped_at_once():
    eng = _FakeEngine()
    resolve(eng, chunk=10, chain_ids=["111", "222"])
    assert eng.calls[0][1]["chain_ids"] == ["111", "222"]


def test_the_unscoped_select_is_untouched():
    assert "EXISTS" not in str(_SELECT_PRODUCTS)


# ── the member_count refresh ────────────────────────────────────────────────
def test_a_scoped_refresh_is_bounded_but_still_counts_globally():
    """It must rewrite only the rows this run touched — the unscoped statement
    rewrote all 178,810 canonical rows from every one of the 30 jobs. The COUNT
    stays global, because members come from every chain."""
    scoped = str(_REFRESH_MEMBERS)
    assert "WHERE c.id IN" in scoped
    # the subquery has no chain predicate: a scoped count would be wrong, not partial
    assert "chain_id" not in scoped
    assert "SELECT COUNT(*) FROM product_map m WHERE m.canonical_id = c.id" in scoped


def test_the_unscoped_refresh_still_covers_everything():
    assert "WHERE c.id IN" not in str(_REFRESH_MEMBERS_ALL)


# ── slug → chain_id ─────────────────────────────────────────────────────────
@pytest.fixture
def store_csv(tmp_path):
    def _make(slug: str, chain_id: str = "7290999000001"):
        p = tmp_path / f"store_file_{slug}.csv"
        p.write_text(f"chainid,storeid,storename\n{chain_id},1,סניף\n", encoding="utf-8")
        return tmp_path
    return _make


def test_chain_id_is_resolved_from_the_store_file(store_csv):
    d = store_csv("king_store", "7290058108879")
    assert chain_id_for("king_store", d) == "7290058108879"


def test_an_unmappable_slug_returns_none_so_the_caller_can_fail_loudly(tmp_path):
    """main() exits non-zero on this. Quietly falling back to resolving
    everything would put the job straight back into the contention that scoping
    exists to remove."""
    assert chain_id_for("nope", tmp_path) is None


# ── ids survive another chain's wording ─────────────────────────────────────
@pytest.mark.parametrize(
    "barcode, name_norm, kept",
    [
        ("7290118427445", "קרמוגית קרמל", True),
        ("7290118427445", "7290118427445", False),       # filed under its barcode
        ("7290058108879_12", "עגבניות", False),          # one chain's internal code
    ],
)
def test_which_products_keep_their_canonical_id(barcode, name_norm, kept):
    assert _keeps_its_id(barcode, name_norm) is kept


class _RenamedProduct(_FakeConn):
    """One priced product, already mapped, whose name another chain has reworded."""

    def execute(self, stmt, params=None):
        super().execute(stmt, params)
        sql = str(stmt)
        self.rows = []
        if "FROM stores" in sql:
            self.rows = [(1,)]
        elif "FROM prices" in sql:
            self.rows = [(10,)]
        elif "FROM product_map m" in sql and "JOIN products" in sql:
            self.rows = [(10, "7290118427445", "קרמוגית קרמל")]
        elif "FROM products" in sql:
            self.rows = [{"id": 10, "name": "אסם קרמוגית 200 גרם", "name_norm": "x",
                          "manufacturer": None, "quantity": None, "unit_qty": None,
                          "is_weighted": 0}]
        return self

    def all(self):
        return self.rows

    def __iter__(self):
        return iter(self.rows)


def test_a_scoped_run_does_not_remap_a_renamed_product():
    """Remapping it orphaned every promotion already linked to the old id."""
    eng = _FakeEngine()
    eng.connect = eng.begin = lambda: _RenamedProduct(eng.calls)
    stats = resolve(eng, chunk=10, chain_ids=["111"])
    assert stats["kept"] == 1
    assert not any("INSERT INTO product_map" in sql for sql, _ in eng.calls)

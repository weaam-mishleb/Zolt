"""FULLTEXT degrades to LIKE on a database without it — and only then (no DB).

The free MySQL-compatible host this app can live on (TiDB Cloud Starter) has
FULLTEXT only as a regional preview. Before this, a MATCH ... AGAINST that
RAISED (rather than returning nothing) took search and the basket comparison
down with a 500.
"""
from __future__ import annotations

import pymysql
import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError, ProgrammingError

from backend.app.services import fulltext


class _Result:
    def __init__(self, rows):
        self._rows = rows

    def mappings(self):
        return self

    def all(self):
        return self._rows


class _FakeDB:
    """Raises `error` on execute (if given), else returns `rows`."""

    def __init__(self, rows=None, error=None):
        self.rows, self.error = rows or [], error
        self.calls = 0
        self.rolled_back = False

    def execute(self, *_a, **_kw):
        self.calls += 1
        if self.error:
            raise self.error
        return _Result(self.rows)

    def rollback(self):
        self.rolled_back = True


def _db_error(cls, code, msg):
    return cls("SELECT ... MATCH ...", {}, pymysql.err.OperationalError(code, msg))


STMT = text("SELECT id FROM products WHERE MATCH(name) AGAINST (:e IN BOOLEAN MODE)")


@pytest.fixture(autouse=True)
def _fresh():
    fulltext.reset()
    yield
    fulltext.reset()


def test_rows_pass_through_when_fulltext_works():
    db = _FakeDB(rows=[{"id": 1}])
    assert fulltext.fetch(db, STMT, {}) == [{"id": 1}]


def test_empty_result_is_not_mistaken_for_unsupported():
    """[] means FULLTEXT ran and matched nothing — callers fall back on their own,
    but FULLTEXT must stay ON for the next query."""
    db = _FakeDB(rows=[])
    assert fulltext.fetch(db, STMT, {}) == []
    assert fulltext._available is True


def test_unsupported_feature_switches_to_like_and_stays_switched():
    # The shape TiDB uses for a feature it does not implement.
    err = _db_error(ProgrammingError, 1235, "This version of TiDB doesn't yet support 'MATCH AGAINST'")
    db = _FakeDB(error=err)

    assert fulltext.fetch(db, STMT, {}) is None
    assert db.rolled_back, "the failed statement must not poison the LIKE query after it"

    # Learned once: the next call does not even try, so a missing feature does
    # not cost a failing round-trip on every keystroke.
    assert fulltext.fetch(db, STMT, {}) is None
    assert db.calls == 1


@pytest.mark.parametrize("code", [2006, 2013, 1205, 1213])
def test_connection_errors_propagate_and_do_not_disable_fulltext(code):
    """A dropped link says nothing about what the database supports."""
    db = _FakeDB(error=_db_error(OperationalError, code, "lost connection"))

    with pytest.raises(OperationalError):
        fulltext.fetch(db, STMT, {})
    assert fulltext._available is None


def test_search_returns_like_results_when_fulltext_raises(monkeypatch):
    """End to end through search_products: MATCH raises, LIKE answers."""
    from backend.app.services import search

    search.search_cache.clear() if hasattr(search.search_cache, "clear") else None
    like_row = {
        "id": 7, "barcode": "7290000066318", "name": "במבה אסם", "manufacturer": "אסם",
        "unit_qty": None, "unit_of_measure": None, "quantity": None,
        "is_weighted": 0, "availability": 3,
    }

    class _DB(_FakeDB):
        def execute(self, stmt, params=None, **_kw):
            self.calls += 1
            if "MATCH" in str(stmt):
                raise _db_error(ProgrammingError, 1235, "MATCH AGAINST not supported")
            if "FROM prices" in str(stmt):
                return _Result([{"item": 7, "chain_id": "1", "price": 4.5, "branches": 3}])
            return _Result([like_row])

    rows = search.search_products(_DB(), "במבה-tidb-fallback", limit=5)
    assert [(r["name"], r["price"], r["availability"]) for r in rows] == [("במבה אסם", 4.5, 3)]

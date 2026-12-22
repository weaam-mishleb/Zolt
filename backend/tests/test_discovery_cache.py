"""The landing-page shelves are built once and shared, not rebuilt per visitor."""
from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from fastapi.testclient import TestClient

from backend.app.db import get_db
from backend.app.main import app
from backend.app.routers import discovery as discovery_router
from backend.app.services import categories, search


class _Db:
    """Stands in for a Session: counts queries, and is slow enough to overlap."""

    def __init__(self, rows):
        self.rows, self.queries = rows, 0

    def execute(self, *_a):
        self.queries += 1
        time.sleep(0.05)
        return self

    def mappings(self):
        return self

    def all(self):
        return self.rows


def _rows(n):
    return [
        {"id": i, "name": f"חלב תנובה {i}", "barcode": str(i), "manufacturer": "תנובה",
         "unit_of_measure": "ליטר", "is_weighted": False, "availability": 1000 - i}
        for i in range(n)
    ]


@pytest.fixture(autouse=True)
def _empty_cache():
    caches = (categories._shelves_cache, discovery_router._reply_cache, search._cities_cache)
    for cache in caches:
        cache.clear()
    yield
    for cache in caches:
        cache.clear()


def test_simultaneous_visitors_share_one_build():
    db = _Db(_rows(80))
    with ThreadPoolExecutor(20) as pool:
        results = list(pool.map(lambda _: categories.discovery(db), range(20)))
    assert db.queries == 1
    assert all(r == results[0] for r in results)


def test_each_caller_gets_the_length_it_asked_for():
    db = _Db(_rows(80))
    short = categories.discovery(db, per_category=12)[0]["products"]
    long = categories.discovery(db, per_category=50)[0]["products"]
    assert [p["id"] for p in short] == list(range(12))
    assert [p["id"] for p in long] == list(range(50))
    assert db.queries == 1


def test_changing_a_result_does_not_change_the_next_one():
    db = _Db(_rows(5))
    categories.discovery(db)[0]["products"][0]["name"] = "changed"
    assert categories.discovery(db)[0]["products"][0]["name"] == "חלב תנובה 0"


def test_an_empty_catalogue_is_not_remembered():
    assert categories.discovery(_Db([])) == []
    assert categories.discovery(_Db(_rows(3)))


def test_the_home_reply_is_kept_but_an_empty_one_is_not():
    db = _Db([])
    app.dependency_overrides[get_db] = lambda: db
    try:
        client = TestClient(app)
        empty = client.get("/discovery")
        assert empty.json() == {"categories": []} and "cache-control" not in empty.headers
        db.rows = _rows(80)
        full = client.get("/discovery")
        assert len(full.json()["categories"][0]["products"]) == 12
        assert full.headers["cache-control"] == "public, max-age=300"
        assert client.get("/discovery").content == full.content
        assert len(client.get("/discovery?per_category=3").json()["categories"][0]["products"]) == 3
    finally:
        app.dependency_overrides.pop(get_db)


def test_cities_are_read_once_and_not_shared_by_reference():
    db = _Db([])
    assert search.list_cities(db) == []
    db.rows = [("חיפה",), ("תל אביב",)]
    search.list_cities(db).clear()
    assert search.list_cities(db) == ["חיפה", "תל אביב"]
    assert db.queries == 2

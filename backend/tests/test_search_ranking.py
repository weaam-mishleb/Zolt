"""What comes first in the search, how many branches it says, and the prices."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.app.db import get_db
from backend.app.main import app
from backend.app.services import example, prices, search


def _row(pid, name, availability, quantity=1000.0):
    return {"id": pid, "barcode": str(pid), "name": name, "manufacturer": None, "unit_qty": "גרם",
            "unit_of_measure": None, "quantity": quantity, "is_weighted": 0, "availability": availability}


@pytest.fixture(autouse=True)
def _no_cache():
    search.search_cache.clear()
    prices.clear_cache()
    example._cache.clear()
    yield
    search.search_cache.clear()
    prices.clear_cache()
    example._cache.clear()


def _find(monkeypatch, q, rows, live=None, limit=8):
    monkeypatch.setattr(search, "_candidates", lambda db, asked, **_: [dict(r) for r in rows])
    monkeypatch.setattr(search.prices, "nationwide", lambda db, groups: {
        k: {"price": 5.0, "branches": sum(r["availability"] for r in rows if r["id"] in ids)}
        for k, ids in groups.items()
    } if live is None else live)
    return search.search_products(None, q, limit)


def test_plain_milk_comes_before_a_goat_dairy_named_milk(monkeypatch):
    rows = [_row(1, "חלב הארץ יוגורט עיזי", 1700), _row(2, "חלב תנובה 3% 1 ליטר", 1600),
            _row(3, "חלב נטול לקטוז בטעם וניל", 1650), _row(4, "חלבה וניל", 1500), _row(5, "שוקולד חלב", 1690)]
    assert [r["id"] for r in _find(monkeypatch, "חלב", rows)][:2] == [2, 3]
    search.search_cache.clear()
    by_name = [rows[0], _row(6, "יוגורט חלב הארץ", 1700)]
    assert _find(monkeypatch, "חלב הארץ", by_name)[0]["id"] == 1


def test_a_rare_name_does_not_beat_the_product_everyone_means(monkeypatch):
    rows = [_row(1, "קולה שישייה ב24.90ש", 15), _row(2, "פחית קוקה קולה - 330 מ״ל", 1559)]
    assert _find(monkeypatch, "קולה", rows)[0]["id"] == 2


def test_fresh_produce_comes_before_its_tins(monkeypatch):
    rows = [_row(1, "עגבניות מרוסקות יכין 800 ג'", 1045), _row(2, "עגבניות שרי", 301),
            _row(3, "עגבניה", 200)]
    assert [r["id"] for r in _find(monkeypatch, "עגבניות", rows)][0] == 2


def test_branches_are_counted_not_added_up_over_barcodes(monkeypatch):
    rows = [_row(1, "יוגורט עיזים", 956, 750.0), _row(2, "יוגורט  עיזים", 819, 150.0)]
    live = {"יוגורט עיזים": {"price": 4.9, "branches": 1065}}
    found = _find(monkeypatch, "יוגורט", rows, live)
    assert len(found) == 1
    assert (found[0]["availability"], found[0]["price"], found[0]["quantity"]) == (1065, 4.9, None)


def test_rows_a_chain_marked_as_discarded_or_nobody_sells_are_not_offered(monkeypatch):
    rows = [_row(1, "❌שמפו לא לקלוט❌", 1200), _row(2, "שמפו פינוק", 900), _row(3, "שמפו ישן", 800)]
    found = _find(monkeypatch, "שמפו", rows, {"שמפו פינוק": {"price": 9.9, "branches": 890}})
    assert [r["id"] for r in found] == [2]


def test_a_percent_sign_is_not_a_wildcard():
    assert search._like("100%_a\\") == "100\\%\\_a\\\\"


def test_a_typing_error_is_not_the_lowest_price():
    assert prices.lowest_price([0.9, 8.9, 9.5, 9.9]) == 8.9
    assert prices.lowest_price([4.9, 7.2, 8.9]) == 4.9
    assert prices.lowest_price([3.0]) == 3.0
    assert prices.lowest_price([]) is None


class _Db:
    def __init__(self, rows):
        self.rows, self.sql, self.calls = rows, "", 0

    def execute(self, stmt, params=None):
        self.sql, self.calls = str(stmt), self.calls + 1
        return self

    def mappings(self):
        return self

    def all(self):
        return self.rows


def test_two_barcodes_of_one_item_are_counted_together():
    db = _Db([{"item": 0, "chain_id": "a", "price": 5, "branches": 10},
              {"item": 0, "chain_id": "b", "price": 4, "branches": 7},
              {"item": 1, "chain_id": "a", "price": 9, "branches": 2}])
    found = prices.nationwide(db, {"x": [11, 12], "y": [13], "empty": []})
    assert found == {"x": {"price": 4.0, "branches": 17}, "y": {"price": 9.0, "branches": 2}}
    assert "WHEN 11 THEN 0 WHEN 12 THEN 0 WHEN 13 THEN 1" in db.sql
    assert "COUNT(DISTINCT pr.store_id)" in db.sql


def test_prices_are_read_once_also_for_products_nobody_sells():
    db = _Db([{"item": 1, "chain_id": "a", "price": 5, "branches": 10}])
    assert prices.product_prices(db, [1, 2, 1]) == {1: 5.0}
    assert prices.product_prices(db, [1, 2]) == {1: 5.0}
    assert db.calls == 1


def test_prices_endpoint_checks_what_it_is_asked():
    db = _Db([{"item": 1, "chain_id": "a", "price": 5, "branches": 10}])
    app.dependency_overrides[get_db] = lambda: db
    try:
        client = TestClient(app)
        assert client.get("/products/prices?ids=1,2").json() == {"1": 5.0}
        for bad in ("", "a", "1;drop", "1,", "-1"):
            assert client.get("/products/prices", params={"ids": bad}).status_code == 422
        assert client.get("/products/prices", params={"ids": ",".join(map(str, range(101)))}).status_code == 400
    finally:
        app.dependency_overrides.pop(get_db, None)


def _priced(totals):
    return {"stores": [{"store_id": i, "chain_id": "c", "chain_name": "רשת", "store_name": f"סניף {i}",
                        "total": t, "is_complete": full} for i, (t, full) in enumerate(totals)]}


def test_the_example_compares_only_branches_that_sell_all_of_it(monkeypatch):
    rows = [{**_row(i, f"מוצר {i}", 900), "barcode": b} for i, b in enumerate(example.BARCODES)]
    totals = [(90, False), (130, True), (120, True), (150, True), (160, True), (140, True), (200, False)]
    seen = {}

    def compare(db, city, items, limit):
        seen.update(city=city, n=len(items), limit=limit)
        return _priced(totals)

    monkeypatch.setattr(example.comparison, "compare_basket", compare)
    found = example.example_basket(_Db(rows[::-1]))
    assert seen == {"city": example.CITY, "n": 10, "limit": None}      # not only the ten shown
    assert (found["cheapest"]["total"], found["dearest_total"], found["branches"]) == (120, 160, 5)
    assert [p["barcode"] for p in found["products"]] == list(example.BARCODES)


def test_no_example_without_enough_data(monkeypatch):
    monkeypatch.setattr(example.comparison, "compare_basket", lambda *a, **k: _priced([(100, True)] * 4))
    rows = [{**_row(i, "מוצר", 900), "barcode": b} for i, b in enumerate(example.BARCODES)]
    assert example.example_basket(_Db(rows)) is None
    assert example.example_basket(_Db(rows[:5])) is None

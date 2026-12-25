"""Browse by chain: merging chain ids, the routes, and pricing at one branch.

DB-free: the services are stubbed for the routes, and compare_basket runs
against a fake session that records the SQL it was given.
"""
from __future__ import annotations

import os
from decimal import Decimal
from types import SimpleNamespace

os.environ.setdefault("SCHEDULER_ENABLED", "false")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from backend.app.main import app  # noqa: E402
from backend.app.services import chains as C  # noqa: E402
from backend.app.services import comparison  # noqa: E402

client = TestClient(app)


# ── merge_chains ─────────────────────────────────────────────────
def test_merge_chains_folds_ids_with_the_same_name():
    rows = [
        {"chain_id": "B", "chain_name": "משנת יוסף", "store_count": 1, "city_count": 1},
        {"chain_id": "A", "chain_name": "משנת יוסף ", "store_count": 4, "city_count": 2},
        {"chain_id": "S", "chain_name": "שופרסל", "store_count": 300, "city_count": 90},
    ]
    out = C.merge_chains(rows)
    assert [c["chain_name"] for c in out] == ["שופרסל", "משנת יוסף"]
    yosef = out[1]
    # Keyed by the larger half; both ids kept; branches add up.
    assert yosef["chain_id"] == "A"
    assert yosef["chain_ids"] == ["A", "B"]
    assert yosef["store_count"] == 5 and yosef["city_count"] == 2


def test_merge_chains_skips_nameless_rows():
    rows = [{"chain_id": "X", "chain_name": None, "store_count": 3, "city_count": 1}]
    assert C.merge_chains(rows) == []


# ── routes ───────────────────────────────────────────────────────
BRANCH = {"id": 827, "chain_id": "S", "chain_name": "סופר ספיר",
          "store_name": "סופר ספיר אריאל ב", "address": "הציונות 78", "city": "אריאל"}


def test_chains_route(monkeypatch):
    monkeypatch.setattr(C, "list_chains", lambda db: [
        {"chain_id": "S", "chain_ids": ["S"], "chain_name": "סופר ספיר", "store_count": 93, "city_count": 46}
    ])
    r = client.get("/stores/chains")
    assert r.status_code == 200 and r.json()[0]["store_count"] == 93


def test_branches_route_404_for_unknown_chain(monkeypatch):
    monkeypatch.setattr(C, "chain_branches", lambda db, cid: [])
    assert client.get("/stores/chains/nope/branches").status_code == 404
    monkeypatch.setattr(C, "chain_branches", lambda db, cid: [BRANCH])
    r = client.get("/stores/chains/S/branches")
    assert r.status_code == 200 and r.json()[0]["city"] == "אריאל"


def test_store_route_and_404(monkeypatch):
    monkeypatch.setattr(C, "get_store", lambda db, sid: BRANCH if sid == 827 else None)
    assert client.get("/stores/827").json()["address"] == "הציונות 78"
    assert client.get("/stores/1").status_code == 404


def test_cities_route_is_not_taken_by_store_id(monkeypatch):
    from backend.app.services import search
    monkeypatch.setattr(search, "list_cities", lambda db: ["אריאל"])
    assert client.get("/stores/cities").json() == ["אריאל"]


def test_store_products_route_passes_query(monkeypatch):
    seen = {}

    def fake(db, sid, q, limit):
        seen.update(sid=sid, q=q, limit=limit)
        return [{"id": 1, "barcode": "7290000000001", "name": "במבה - 60 גרם", "price": 4.5}]

    monkeypatch.setattr(C, "search_in_store", fake)
    r = client.get("/stores/827/products", params={"q": "במבה"})
    assert r.status_code == 200 and r.json()[0]["price"] == 4.5
    assert seen == {"sid": 827, "q": "במבה", "limit": 20}


def test_basket_at_store_validates_and_404s(monkeypatch):
    assert client.post("/basket/store", json={"store_id": 827, "items": []}).status_code == 400
    monkeypatch.setattr(C, "get_store", lambda db, sid: None)
    r = client.post("/basket/store", json={"store_id": 9, "items": [{"product_id": 1, "quantity": 1}]})
    assert r.status_code == 404


def test_basket_at_store_prices_that_branch(monkeypatch):
    seen = {}
    monkeypatch.setattr(C, "get_store", lambda db, sid: BRANCH)

    def fake(db, city, items, store_id=None, exact_only=False):
        seen.update(city=city, store_id=store_id, exact_only=exact_only)
        return {"city": city, "requested_product_ids": [1], "products": [], "store_count": 0,
                "complete_store_count": 0, "stores": []}

    monkeypatch.setattr(comparison, "compare_basket", fake)
    r = client.post("/basket/store", json={"store_id": 827, "items": [{"product_id": 1, "quantity": 2}]})
    assert r.status_code == 200
    assert seen == {"city": "אריאל", "store_id": 827, "exact_only": False}
    for path, scope in (("/basket/store", {"store_id": 827}), ("/basket/compare", {"city": "אריאל"})):
        body = {**scope, "items": [{"product_id": 1, "quantity": 2}], "exact_only": True}
        assert client.post(path, json=body).status_code == 200
        assert seen["exact_only"] is True


# ── compare_basket(store_id=…) ───────────────────────────────────
class _Result:
    def __init__(self, rows):
        self._rows = rows

    def mappings(self):
        return self

    def all(self):
        return self._rows

    def first(self):
        return self._rows[0] if self._rows else None


class _FakeDB:
    """Answers the product lookup and the price query; records the SQL."""

    def __init__(self):
        self.sql = []
        self.params = []

    def execute(self, stmt, params=None):
        sql = str(stmt)
        self.sql.append(sql)
        self.params.append(params or {})
        if "FROM products WHERE id IN" in sql:
            return _Result([{"id": 1, "name": "במבה - 60 גרם", "barcode": "1", "manufacturer": "אסם",
                             "unit_of_measure": None, "is_weighted": False}])
        if "JOIN prices pr" in sql:
            return _Result([(1, '{"827": "4.50"}')])
        if "FROM stores s" in sql:
            return _Result([{"store_id": 827, "chain_id": "S", "chain_name": "סופר ספיר",
                             "store_name": "אריאל ב", "address": "הציונות 78", "city": "אריאל"}])
        return _Result([])


@pytest.fixture(autouse=True)
def _nothing_remembered():
    comparison.clear_caches()
    yield
    comparison.clear_caches()


def test_compare_basket_with_store_id_filters_to_that_branch(monkeypatch):
    from backend.app.services import promotions
    monkeypatch.setattr(promotions, "apply_promotions", lambda db, result, **_: result)
    monkeypatch.setattr(comparison, "_same_name_ids", lambda db, ids: {i: [] for i in ids})
    monkeypatch.setattr(comparison, "_fuzzy_ids", lambda db, names: {i: [] for i in names})
    db = _FakeDB()
    out = comparison.compare_basket(db, "אריאל", [SimpleNamespace(product_id=1, quantity=2)], store_id=827)
    price_sql = next(s for s in db.sql if "JOIN prices pr" in s)
    assert "s.id = :sid" in price_sql and "s.city = :city" not in price_sql
    assert db.params[db.sql.index(price_sql)]["sid"] == 827
    assert out["stores"][0]["store_id"] == 827 and out["stores"][0]["total"] == 9.0


def test_compare_basket_without_store_id_still_filters_by_city(monkeypatch):
    from backend.app.services import promotions
    monkeypatch.setattr(promotions, "apply_promotions", lambda db, result, **_: result)
    monkeypatch.setattr(comparison, "_same_name_ids", lambda db, ids: {i: [] for i in ids})
    monkeypatch.setattr(comparison, "_fuzzy_ids", lambda db, names: {i: [] for i in names})
    db = _FakeDB()
    comparison.compare_basket(db, "אריאל", [SimpleNamespace(product_id=1, quantity=1)])
    price_sql = next(s for s in db.sql if "JOIN prices pr" in s)
    assert "s.city = :city" in price_sql and "s.id = :sid" not in price_sql


def test_a_second_comparison_reads_neither_products_nor_prices_again(monkeypatch):
    from backend.app.services import promotions
    monkeypatch.setattr(promotions, "apply_promotions", lambda db, result, **_: result)
    monkeypatch.setattr(comparison, "_same_name_ids", lambda db, ids: {i: [] for i in ids})
    monkeypatch.setattr(comparison, "_fuzzy_ids", lambda db, names: {i: [] for i in names})
    basket = [SimpleNamespace(product_id=1, quantity=1)]
    db = _FakeDB()
    first = comparison.compare_basket(db, "אריאל", basket)
    asked = len(db.sql)
    first["stores"][0]["items"][0]["unit_price"] = first["stores"][0]["total"] = 0
    again = comparison.compare_basket(db, "אריאל", basket)
    assert len(db.sql) == asked
    assert again["stores"][0]["total"] == again["stores"][0]["items"][0]["unit_price"] == 4.5
    # Another city and a single branch are different questions.
    comparison.compare_basket(db, "חיפה", basket)
    comparison.compare_basket(db, "אריאל", basket, store_id=827)
    assert sum("JOIN prices pr" in s for s in db.sql) == 3


def test_an_exact_match_beats_a_cheaper_lookalike_at_every_branch():
    class _Prices:
        def execute(self, stmt, params):
            return _Result([(1, '{"10": "9.90"}'), (2, '{"10": "5.00", "11": "7.00"}'),
                            (3, '{"11": "6.10", "12": "1.00"}')])

    tiers = {1: {1: 1, 2: 2, 3: 2}, 3: {3: 1}}       # product 3 serves two basket lines
    prices = comparison._item_prices(_Prices(), "אריאל", None, tiers)
    # (tier, price, the product that was priced)
    assert prices[1] == {10: (1, Decimal("9.90"), 1), 11: (2, Decimal("6.10"), 3), 12: (2, Decimal("1.00"), 3)}
    assert prices[3] == {11: (1, Decimal("6.10"), 3), 12: (1, Decimal("1.00"), 3)}


def test_the_whole_basket_is_matched_in_one_pass(monkeypatch):
    """Each pass reads every product name, so a pass per item is what to avoid."""
    monkeypatch.setattr(comparison.fulltext, "fetch", lambda *a: None)     # no FULLTEXT

    class _Names:
        sql = []

        def execute(self, stmt, params):
            self.sql.append(str(stmt))
            # id, name, matches item 1?, matches item 2?
            return _Result([(9, "קפה עלית 200 גרם", 0, 1), (7, "במבה אסם 80 גרם", 1, 0),
                            (8, "במבה אסם 10*80 גרם", 1, 0), (5, "חטיף במבה אסם 80", 1, 0)])

    db = _Names()
    out = comparison._fuzzy_ids(db, {1: "במבה אסם 80 גרם", 2: "קפה עלית 200 גרם", 3: ""})
    # 8 is a multipack and 5 leads with another word, so neither is the same item.
    assert out == {1: [7], 2: [9], 3: []}
    assert len(db.sql) == 1


def _reachable(name: str, head: str) -> bool:
    """Would the index ranges for `head` include `name`? (Final letters equal their
    base form, as they do in the database's ordering.)"""
    _, params = comparison._lead_ranges({head})
    low = {k: comparison._definal(v) for k, v in params.items()}
    name = comparison._definal(name)
    return (
        name < "a"
        or any(v <= name < low["x" + k[1:]] for k, v in low.items() if k[0] == "w")
        or name.startswith(low["h0"][:-1])
    )


@pytest.mark.parametrize("name, head", [
    ("במבה אסם 80 גרם", "במבה"),
    ("מגבון לח", "מגבוני"),             # a shorter form of the head word
    ("מגבוני תינוק", "מגבון"),
    ("10*80 גרם במבה", "במבה"),         # leads with something that is no head word
    ('"במבה" אסם', "במבה"),
    ("- במבה", "במבה"),
    ("ק. במבה", "במבה"),
    ("מארז במבה", "במבה"),
    ('יח"ד במבה', "במבה"),
])
def test_the_index_reaches_every_name_the_head_rule_accepts(name, head):
    assert _reachable(name, head)


def test_the_index_skips_other_products():
    assert not _reachable("שמן קוקוס", "קוקוס")
    assert not _reachable("ביסלי גריל", "במבה")


def test_a_name_of_numbers_alone_is_still_looked_up_everywhere():
    class _Names:
        sql = ""

        def execute(self, stmt, params):
            self.sql = str(stmt)
            return _Result([(4, "7290 1000", 1)])

    db = _Names()
    assert comparison._like_ids(db, {1: ([], ["7290", "1000"])}) == {1: [4]}
    assert "FORCE INDEX" not in db.sql


def test_summary_averages_over_all_chains_and_counts_covered_items():
    class _Coverage:
        queries = 0

        def execute(self, stmt, params):
            self.queries += 1
            return _Result([(1, "yellow", Decimal("30"), 3), (1, "ויקטורי", Decimal("10"), 1),
                            (2, "ויקטורי", Decimal("5"), 1)])

    db = _Coverage()
    basket = [SimpleNamespace(product_id=1, quantity=2), SimpleNamespace(product_id=2, quantity=1)]
    for _ in range(2):
        out = comparison.basket_summary(db, basket)
        assert out == {
            "item_count": 2,
            "priced_count": 2,
            "estimated_total": 25.0,                 # 40/4 x 2 + 5
            "chains": [{"chain_name": "yellow", "items_covered": 1},
                       {"chain_name": "ויקטורי", "items_covered": 2}],
        }
    assert db.queries == 1


def test_is_online_flags_web_shops_and_listed_venues():
    from backend.app.services.chains import is_online

    assert is_online({"store_name": "אינטרנט", "address": "victoryonline.co.", "city": None})
    assert is_online({"chain_id": "7290058108879", "sub_chain_id": "0",
                      "store_code": "3363", "store_name": "וולט צים סנטר", "city": None})
    assert not is_online({"store_name": "וולט באקה", "city": "באקה אל-גרביה"})
    assert not is_online({"store_name": "המלאכה", "address": None, "city": None})

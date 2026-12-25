"""What a comparison claims must be what it did.

An audit found a results page titled "every branch in the city" that held ten,
numbered by their place on the page: the 35th cheapest branch was called sixth,
and a cheaper one was nowhere to be seen.
"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest

from backend.app.schemas import BasketCompareResponse
from backend.app.services import comparison, promotions

SEEN = datetime(2026, 12, 25, 5, 1, 54)          # as the database returns it: UTC, unmarked


class _Result(list):
    def mappings(self):
        return self

    def all(self):
        return self


class _City:
    """Fifteen branches of one chain and one of another, which sells product 1
    dearest of all. Branch 14 has only a similar product, branch 15 the same name
    under another barcode, and nobody else either of the two."""

    def execute(self, stmt, params=None):
        sql = str(stmt)
        if "SELECT id, name FROM products" in sql:
            return _Result([{"id": 3, "name": "במבה נוגט 60 גרם"}])
        if "FROM products WHERE id IN" in sql:
            return _Result([{"id": 1, "name": "במבה 60 גרם", "barcode": "1", "manufacturer": None,
                             "unit_of_measure": None, "is_weighted": False}])
        if "JOIN prices pr" in sql:
            exact = ", ".join(f'"{n}": "{n}.00"' for n in range(1, 14))
            return _Result([(1, '{%s, "99": "50.00"}' % exact), (2, '{"15": "15.00"}'), (3, '{"14": "14.00"}')])
        if "FROM stores s" in sql:
            return _Result([
                {"store_id": n, "chain_id": "B" if n == 99 else "A", "chain_name": "B" if n == 99 else "A",
                 "store_name": f"סניף {n}", "address": f"רחוב {n}", "city": "חיפה", "last_seen_at": SEEN}
                for n in [*range(1, 16), 99]
            ])
        return _Result()


@pytest.fixture(autouse=True)
def _city(monkeypatch):
    comparison.clear_caches()
    promotions.clear_caches()
    monkeypatch.setattr(comparison, "_same_name_ids", lambda db, ids: {i: [2] for i in ids})
    monkeypatch.setattr(comparison, "_fuzzy_ids", lambda db, names: {i: [3] for i in names})
    monkeypatch.setattr(promotions, "canonical_ids_for", lambda db, ids: {})
    yield
    comparison.clear_caches()
    promotions.clear_caches()


def _compare(**kw) -> BasketCompareResponse:
    basket = [SimpleNamespace(product_id=1, quantity=1)]
    # Through the schema: a field it does not declare never reaches the page.
    return BasketCompareResponse.model_validate(comparison.compare_basket(_City(), "חיפה", basket, **kw))


def test_the_ranking_holds_every_branch_in_its_true_place():
    out = _compare()
    assert [r.store_id for r in out.ranking] == [*range(1, 16), 99]
    assert [r.rank for r in out.ranking] == list(range(1, 17))
    assert out.store_count == out.complete_store_count == 16


def test_a_branch_shown_in_detail_keeps_its_place_in_the_city():
    out = _compare()
    assert out.shown_store_count == len(out.stores) == 10
    assert (out.stores[-1].store_id, out.stores[-1].rank) == (99, 16)      # tenth on the page
    places = {r.store_id: r.rank for r in out.ranking}
    assert all(s.rank == places[s.store_id] for s in out.stores)


def test_every_line_says_what_was_priced():
    lines = {s.store_id: s.items[0] for s in _compare(limit=None).stores}
    assert (lines[1].match, lines[1].matched_name) == ("exact", None)
    assert (lines[15].match, lines[15].matched_name) == ("same_name", None)
    assert (lines[14].match, lines[14].matched_name) == ("similar", "במבה נוגט 60 גרם")
    assert [r.store_id for r in _compare().ranking if r.similar_count] == [14]


def test_exact_only_leaves_out_what_is_not_the_same_barcode():
    out = _compare(exact_only=True)
    assert [r.store_id for r in out.ranking] == [*range(1, 14), 99]
    assert {i.match for s in out.stores for i in s.items} == {"exact"}
    assert out.ranking[-1].rank == 14
    assert _compare().complete_store_count == 16         # and it is not remembered


def test_the_day_prices_were_loaded_is_sent_with_its_time_zone():
    out = _compare()
    assert out.ranking[0].prices_loaded_at == out.stores[0].prices_loaded_at == SEEN.replace(tzinfo=timezone.utc)
    assert '"prices_loaded_at":"2026-12-25T05:01:54Z"' in out.model_dump_json()


def test_a_partial_basket_is_listed_after_the_full_ones_and_has_no_place():
    def row(store, pid, price):
        return {"store_id": store, "chain_id": "A", "chain_name": "A", "store_name": str(store),
                "address": str(store), "city": "חיפה", "product_id": pid, "price": Decimal(price)}

    out = comparison.build_comparison("חיפה", [1, 2], {1: Decimal(1), 2: Decimal(1)}, {},
                                      [row(1, 1, "9"), row(1, 2, "9"), row(2, 1, "1")])
    assert [(r["store_id"], r["rank"], r["missing_count"]) for r in out["ranking"]] == [(1, 1, 0), (2, None, 1)]


def test_an_average_that_lacks_a_product_says_so(monkeypatch):
    monkeypatch.setattr(comparison, "_coverage", lambda db, ids: {1: [("A", Decimal("30"), 3)], 2: []})
    basket = [SimpleNamespace(product_id=1, quantity=1), SimpleNamespace(product_id=2, quantity=1)]
    out = comparison.basket_summary(None, basket)
    assert (out["item_count"], out["priced_count"], out["estimated_total"]) == (2, 1, 10.0)

"""On TiDB a load writes only what differs from what is saved.

Every upsert is billed there, even one that changes nothing. Sending the whole
country again each night used up the monthly quota and closed the database.
"""
from collections import namedtuple
from datetime import datetime
from decimal import Decimal as D

import pytest

from etl.loader import Loader, as_saved
from etl.promotions import _PROMO_COMPARED, _Saved


class _Url:
    host = "x.tidbcloud.com"


class _Engine:
    url = _Url()

    def execution_options(self, **_):
        return self


@pytest.fixture
def loader(monkeypatch):
    ld = Loader(_Engine())
    ld.answers, ld.asked = {}, []

    def read(_stmt, params, what):
        ld.asked.append((what, params))
        return ld.answers.get(what, [])

    monkeypatch.setattr(ld, "_read", read)
    return ld


def _price(pid, price, **over):
    return {"product_id": pid, "store_id": 1, "price": D(price), "unit_price": None,
            "allow_discount": True, "item_status": None,
            "price_update_time": datetime(2026, 12, 24), **over}


def test_only_new_and_changed_prices_are_written(loader):
    loader.answers["saved prices"] = [
        (1, D("5.90"), None, 1, None), (2, D("7.00"), None, 1, None), (3, D("9.00"), None, 0, None),
    ]
    rows = [_price(1, "5.9"), _price(2, "7.50"), _price(3, "9"), _price(4, "1")]
    assert [r["product_id"] for r in loader.changed_prices(rows)] == [2, 3, 4]


def test_a_new_date_alone_is_not_a_change(loader):
    loader.answers["saved prices"] = [(1, D("5.90"), None, 1, None)]
    assert loader.changed_prices([_price(1, "5.90", price_update_time=datetime(2030, 1, 1))]) == []


def test_a_branch_is_read_once_and_its_last_price_wins(loader):
    loader.answers["saved prices"] = [(1, D("5.90"), None, 1, None)]
    first = loader.changed_prices([_price(1, "6.00")])
    back = loader.changed_prices([_price(1, "5.90")])      # the file lists it again
    assert [r["price"] for r in first + back] == [D("6.00"), D("5.90")]
    assert len(loader.asked) == 1


def test_values_are_compared_as_the_column_stores_them():
    assert as_saved(D("19.905"), 2) == as_saved(D("19.91"), 2)
    assert as_saved(19.9, 2) == D("19.90")
    assert as_saved(True, 0) == as_saved(1, 0)
    assert as_saved(None, 2) is None and as_saved(0, 2) is not None


Saved = namedtuple("Saved", "barcode name manufacturer unit_qty quantity unit_of_measure is_weighted")


def test_a_product_is_written_only_when_the_upsert_would_change_it(loader):
    loader.answers["saved products"] = [Saved("1", "חלב", "תנובה", "ליטר", D("1.000"), None, 0)]

    def product(**over):
        return {"barcode": "1", "name": "חלב", "manufacturer": "תנובה", "unit_qty": "ליטר",
                "quantity": D("1"), "unit_of_measure": None, "is_weighted": False, **over}

    assert loader.changed_products([product()]) == []
    assert loader.changed_products([product(manufacturer=None)]) == []   # keeps the saved one
    for change in ({"name": "חלב 3%"}, {"unit_of_measure": "ל"}, {"is_weighted": True}, {"barcode": "2"}):
        assert len(loader.changed_products([product(**change)])) == 1, change


def _promo(**over):
    base = {c: None for c, _ in _PROMO_COMPARED}
    return {**base, "chain_id": "c", "store_id": 1, "promo_id_src": "p", "description": "3 ב־19",
            "reward_kind": "BUNDLE_PRICE", "discounted_price": D("19"), "min_qty": D("3"),
            "allow_stacking": 0, "ends_at": datetime(2027, 1, 3, 23, 59), **over}


def _stored(promo, **over):
    return ("p", *({**promo, **over}[c] for c, _ in _PROMO_COMPARED))


def test_an_unchanged_promotion_is_not_written_again(loader):
    loader.answers["saved promotions"] = [
        _stored(_promo(), discounted_price=D("19.00"), min_qty=D("3.000"))]
    assert _Saved(loader).changed_headers([_promo()]) == []


def test_a_retired_promotion_that_returns_gets_its_dates_back(loader):
    loader.answers["saved promotions"] = [_stored(_promo(), ends_at=datetime(2026, 12, 23))]
    assert len(_Saved(loader).changed_headers([_promo()])) == 1


def test_only_missing_links_are_written(loader):
    loader.answers["saved promotion items"] = [(7, 100, 0)]
    links = [{"promotion_id": 7, "canonical_id": c, "is_gift": g} for c, g in ((100, 0), (100, 1), (101, 0))]
    assert _Saved(loader).new_links(links) == links[1:]


def test_other_databases_are_written_as_before(loader):
    loader.is_tidb = False
    assert _Saved(loader).changed_headers([_promo()]) == [_promo()]
    assert _Saved(loader).new_links([{"promotion_id": 7}]) == [{"promotion_id": 7}]
    assert loader.asked == []

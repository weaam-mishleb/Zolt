"""Hand-checked cities for branches whose feed names none (etl/store_cities.json)."""
from __future__ import annotations

import json
import pathlib

from etl import cities
from etl.normalize import normalize_store

FILE = pathlib.Path(cities.__file__).with_name("store_cities.json")


def _row(**kw):
    base = {"chainid": "7290492000005", "subchainid": "1", "storeid": "535",
            "storename": "Am-pm שנקין59", "address": "שנקין 59", "city": None}
    base.update(kw)
    return base


def test_override_fills_a_missing_city():
    assert normalize_store(_row(), "x")["city"] == "תל אביב"


def test_feed_city_wins_over_the_override():
    assert normalize_store(_row(city="חיפה"), "x")["city"] == "חיפה"


def test_unknown_branch_stays_without_a_city():
    assert normalize_store(_row(storeid="99999", storename="סניף", address=None), "x")["city"] is None


def test_every_entry_has_a_city_and_evidence():
    stores = json.loads(FILE.read_text(encoding="utf-8"))["stores"]
    assert stores
    for key, v in stores.items():
        assert key.count("/") == 2, key
        assert v["city"].strip() and v["why"].strip(), key

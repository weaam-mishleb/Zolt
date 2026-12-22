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


def _netanya(city):
    return normalize_store({"chainid": "7290058249350", "subchainid": "000", "storeid": "026",
                            "storename": "וולט מרקט | נתניה פולג", "address": "התרופה 4 נתניה",
                            "city": city}, "x")["city"]


def test_a_known_wrong_feed_city_is_corrected():
    assert _netanya("נס ציונה") == "נתניה"


def test_a_correction_stops_once_the_feed_changes():
    assert _netanya("חיפה") == "חיפה"


def test_corrections_name_real_places_and_carry_evidence():
    fixes = json.loads(FILE.read_text(encoding="utf-8"))["corrections"]
    known = {cities.canonical_city(n) for n in cities.LOCALITY_CODE_TO_NAME.values()}
    for key, v in fixes.items():
        assert key.count("/") == 2 and v["was"] != v["city"] and v["why"].strip(), key
        assert v["city"] in known, key


def test_a_blank_store_city_is_not_taken_from_the_row_above(tmp_path, monkeypatch):
    """Unlike prices, a blank in a store file can be truly empty."""
    from etl import run
    f = tmp_path / "s.csv"
    f.write_text("chainid,subchainid,storeid,storename,address,city\n"
                 "1,1,790,דיל רמלה,משה לוי 10,רמלה\n,,787,BE אריאל,,\n", encoding="utf-8")
    monkeypatch.setattr(run, "store_file", lambda *a: f)
    monkeypatch.setattr(run, "CHAINS", {"x": "x"})
    seen = []

    class _Loader:
        def upsert_stores(self, rows): seen.extend(rows)
        def load_store_map(self): return {}

    run.load_stores(tmp_path, ["x"], _Loader())
    assert [r["city"] for r in seen] == ["רמלה", "אריאל"]

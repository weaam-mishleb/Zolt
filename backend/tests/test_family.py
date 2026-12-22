"""Other flavors and similar products: the rules, the query plan, the endpoint.

DB-free, like test_substitutes. The names are real ones from the feeds.
"""
from __future__ import annotations

import os

import pytest

os.environ.setdefault("SCHEDULER_ENABLED", "false")

from fastapi.testclient import TestClient  # noqa: E402

from backend.app.main import app  # noqa: E402
from backend.app.services import family as F  # noqa: E402
from backend.app.services import search  # noqa: E402

client = TestClient(app)


def _p(pid, name, availability=100, quantity=None, unit_qty="גרם", **kw):
    return {
        "id": pid, "name": name, "name_norm": name, "barcode": f"729{pid:010d}",
        "manufacturer": None, "unit_qty": unit_qty, "quantity": quantity,
        "unit_of_measure": None, "is_weighted": 0, "availability": availability, **kw,
    }


@pytest.mark.parametrize("name, line", [
    ("מעדן פרו בטעם פסק זמן", ["מעדן", "פרו"]),
    ("מעדן PRO שוקולד", ["מעדן", "פרו"]),
    ("יוגורט דנונה פרו וניל 20 ג' חלבון", ["דנונה", "פרו"]),
    ("דנונה פרו פיסטוק 20 גרם ללא סוכר", ["דנונה", "פרו"]),
    ("יוגורט חלבון GO לבן סמיך 200 גר", ["יוגורט", "גו"]),
    ("במבה במילוי קרם נוגט - 60 גרם", ["במבה"]),
    ("במבה מאנצ׳ בטעם צ׳דר", ["במבה", "מאנצ"]),
    ("במבה מאנצ' צ'דר 150 גרם", ["במבה", "מאנצ"]),
    ("חלב תנובה 1% 1 ליטר - מחיר מפוקח", ["חלב", "תנובה"]),
    ("7290000", []),
    (None, []),
])
def test_line(name, line):
    assert F.line_words(name) == line


@pytest.mark.parametrize("name, label, keys", [
    ("מעדן פרו בטעם פסק זמן", "פסק זמן", ["פסק זמן"]),
    ("במבה במילוי קרם נוגט - 60 גרם", "קרם נוגט", ["נוגט"]),
    ("במבה מאנצ' צ'דר 150 גרם", "צ׳דר", ["צ׳דר"]),
    ("יוגורט דנונה פרו 20 גרם חלבון עם שכבה בטעם פירות יער", "פירות יער", ["פירות יער"]),
    ("דנונה פרו ללא סוכר בננה טופי 200 גרם", "בננה טופי", ["בננה", "טופי"]),
    ("מילקי  מיני בטעם שוק", "שוקולד", ["שוקולד"]),        # cut by the feed
    ("חלב תנובה בטעם של פעם 3.8% - 1 ליטר", None, []),
    ("חלב לקפה 2% תנובה - 800 מ״ל", None, []),
    ("במבה - 80 גרם", None, []),
])
def test_flavor(name, label, keys):
    assert F.flavor(name) == (label, keys)


def _names(rows):
    return [r["name"] for r in rows]


def test_pro_pudding_gets_its_flavors_then_protein_puddings():
    me = _p(1, "מעדן פרו בטעם פסק זמן")
    found = F.build(me, [
        me,
        _p(2, "מעדן פרו שוקולד", 12),
        _p(3, "מעדן חלב מועשר בחלבון בטעם שוקולד", 1177),
        _p(4, "מעדן גו חלבון וניל", 300),
        _p(5, "יוגורט חלבון פרו קרם לימון", 200),
        _p(6, "מעדן הגולן בטעם וניל", 1344),
        _p(7, "פרו משור - סכין מדור", 15),
    ])
    assert _names(found["family"]) == ["מעדן פרו שוקולד"]
    # Protein only, cups of the same kind first; never the ordinary one or a saw.
    assert [r["id"] for r in found["similar"]] == [3, 4, 5]


def test_strauss_pro_puddings_are_filed_without_the_word_pro():
    maker = {"manufacturer": 'שטראוס בריאות בע"מ'}
    me = _p(1, "מעדן פרו בטעם פסק זמן", **maker)
    found = F.build(me, [
        me,
        _p(2, "מעדן חלב מועשר בחלבון בטעם שוקולד", 1177, **maker),
        _p(3, "מעדן חלב מועשר בחלבון בטעם וניל", 50, manufacturer="אחר"),
    ])
    assert [r["id"] for r in found["family"]] == [2]


def test_family_spans_both_spellings_of_the_line():
    me = _p(1, "יוגורט דנונה פרו וניל 20 ג' חלבון")
    found = F.build(me, [me, _p(2, "דנונה פרו פיסטוק 20 גרם"), _p(3, "יוגורט יווני 5%")])
    assert _names(found["family"]) == ["דנונה פרו פיסטוק 20 גרם"]


def test_a_whole_kind_is_not_a_family():
    me = _p(1, "יוגורט 3%")
    found = F.build(me, [me, _p(2, "יוגורט תות"), _p(3, "יוגורט וניל")])
    assert found["family"] == []
    assert len(found["similar"]) == 2


def test_washing_powder_has_no_soup_powder_beside_it():
    me = _p(1, "אבקת כביסה סנו מקסימה 1.25 ק״ג")
    found = F.build(me, [me, _p(2, "אבקת מרק עוף"), _p(3, "אבקת כביסה קולון 2.5 ק״ג")])
    assert _names(found["family"] + found["similar"]) == ["אבקת כביסה קולון 2.5 ק״ג"]


def test_a_bare_pro_name_leads_nowhere():
    me = _p(1, "PRO 20")
    assert F.build(me, [me, _p(2, "פרו פיתה 560 גרם")]) == {"line": None, "family": [], "similar": []}


def test_the_same_product_is_listed_once():
    me = _p(1, "במבה - 80 גרם", quantity=80)
    found = F.build(me, [
        me,
        _p(2, "במבה - 80 גרם", 900, quantity=80),              # itself, under another code
        _p(3, "במבה מאנצ׳ בטעם ברביקיו", 949, quantity=60),
        _p(4, "במבה מאנצ' ברביקיו", 5),                          # no size
        _p(5, "במבה מאנצ' ברביקיו 150 גרם", 610, quantity=150),  # another size
    ])
    assert [r["id"] for r in found["family"]] == [3, 5]


class _Result:
    def __init__(self, rows):
        self._rows = rows

    def mappings(self):
        return self

    def all(self):
        return self._rows


class _Session:
    def __init__(self, *answers):
        self.answers, self.sql = list(answers), []

    def execute(self, stmt, params=None):
        self.sql.append(str(stmt))
        return _Result(self.answers.pop(0))


@pytest.fixture(autouse=True)
def _fresh():
    F._family_cache.clear()
    F._price_cache.clear()


def test_queries_are_capped_scans_and_the_second_visit_reads_nothing(monkeypatch):
    me = _p(1, "מעדן פרו בטעם פסק זמן")
    monkeypatch.setattr(F.S, "_fetch_originals", lambda db, ids: {1: me})
    monkeypatch.setattr(F.S, "_fetch_city_prices", lambda db, city, ids: {2: 5.9})
    db = _Session([me, _p(3, "מעדן פרו וניל", 90), _p(2, "מעדן פרו שוקולד", 12)])
    out = F.find_family(db, 1, "חיפה")
    assert [(r["id"], r["price"]) for r in out["family"]] == [(2, 5.9), (3, None)]  # sold here first
    assert out["family"][0]["flavors"] == ["שוקולד"]
    assert len(db.sql) == 1
    for part in db.sql[0].split(" UNION "):
        assert "name_norm LIKE" in part and "LIMIT :cap" in part
    F.find_family(db, 1, "חיפה")
    assert len(db.sql) == 1


def test_endpoint(monkeypatch):
    me = _p(1, "מעדן פרו בטעם פסק זמן")
    row = F._out(me, {})
    monkeypatch.setattr(F, "find_family", lambda db, pid, city: (
        {"product": row, "family": [], "similar": [row]} if pid == 1 else None))
    ok = client.get("/products/1/family")
    assert ok.status_code == 200 and ok.json()["similar"][0]["flavor"] == "פסק זמן"
    assert client.get("/products/2/family").status_code == 404
    assert client.get("/products/0/family").status_code == 422


def test_search_tries_the_other_alphabet_only_when_empty(monkeypatch):
    assert search._other_alphabet("מעדן pro") == "מעדן פרו"
    assert search._other_alphabet("לחם פרו") == "לחם pro"
    assert search._other_alphabet("חלב") is None

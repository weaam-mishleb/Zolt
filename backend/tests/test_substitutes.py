"""Cheaper substitutes: the pure rules, the query plan, and the endpoint.

DB-free: the service's rules are pure functions, `find_substitutes` runs
against a fake session that answers its three statements, and the endpoint is
exercised with the service stubbed out.
"""
from __future__ import annotations

import os
from decimal import Decimal

import pytest

os.environ.setdefault("SCHEDULER_ENABLED", "false")

from fastapi.testclient import TestClient  # noqa: E402

from backend.app.main import app  # noqa: E402
from backend.app.services import substitutes as S  # noqa: E402

client = TestClient(app)


def _p(pid, name, unit_qty="מיליליטר", quantity=1000, price=None, **kw):
    row = {
        "id": pid, "name": name, "barcode": f"729{pid:010d}", "manufacturer": kw.pop("manufacturer", None),
        "unit_qty": unit_qty, "quantity": quantity, "unit_of_measure": None,
        "is_weighted": kw.pop("is_weighted", False), "availability": kw.pop("availability", 100),
    }
    if price is not None:
        row["price"] = Decimal(str(price))
    row.update(kw)
    return row


SOY = _p(1, "משקה סויה מועשר בסידן אלטרנטיב - 1 ליטר", manufacturer="תנובה חלב")


# ── unit_family ──────────────────────────────────────────────────
@pytest.mark.parametrize(
    "unit_qty, quantity, expected",
    [
        ("מיליליטר", 1000, ("measure", Decimal("1000"))),
        ("גרם", 250, ("measure", Decimal("250"))),
        ("גרמים", 500, ("measure", Decimal("500"))),
        ('מ"ל', 330, ("measure", Decimal("330"))),
        ("מ״ל", 330, ("measure", Decimal("330"))),
        ("ליטר", 1, ("measure", Decimal("1000"))),
        ("ליטר", "1.5", ("measure", Decimal("1500.0"))),
        ("קילוגרם", 1, ("measure", Decimal("1000"))),
        ('ק"ג', 2, ("measure", Decimal("2000"))),
        # The feeds also send kilos already in grams: '1000 קילוגרם'.
        ("קילוגרם", 1000, ("measure", Decimal("1000"))),
        ("יחידות", 12, ("units", Decimal("12"))),
        ("יחידה", 1, ("units", Decimal("1"))),
    ],
)
def test_unit_family_normalizes_units(unit_qty, quantity, expected):
    assert S.unit_family(unit_qty, quantity) == expected


def test_mass_and_volume_are_one_family():
    # The feeds label a 1-liter drink as 1000 גרם; both must compare.
    assert S.unit_family("גרם", 1000) == S.unit_family("ליטר", 1)


@pytest.mark.parametrize(
    "unit_qty, quantity",
    [
        (None, 5),            # no unit
        ("00000", 500),       # junk unit
        ("מטרים", 10),        # not a measure we compare
        ("גרם", None),        # no quantity
        ("גרם", 0),
        ("יחידות", 0),
        ("גרמים", 1),         # '1 גרמים' is a kilo of flour in the wrong field
    ],
)
def test_unit_family_unknown_or_missing_is_none(unit_qty, quantity):
    assert S.unit_family(unit_qty, quantity) is None


def test_unit_label():
    assert S.unit_label("measure", "מיליליטר", "משקה סויה") == "לליטר"
    assert S.unit_label("measure", "גרם", "משקה סויה - 1 ליטר") == "לליטר"   # name wins
    assert S.unit_label("measure", "גרם", "קוטג׳ 5%") == "לק״ג"
    assert S.unit_label("units", "יחידות", "ביצים 12") == "ליחידה"


# ── stem ─────────────────────────────────────────────────────────
@pytest.mark.parametrize(
    "name, manufacturer, expected",
    [
        ("משקה סויה מועשר בסידן אלטרנטיב - 1 ליטר", "תנובה חלב", "משקה סויה"),
        ("שמן קנולה 1 ליטר", None, "שמן קנולה"),
        # A brand in second place would limit the search to that brand.
        ("חלב תנובה מהדרין 3% 1 ליטר", "תנובה", "חלב"),
        ("קוטג׳ שטראוס 5% - 250 גרם", None, "קוטג'"),
        # Stops at the first number: the stem is a literal prefix of the name.
        ("במבה 80 גרם", "אסם", "במבה"),
        # Bidi marks some feeds put in names are not part of the stem.
        ("\u202bנסקפה טייסטרס צ'ויס", None, "נסקפה טייסטרס"),
        # 'בטעם' does not end a stem — the flavor after it says what it is.
        ("ממרח בטעם עוגיות לוטוס", None, "ממרח בטעם עוגיות"),
    ],
)
def test_stem(name, manufacturer, expected):
    assert S.stem(name, manufacturer) == expected


@pytest.mark.parametrize(
    "name",
    [
        "7290000537603",          # a barcode for a name
        "פחית קוקה קולה 330",     # opens with packaging
        "מי עדן 1.5 ליטר",        # 'מי' alone would match 2,000+ products
        None,
        "",
    ],
)
def test_stem_none_when_name_says_nothing(name):
    assert S.stem(name, "עדן") is None


# ── choose_substitute ────────────────────────────────────────────
def test_picks_cheapest_per_unit_and_reports_saving():
    alpro = _p(2, "משקה סויה אלפרו - 1 ליטר", price="7.50")
    vitasoy = _p(3, "משקה סויה ויטה - 1 ליטר", price="8.50")
    out = S.choose_substitute(SOY, Decimal("10.00"), [vitasoy, alpro])
    assert out["substitute"]["id"] == 2
    assert out["product_id"] == 1
    assert out["price"] == 7.5 and out["unit_price"] == 7.5
    assert out["original_price"] == 10.0 and out["original_unit_price"] == 10.0
    assert out["saving_pct"] == 25.0
    assert out["unit_label"] == "לליטר"


def test_compares_per_unit_not_per_package():
    # 1.5 L at ₪12 is ₪8/L: 20% cheaper per liter though dearer per package.
    big = _p(2, "משקה סויה אלפרו - 1.5 ליטר", quantity=1500, price="12.00")
    out = S.choose_substitute(SOY, Decimal("10.00"), [big])
    assert out["unit_price"] == 8.0 and out["saving_pct"] == 20.0


def test_below_fifteen_percent_is_not_suggested():
    near = _p(2, "משקה סויה אלפרו - 1 ליטר", price="8.60")     # 14% cheaper
    assert S.choose_substitute(SOY, Decimal("10.00"), [near]) is None
    at = _p(3, "משקה סויה ויטה - 1 ליטר", price="8.50")        # exactly 15%
    assert S.choose_substitute(SOY, Decimal("10.00"), [at])["substitute"]["id"] == 3


def test_implausible_saving_is_a_data_error_not_a_bargain():
    bogus = _p(2, "משקה סויה אלפרו - 1 ליטר", price="2.00")     # 80% cheaper
    assert S.choose_substitute(SOY, Decimal("10.00"), [bogus]) is None


@pytest.mark.parametrize("quantity, ok", [(400, False), (500, True), (2000, True), (2100, False)])
def test_size_gate_half_to_double(quantity, ok):
    cand = _p(2, "משקה סויה אלפרו", quantity=quantity, price=str(quantity / 1000 * 7))
    out = S.choose_substitute(SOY, Decimal("10.00"), [cand])
    assert (out is not None) is ok


def test_never_suggests_itself_or_its_twin():
    itself = {**SOY, "price": Decimal("5.00")}
    # The same product under another chain's barcode: same name, other id.
    twin = _p(9, "  משקה סויה מועשר   בסידן אלטרנטיב - 1 ליטר ", price="5.00")
    assert S.choose_substitute(SOY, Decimal("10.00"), [itself, twin]) is None


def test_weighted_products_are_skipped():
    cand = _p(2, "משקה סויה אלפרו - 1 ליטר", price="7.00")
    assert S.choose_substitute({**SOY, "is_weighted": True}, Decimal("10.00"), [cand]) is None
    weighed = _p(3, "משקה סויה ויטה", price="7.00", is_weighted=True)
    assert S.choose_substitute(SOY, Decimal("10.00"), [weighed]) is None


def test_different_family_is_not_compared():
    units = _p(2, "משקה סויה אלפרו", unit_qty="יחידות", quantity=1, price="3.00")
    assert S.choose_substitute(SOY, Decimal("10.00"), [units]) is None


def test_other_kind_of_product_is_not_a_substitute():
    milk = _p(2, "משקה שקדים אלפרו - 1 ליטר", price="7.00")
    assert S.choose_substitute(SOY, Decimal("10.00"), [milk]) is None


def test_fat_percentage_must_agree_when_both_state_it():
    cottage = _p(1, "קוטג׳ שטראוס 5% 250 גרם", unit_qty="גרם", quantity=250, manufacturer="שטראוס")
    nine = _p(2, "קוטג׳ תנובה 9% 250 גרם", unit_qty="גרם", quantity=250, price="4.00")
    five = _p(3, "קוטג' תנובה 5% 250 גרם", unit_qty="גרם", quantity=250, price="4.50")
    out = S.choose_substitute(cottage, Decimal("6.00"), [nine, five])
    assert out["substitute"]["id"] == 3       # and the geresh spelling differs
    assert out["unit_label"] == "לק״ג"


def test_flavor_must_agree():
    tea = _p(1, "תה ירוק נענע ויסוצקי 25 שקיקים", unit_qty="גרם", quantity=37)
    mango = _p(2, "תה ירוק בטעם מנגו", unit_qty="גרם", quantity=37, price="10.00")
    mint = _p(3, "תה ירוק בטעם נענע", unit_qty="גרם", quantity=37, price="12.00")
    assert S.choose_substitute(tea, Decimal("20.00"), [mango, mint])["substitute"]["id"] == 3


def test_one_word_stem_keeps_the_next_word():
    mousse = _p(1, "יוגורט מולר קציפת מנגו", unit_qty="גרם", quantity=150)
    plain = _p(2, "יוגורט תנובה 1.5%", unit_qty="גרם", quantity=150, price="2.00")
    assert S.choose_substitute(mousse, Decimal("4.00"), [plain]) is None


def test_multipack_only_replaces_multipack():
    single = _p(1, "ביסלי גריל 70 גרם", unit_qty="גרם", quantity=70)
    pack = _p(2, "ביסלי גריל מארז 4*70 גרם", unit_qty="גרם", quantity=70, price="1.00")
    assert S.choose_substitute(single, Decimal("5.00"), [pack]) is None


def test_unit_priced_items_need_the_same_count_in_the_name():
    eggs = _p(1, "ביצים חופש 12 L", unit_qty="יחידות", quantity=12)
    ten = _p(2, "ביצים חופש 10 L", unit_qty="יחידות", quantity=12, price="12.00")
    twelve = _p(3, "ביצים חופש 12 L משק", unit_qty="יחידות", quantity=12, price="15.00")
    out = S.choose_substitute(eggs, Decimal("20.00"), [ten, twelve])
    assert out["substitute"]["id"] == 3 and out["unit_label"] == "ליחידה"


def test_no_city_price_means_no_suggestion():
    cand = _p(2, "משקה סויה אלפרו - 1 ליטר", price="7.00")
    assert S.choose_substitute(SOY, None, [cand]) is None
    unpriced = _p(3, "משקה סויה ויטה - 1 ליטר")
    unpriced["price"] = None
    assert S.choose_substitute(SOY, Decimal("10.00"), [unpriced]) is None


# ── find_substitutes: query plan and cache ───────────────────────
class _Result:
    def __init__(self, rows):
        self._rows = rows

    def mappings(self):
        return self

    def all(self):
        return self._rows


class FakeDB:
    """Answers the service's three statements from canned rows."""

    def __init__(self, products, prices, store_prices=None):
        self.products = products
        self.prices = prices                      # city-wide MIN per product
        self.store_prices = store_prices or {}    # {store_id: {product_id: price}}
        self.calls: list[str] = []

    def execute(self, stmt, params=None):
        sql = str(stmt)
        self.calls.append(sql)
        if "MIN(pr.price)" in sql and "store_id" in params:
            assert "s.city" not in sql                            # that branch only
            at = self.store_prices.get(params["store_id"], {})
            return _Result([(pid, at[pid]) for pid in params["pids"] if pid in at])
        if "MIN(pr.price)" in sql:
            assert "s.city = :city" in sql and "chain_load" in sql   # live branches only
            return _Result([(pid, self.prices[pid]) for pid in params["pids"] if pid in self.prices])
        if "LIKE" in sql:
            stems = [v[:-1] for k, v in params.items() if k.startswith("s")]
            return _Result([p for p in self.products if any(p["name"].startswith(s) for s in stems)])
        return _Result([p for p in self.products if p["id"] in params["ids"]])


@pytest.fixture(autouse=True)
def _fresh_cache():
    S.substitutes_cache.clear()
    yield
    S.substitutes_cache.clear()


def _db():
    alpro = _p(2, "משקה סויה אלפרו - 1 ליטר")
    twin = _p(9, "משקה סויה מועשר בסידן אלטרנטיב - 1 ליטר")
    oil = _p(4, "שמן קנולה 1 ליטר")
    return FakeDB([SOY, alpro, twin, oil], {1: Decimal("10.00"), 9: Decimal("9.00"), 2: Decimal("6.30")})


def test_find_substitutes_whole_basket_in_three_queries():
    db = _db()
    out = S.find_substitutes(db, "תל אביב", [4, 1])
    assert len(db.calls) == 3
    assert [o["product_id"] for o in out] == [1]           # the oil has nothing cheaper
    # The baseline is the cheapest of the original and its twin (₪9, not ₪10).
    assert out[0]["original_price"] == 9.0 and out[0]["saving_pct"] == 30.0


def test_find_substitutes_is_cached_per_city_and_basket():
    db = _db()
    first = S.find_substitutes(db, "תל אביב", [1, 4])
    first[0]["price"] = -1                                   # a caller mutating its copy
    again = S.find_substitutes(db, "תל אביב", [4, 1])        # same basket, other order
    assert len(db.calls) == 3 and again[0]["price"] == 6.3
    S.find_substitutes(db, "אריאל", [1, 4])
    assert len(db.calls) == 6


# Rami Levy's private label is the city's cheapest, but the winning branch
# (Shufersal, store 7) does not sell it; it sells Alpro.
RAMI_ONLY = _p(5, "משקה סויה רמי לוי - 1 ליטר")


def _store_db():
    alpro = _p(2, "משקה סויה אלפרו - 1 ליטר")
    return FakeDB(
        [SOY, alpro, RAMI_ONLY],
        {1: Decimal("10.00"), 2: Decimal("7.00"), 5: Decimal("5.00")},
        store_prices={
            7: {1: Decimal("11.00"), 2: Decimal("8.00")},
            8: {1: Decimal("9.50"), 5: Decimal("5.00")},
        },
    )


def test_with_store_a_candidate_that_store_does_not_sell_is_not_offered():
    out = S.find_substitutes(_store_db(), "תל אביב", [1], store_id=7)
    assert [o["substitute"]["id"] for o in out] == [2]       # not the city-cheapest 5


def test_with_store_prices_come_from_that_store():
    out = S.find_substitutes(_store_db(), "תל אביב", [1], store_id=7)
    assert out[0]["original_price"] == 11.0 and out[0]["price"] == 8.0
    assert out[0]["saving_pct"] == pytest.approx(27.3)
    # Store 8 sells the private label: there it is the suggestion, at its price.
    out8 = S.find_substitutes(_store_db(), "תל אביב", [1], store_id=8)
    assert out8[0]["substitute"]["id"] == 5 and out8[0]["original_price"] == 9.5


def test_with_store_an_item_it_does_not_price_gets_no_suggestion():
    db = _store_db()
    db.store_prices[9] = {2: Decimal("6.00"), 5: Decimal("4.00")}   # no price for item 1
    assert S.find_substitutes(db, "תל אביב", [1], store_id=9) == []


def test_without_store_prices_stay_city_wide():
    out = S.find_substitutes(_store_db(), "תל אביב", [1])
    assert out[0]["substitute"]["id"] == 5
    assert out[0]["original_price"] == 10.0 and out[0]["price"] == 5.0


def test_store_is_part_of_the_cache_key():
    db = _store_db()
    city = S.find_substitutes(db, "תל אביב", [1])
    at7 = S.find_substitutes(db, "תל אביב", [1], store_id=7)
    assert city[0]["substitute"]["id"] == 5 and at7[0]["substitute"]["id"] == 2
    assert len(db.calls) == 6
    S.find_substitutes(db, "תל אביב", [1], store_id=7)
    assert len(db.calls) == 6


def test_find_substitutes_empty_basket_runs_no_query():
    db = _db()
    assert S.find_substitutes(db, "תל אביב", []) == []
    assert db.calls == []


# ── endpoint ─────────────────────────────────────────────────────
def test_endpoint_rejects_empty_basket_like_compare():
    r = client.post("/basket/substitutes", json={"city": "תל אביב", "items": []})
    assert r.status_code == 400
    assert r.json()["detail"] == "Basket cannot be empty"


def test_endpoint_rejects_more_than_50_items():
    items = [{"product_id": i + 1, "quantity": 1} for i in range(51)]
    r = client.post("/basket/substitutes", json={"city": "תל אביב", "items": items})
    assert r.status_code == 400


def test_endpoint_returns_suggestions(monkeypatch):
    seen = {}

    def fake(db, city, ids, store_id=None):
        seen.update(city=city, ids=ids, store_id=store_id)
        return [{
            "product_id": 1,
            "substitute": {"id": 2, "name": "משקה סויה אלפרו", "barcode": "1",
                           "manufacturer": None, "unit_of_measure": None, "is_weighted": False},
            "price": 7.5, "unit_price": 7.5, "original_price": 10.0,
            "original_unit_price": 10.0, "saving_pct": 25.0, "unit_label": "לליטר",
        }]

    monkeypatch.setattr(S, "find_substitutes", fake)
    r = client.post("/basket/substitutes",
                    json={"city": "תל אביב", "items": [{"product_id": 1, "quantity": 2}]})
    assert r.status_code == 200
    assert seen == {"city": "תל אביב", "ids": [1], "store_id": None}
    body = r.json()
    assert body[0]["substitute"]["id"] == 2 and body[0]["unit_label"] == "לליטר"

    r = client.post("/basket/substitutes",
                    json={"city": "תל אביב", "store_id": 7,
                          "items": [{"product_id": 1, "quantity": 2}]})
    assert r.status_code == 200 and seen["store_id"] == 7

"""Unit tests for the promotion-format adapters (DB-free).

Every case here is a real shape found in the dataset. The object-vs-array tests
guard the trap that silently dropped every single-item promotion in the first
version of the loader.
"""
from __future__ import annotations

import json
from decimal import Decimal

import pytest

from etl.promo_formats import (
    EXTRACTORS,
    _as_list,
    _fit_rate,
    access_restriction,
    classify_reward,
    detect_family,
    extract_flat_family,
    extract_groups_family,
    extract_items_family,
    purchase_limit,
)
from etl.run import _read_csv_chunks


# ── format detection ────────────────────────────────────────────────────────
@pytest.mark.parametrize(
    "cols, expected",
    [
        (["chainid", "groups", "promotionid"], "groups"),
        (["chainid", "promotionitems", "promotionid"], "items"),
        (["chainid", "itemcode", "promotionid"], "flat"),
        (["chainid", "promotionid"], "unknown"),
        ([], "unknown"),
        # a file carrying both must resolve deterministically (groups wins)
        (["groups", "promotionitems"], "groups"),
    ],
)
def test_detect_family(cols, expected):
    assert detect_family(cols) == expected


def test_every_known_family_has_an_extractor():
    for fam in ("items", "groups", "flat"):
        assert fam in EXTRACTORS


# ── THE cardinality trap: {"item": {...}} vs {"item": [...]} ────────────────
def test_as_list_unwraps_single_object():
    assert _as_list({"item": {"itemcode": "1"}}, "item") == [{"itemcode": "1"}]


def test_as_list_keeps_array():
    node = {"item": [{"itemcode": "1"}, {"itemcode": "2"}]}
    assert len(_as_list(node, "item")) == 2


@pytest.mark.parametrize("node", [None, {}, {"item": None}, {"item": "x"}, []])
def test_as_list_tolerates_junk(node):
    assert _as_list(node, "item") == []


def test_items_family_single_item_is_not_dropped():
    """The exact regression: one item serialises as an OBJECT, not a list."""
    row = {
        "promotionid": "12952",
        "promotiondescription": "חומץ בלסמי-ב13.90",
        "discountedprice": "13.9",
        "promotionitems": json.dumps({"item": {"itemcode": "7290105966469", "isgiftitem": "0"}}),
    }
    (header, items), = extract_items_family(row)
    assert header["promo_id_src"] == "12952"
    assert [i["itemcode"] for i in items] == ["7290105966469"]


def test_items_family_multi_item_and_gifts():
    row = {
        "promotionid": "12951",
        "promotionitems": json.dumps({"item": [{"itemcode": "a"}, {"itemcode": "b"}]}),
        "giftsitems": json.dumps({"item": {"itemcode": "g"}}),
    }
    (header, items), = extract_items_family(row)
    assert header["has_gift"] is True
    assert {i["itemcode"] for i in items} == {"a", "b", "g"}
    assert [i["is_gift"] for i in items if i["itemcode"] == "g"] == [1]


# ── GROUPS family: pricing lives per-item, two levels deep ──────────────────
def _groups_row(n_groups=1):
    groups = [
        {
            "groupid": str(g + 1),
            "minpurchaseamount": "0.00",
            "discounttype": "NO_BODY",
            "promotionitems": {
                "promotionitem": [
                    {"itemcode": f"g{g}i{i}", "rewardtype": "10", "minqty": "2",
                     "maxqty": "NO_BODY", "discountrate": "30.50",
                     "discountedprice": "36.00"}
                    for i in range(2)
                ]
            },
        }
        for g in range(n_groups)
    ]
    node = {"group": groups[0] if n_groups == 1 else groups}
    return {
        "promotionid": "0001111223",
        "promotiondescription": "רביולי 2 ב 36",
        "promotionstartdatetime": "2026-06-01 00:00:00",
        "promotionenddatetime": "2026-07-04 23:59:00",
        "groups": json.dumps(node),
    }


def test_groups_family_hoists_per_item_pricing_to_the_header():
    (header, items), = extract_groups_family(_groups_row())
    assert header["discounted_price"] == 36
    assert header["min_qty"] == 2
    # 30.50 in the feed means 30.5%; the adapter stores it as a fraction.
    # Compared as Decimal — pytest.approx does not bridge Decimal/float.
    assert header["discount_rate"] == Decimal("0.305")
    assert header["max_qty"] is None                          # 'NO_BODY' → NULL
    assert header["min_basket_amount"] == 0
    assert len(items) == 2


# ── discount_rate has to fit DECIMAL(6,3) ───────────────────────────────────
def test_a_rate_that_cannot_be_a_fraction_is_dropped():
    """Victory ships 162 headers with rates like -94400. The whole-percent rule
    only fires above 1, so negatives were never normalized, and MySQL rejected
    the INSERT — killing that chain's entire promotion load over one row."""
    assert _fit_rate(Decimal("-94400")) is None
    assert _fit_rate(Decimal("1000")) is None
    assert _fit_rate(Decimal("-1000")) is None
    assert _fit_rate(None) is None


def test_storable_rates_are_left_alone():
    assert _fit_rate(Decimal("0.305")) == Decimal("0.305")
    assert _fit_rate(Decimal("999.999")) == Decimal("999.999")
    assert _fit_rate(Decimal("1.4286")) == Decimal("1.4286")   # real max in the feed
    assert _fit_rate(Decimal("-0.5")) == Decimal("-0.5")       # odd, but storable


def test_a_junk_rate_does_not_take_the_rest_of_the_promotion_with_it():
    """The row still loads; only the unusable field is dropped. These promos are
    FIXED_PRICE / NTH_FREE, which the engine prices from the other columns."""
    row = _groups_row()
    node = json.loads(row["groups"])
    node["group"]["promotionitems"]["promotionitem"][0]["discountrate"] = "-94400"
    row["groups"] = json.dumps(node)

    (header, items), = extract_groups_family(row)
    assert header["discount_rate"] is None
    assert header["discounted_price"] == 36        # still priced
    assert header["min_qty"] == 2
    assert len(items) == 2


def test_whole_percent_normalization_runs_before_the_bound():
    """3000 in the feed is 30%, and must survive — the bound is applied after
    the /100, not instead of it."""
    row = _groups_row()
    node = json.loads(row["groups"])
    node["group"]["promotionitems"]["promotionitem"][0]["discountrate"] = "3000"
    row["groups"] = json.dumps(node)

    (header, _), = extract_groups_family(row)
    assert header["discount_rate"] == Decimal("30")


def test_items_and_flat_families_guard_the_rate_too():
    items_row = {"promotionid": "1", "discountrate": "-94400",
                 "promotionitems": json.dumps({"item": {"itemcode": "123"}})}
    (header, _), = extract_items_family(items_row)
    assert header["discount_rate"] is None

    flat_row = {"promotionid": "1", "itemcode": "123", "discountrate": "-94400"}
    (header, _), = extract_flat_family(flat_row)
    assert header["discount_rate"] is None


def test_groups_family_keeps_multiple_groups_distinct():
    """Two groups under one promotionid must not collide on the unique key."""
    out = extract_groups_family(_groups_row(n_groups=2))
    assert len(out) == 2
    ids = {h["promo_id_src"] for h, _ in out}
    assert ids == {"0001111223#1", "0001111223#2"}


def test_groups_family_single_group_keeps_the_plain_id():
    (header, _), = extract_groups_family(_groups_row(n_groups=1))
    assert header["promo_id_src"] == "0001111223"


def test_groups_family_ignores_group_without_items():
    row = {"promotionid": "1", "groups": json.dumps({"group": {"groupid": "1"}})}
    assert extract_groups_family(row) == []


# ── FLAT family ─────────────────────────────────────────────────────────────
def test_flat_family_one_row_one_item():
    row = {"promotionid": "7", "itemcode": "123", "discountedprice": "9.9", "isgiftitem": "0"}
    (header, items), = extract_flat_family(row)
    assert header["promo_id_src"] == "7"
    assert items == [{"itemcode": "123", "is_gift": 0}]


def test_flat_family_without_itemcode_yields_no_items():
    (_, items), = extract_flat_family({"promotionid": "7", "itemcode": "NO_BODY"})
    assert items == []


# ── reward classification ───────────────────────────────────────────────────
@pytest.mark.parametrize(
    "header, expected",
    [
        ({"has_gift": True}, "NTH_FREE"),
        ({"discounted_price": 36, "min_qty": 2}, "BUNDLE_PRICE"),
        ({"discounted_price": 9.9, "min_qty": 1}, "FIXED_PRICE"),
        ({"discounted_price": 9.9}, "FIXED_PRICE"),          # min_qty absent → 1
        ({"discount_rate": 0.3}, "PCT_OFF"),
        ({"discounted_price": 0, "discount_rate": 1}, "UNKNOWN"),
        ({"min_basket_amount": 100}, "AMOUNT_OFF"),
        ({}, "UNKNOWN"),
        ({"discounted_price": 0, "discount_rate": 0}, "UNKNOWN"),
    ],
)
def test_classify_reward(header, expected):
    assert classify_reward(header) == expected


def test_gift_wins_over_price():
    """A gift promo priced as a bundle is still a 1+1 — the engine must see that."""
    assert classify_reward({"has_gift": True, "discounted_price": 36, "min_qty": 2}) == "NTH_FREE"


# ── the shapes that used to make promotions disappear ───────────────────────
def _group_row(groups, **kw):
    return {"promotionid": "77", "promotiondescription": "x",
            "groups": json.dumps({"group": groups}), **kw}


def _group(gid, *items, **kw):
    return {"groupid": gid, "minpurchaseamount": "0", **kw,
            "promotionitems": {"promotionitem": list(items)}}


def _it(code, reward="1", qty="1", price="", rate=""):
    return {"itemcode": code, "rewardtype": reward, "minqty": qty,
            "discountedprice": price, "discountrate": rate}


def test_isgiftitem_does_not_turn_a_price_into_a_gift():
    """In GROUPS files the column holds the minimum quantity, so '1' is not 'yes'."""
    row = _group_row(_group("1", _it("a", price="9.90")), isgiftitem="1")
    [(header, _)] = extract_groups_family(row)
    assert classify_reward(header) == "FIXED_PRICE"


@pytest.mark.parametrize("reverse", [False, True])
def test_one_plus_one_split_over_two_groups_becomes_one_offer(reverse):
    groups = [_group("1", _it("a", "0"), _it("b", "0")),
              _group("2", _it("a", "2", rate="100", price="0"), _it("b", "2", rate="100", price="0"))]
    [(header, items)] = extract_groups_family(_group_row(groups[::-1] if reverse else groups))
    assert classify_reward(header) == "NTH_FREE" and header["min_qty"] == 2
    assert header["promo_id_src"] == "77"
    assert {i["itemcode"] for i in items} == {"a", "b"} and not any(i["is_gift"] for i in items)


def test_buy_a_get_b_keeps_b_as_the_gift():
    groups = [_group("1", _it("a", "0", qty="2")), _group("2", _it("b", "2", rate="100", price="0"))]
    [(header, items)] = extract_groups_family(_group_row(groups))
    assert classify_reward(header) == "NTH_FREE" and header["min_qty"] == 2
    assert {(i["itemcode"], i["is_gift"]) for i in items} == {("a", 0), ("b", 1)}


def test_second_at_half_price():
    groups = [_group("1", _it("a", "0")), _group("2", _it("a", "2", rate="50", price="5"))]
    [(header, _)] = extract_groups_family(_group_row(groups))
    assert classify_reward(header) == "NTH_PCT"
    assert (header["min_qty"], header["discount_rate"]) == (2, Decimal("0.5"))


def test_a_tie_in_price_is_kept_but_never_priced():
    """'קנה א, קבל ב ב-₪5': ₪5 is not b's price for someone who buys only b."""
    groups = [_group("1", _it("a", "0")), _group("2", _it("b", "1", price="5"))]
    [(header, _)] = extract_groups_family(_group_row(groups))
    assert classify_reward(header) == "UNKNOWN"


def test_a_spend_threshold_moves_to_the_reward():
    groups = [_group("1", _it("0", "0"), minpurchaseamount="75"), _group("2", _it("b", price="5"))]
    [(header, _)] = extract_groups_family(_group_row(groups))
    assert classify_reward(header) == "FIXED_PRICE" and header["min_basket_amount"] == 75


def test_items_with_different_prices_become_separate_offers():
    row = _group_row(_group("1", _it("a", price="5"), _it("b", price="8"), _it("c", price="5")))
    got = {h["discounted_price"]: {i["itemcode"] for i in items}
           for h, items in extract_groups_family(row)}
    assert got == {Decimal("5"): {"a", "c"}, Decimal("8"): {"b"}}
    assert len({h["promo_id_src"] for h, _ in extract_groups_family(row)}) == 2


def test_different_prices_at_one_rate_are_a_percentage_offer():
    row = _group_row(_group("1", _it("a", price="8", rate="20"), _it("b", price="16", rate="20")))
    [(header, items)] = extract_groups_family(row)
    assert classify_reward(header) == "PCT_OFF" and header["discount_rate"] == Decimal("0.2")
    assert len(items) == 2


def test_an_items_row_inside_a_groups_file_is_not_dropped():
    row = {"promotionid": "5", "groups": "''", "discountedprice": "7.90", "minqty": "1",
           "promotionitems": json.dumps({"item": [{"itemcode": "a"}]})}
    [(header, items)] = extract_groups_family(row)
    assert header["discounted_price"] == Decimal("7.90") and len(items) == 1


def test_city_market_unit_prices_become_a_bundle_total():
    row = {"promotionid": "5", "promotionitems": json.dumps(
        {"promotionitem": [_it("a", qty="4", price="3.50", rate="30.00%")]})}
    [(header, _)] = extract_items_family(row)
    assert classify_reward(header) == "BUNDLE_PRICE" and header["discounted_price"] == 14


@pytest.mark.parametrize(
    "row, expected",
    [
        ({"clubid": "0"}, None),
        ({"clubid": "0 - כלל הלקוחות"}, None),
        ({"clubid": "3 - מועדון"}, "3 - מועדון"),
        ({"clubs": '{"clubid": "0"}'}, None),
        ({"clubs": '{"clubid": "2"}'}, "2"),
        ({"clubid": "0", "additionaliscoupon": "1"}, "קופון"),
        ({"additionalrestrictions": '{"additionaliscoupon": "1"}'}, "קופון"),
    ],
)
def test_access_restriction(row, expected):
    assert access_restriction(row) == expected


def test_blank_cells_repeat_the_row_above_only_when_asked(tmp_path):
    f = tmp_path / "p.csv"
    f.write_text("storeid,price,note\n1,5,a\n,,''\n,,\n", encoding="utf-8")
    [filled] = list(_read_csv_chunks(f, 10, fill_all=True))
    assert [r["price"] for r in filled] == ["5", "5", "5"]
    assert [r["note"] for r in filled] == ["a", "''", "''"]     # an explicit null carries too
    [plain] = list(_read_csv_chunks(f, 10))
    assert [r["price"] for r in plain] == ["5", "", ""]
    assert [r["storeid"] for r in plain] == ["1", "1", "1"]


@pytest.mark.parametrize(
    "limit, min_qty, max_qty, text, units",
    [
        ("2", "2", None, "שמן קנולה 2 ב10 עד 4 יח", "4"),        # redemptions, not units
        ("3", "1", None, "תות שדה מוגבל ל3", "3"),
        ("600", "0.01", None, 'ערמונים 11.90 מוגבל 6 ק"ג', "6"),   # 600 steps of 10 g
        ("3", "0.010", None, "בטטה ב4.9 מוגבל ל3", "3"),          # already in kilos
        ("2", "2", "3", "2ב26 מגבונים מוגבל ל2 מימושים", "4"),     # Victory's maxqty is off
        ("''", "3", "4", "3ב150 מטרנה מוגבל 2 מימושים", "6"),
        ("''", "1", "4.4", 'כרעיים קפוא מוגבל ל4ק"ג', "4.4"),
        ("''", "2", None, "2ב50 אריאל מוגבל ל4 יח", "4"),
        ("''", "2", None, "2ב50 יינות מוגבל 3 מנות", "6"),
        (None, "1", "10", "3.90 פחית", "10"),
        ("0", "3", "1", "קנה 4 קבל כוס", None),                 # less than one deal
        ("1000", "10", None, "עוף בגריל", None),
        ("''", "1", None, "קפה נמס 24.90 מעל 100", None),
    ],
)
def test_purchase_limit(limit, min_qty, max_qty, text, units):
    header = {"min_qty": Decimal(min_qty), "max_qty": max_qty and Decimal(max_qty),
              "description": text}
    got = purchase_limit({"redemptionlimit": limit}, header)
    assert got == (units and Decimal(units))

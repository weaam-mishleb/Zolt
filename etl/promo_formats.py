"""Adapters for the three promotion-file FAMILIES in the price-transparency feed.

The rows are delta-encoded — read them with `_read_csv_chunks(fill_all=True)`,
otherwise a price equal to the previous row's arrives here as blank.

Measured across the 28 promo files in the dataset — the chains do NOT share one
promotion schema (unlike price files, which are near-uniform):

  ITEMS  (17 chains, e.g. bareket, rami_levy, yohananof)
      One row per promotion. Pricing lives on the ROW. Items in
      `promotionitems` = {"item": [{itemcode}, ...]}.

  GROUPS (9 chains, e.g. shufersal, osher_ad, dor_alon)
      One row per promotion, nested TWO levels deep, and — critically —
      pricing lives PER ITEM, not on the row:
        {"group": {"groupid", "minpurchaseamount", "discounttype",
                   "promotionitems": {"promotionitem": [
                       {itemcode, rewardtype, minqty, discountrate,
                        discountedprice, ...}, ...]}}}
      Uses combined `promotionstartdatetime` instead of date+hour columns.

  FLAT   (2 chains, e.g. het_cohen, mahsani_ashuk)
      One row per (promotion, item); `itemcode` is a plain column.

Every adapter returns the SAME shape, so the loader stays format-agnostic:
    (header: dict, items: list[{"itemcode", "is_gift"}])

Adding a 4th family = adding one function here. Nothing else changes.
"""
from __future__ import annotations

import json
import re
from decimal import Decimal

from .normalize import clean_str, to_decimal

# The feed's own null markers. 'NO_BODY' appears throughout the GROUPS family.
_NULLS = {"no_body", "none", "null", ""}


def _val(v):
    """clean_str + the feed's placeholder vocabulary."""
    s = clean_str(v)
    if s is None or s.lower() in _NULLS:
        return None
    return s


def _num(v):
    return to_decimal(_val(v))


# promotions.discount_rate is DECIMAL(6,3): three integer digits, so |value|
# must stay under 1000.
_RATE_LIMIT = 1000


def _fit_rate(rate):
    """Keep a discount rate only if it can actually be one, else None.

    Victory ships 162 headers carrying rates like -94400. Nothing normalizes
    them — the whole-percent rule below only fires on values ABOVE 1, so
    negatives pass through untouched — and MySQL then rejects the INSERT with
    "Out of range value for column 'discount_rate'". One such row used to abort
    that chain's entire promotion load.

    Dropping the value costs nothing: every out-of-range rate in the feed sits
    on a FIXED_PRICE or NTH_FREE promotion, and the engine prices those from
    discounted_price and min_qty. A rate that cannot be a fraction is not
    information, so NULL is the honest thing to store — the same instinct as
    `_clamp` in etl.promotions: never let one malformed field kill a batch.
    """
    if rate is None or abs(rate) >= _RATE_LIMIT:
        return None
    return rate


def _as_list(node, key: str) -> list[dict]:
    """Unwrap {key: X} where X may be a dict (single) or a list (many).

    THE trap in this feed: cardinality changes the JSON *type*. A loader that
    assumes a list silently drops every single-item promotion.
    """
    if isinstance(node, dict):
        node = node.get(key, [])
    if isinstance(node, dict):
        node = [node]
    if not isinstance(node, list):
        return []
    return [n for n in node if isinstance(n, dict)]


def _load_json(raw) -> dict | list | None:
    s = _val(raw)
    if not s:
        return None
    try:
        return json.loads(s)
    except (ValueError, TypeError):
        return None


def _percent(v):
    """A feed percentage as a fraction: '30', '30.00%' and '0.3' are all 0.3."""
    rate = _num((_val(v) or "").rstrip("% "))
    if rate is not None and rate > 1:
        rate = rate / 100
    return _fit_rate(rate)      # applied AFTER, so 3000 → 30 survives


# Marks a coupon in `club_id`, the column the API already treats as "not open to
# everyone". A coupon price must never be quoted as the shelf price.
COUPON_MARK = "קופון"


def access_restriction(row: dict) -> str | None:
    """Who may use this promotion, or None when every shopper may.

    Three places carry it, depending on the supplier: `clubid`, a `clubs` JSON
    node, and a coupon flag that is either a column or nested in
    `additionalrestrictions`.
    """
    club = _val(row.get("clubid"))
    if club is None:
        node = _load_json(row.get("clubs"))
        nodes = _as_list(node, "club") or _as_list(node, "clubs") or _as_list([node], "")
        ids = [c for n in nodes if (c := _val(n.get("clubid"))) and c != "0"]
        club = " | ".join(ids) or None
    if club is not None and club.split(" - ")[0].strip() == "0":
        club = None                             # '0' / '0 - כלל הלקוחות' = everyone

    nested = _load_json(row.get("additionalrestrictions"))
    coupon = _val(row.get("additionaliscoupon")) == "1" or (
        isinstance(nested, dict) and _val(nested.get("additionaliscoupon")) == "1"
    )
    if coupon:
        return f"{COUPON_MARK} | {club}" if club else COUPON_MARK
    return club


# 'מוגבל ל-3', 'מוגבל ל2 מימושים', 'מוגבל 6 ק"ג'. Victory and Mahsanei Hashuk write
# many limits only in the text.
_TEXT_LIMIT = re.compile(
    r"מוגבלת?\s*(?:עד\s*)?ל?\s*-?\s*(\d+(?:\.\d+)?)\s*(?:(מימוש)|(יח|ק[\"'`״]*ג))?"
)
_NO_LIMIT = 10_000       # feeds write 'unlimited' as a huge number


def purchase_limit(row: dict, header: dict):
    """The most units this promotion may price in one basket, or None.

    `redemptionlimit` counts REDEMPTIONS: '2 ב-10, עד 4 יח' ships 2, so four units.
    Where a row also carries `maxqty` (which counts units) the two agree in all
    but a handful of ~940 rows. The exception is Victory, whose maxqty allows
    three units where the text says two redemptions of a pair, so it comes after.

    Weighed goods are sold in steps (0.01 / 0.1 kg) and suppliers disagree:
    'מוגבל 6 ק"ג' is 600 steps in one chain and 'מוגבל 3 ק"ג' a plain 3 in another.
    A total under one kilo gives the second kind away.
    """
    step = header.get("min_qty") or Decimal(1)
    text = _TEXT_LIMIT.search(header.get("description") or "")
    stated = Decimal(text.group(1)) if text else Decimal(0)

    def redemptions(count):
        total = count * step
        return count if step < 1 and total < 1 else total

    explicit = header.get("max_qty")
    count = _num(row.get("redemptionlimit"))
    if count and count > 0:
        limit = redemptions(count)
    elif stated and text.group(2):
        limit = redemptions(stated)
    elif explicit and explicit > 0:
        limit = explicit
    elif stated:
        limit = stated if text.group(3) or step < 1 else redemptions(stated)
    else:
        return None
    # Below one purchase of the deal it is not a limit on the deal at all.
    return limit if step <= limit < _NO_LIMIT else None


def detect_family(fieldnames) -> str:
    """Pick the adapter from the CSV header alone."""
    cols = set(fieldnames or [])
    if "groups" in cols:
        return "groups"
    if "promotionitems" in cols:
        return "items"
    if "itemcode" in cols:
        return "flat"
    return "unknown"


# ── ITEMS family ────────────────────────────────────────────────────────────
def extract_items_family(row: dict) -> list[tuple[dict, list[dict]]]:
    node = _load_json(row.get("promotionitems"))
    if _as_list(node, "promotionitem"):
        # City Market mixes in rows whose pricing sits on each item, like GROUPS,
        # except that the price is per UNIT ('4 ב14' ships 3.50).
        base = _row_header(row)
        return [
            ({**base, **terms, "promo_id_src": f"{base['promo_id_src']}{suffix}"}, items)
            for terms, items, suffix in _split_terms(
                _as_list(node, "promotionitem"), price_is_per_unit=True
            )
            if base["promo_id_src"]
        ]

    items = [
        {"itemcode": _val(i.get("itemcode")), "is_gift": 0}
        for i in _as_list(node, "item")
    ]
    gifts = [
        {"itemcode": _val(i.get("itemcode")), "is_gift": 1}
        for i in _as_list(_load_json(row.get("giftsitems")), "item")
    ]
    header = {**_row_header(row), **_terms(row)}
    if gifts:
        header.update(has_gift=True, reward_kind=None)
    return [(header, [i for i in items + gifts if i["itemcode"]])]


def _row_header(row: dict) -> dict:
    """The fields every family keeps on the row itself."""
    return {
        "promo_id_src": _val(row.get("promotionid")),
        "description": _val(row.get("promotiondescription")),
        "discount_amount": _num(row.get("discountamount")),
        "min_basket_amount": _num(
            _val(row.get("minpurchaseamnt")) or row.get("minpurchaseamount")
        ),
        "discount_type_src": _val(row.get("discounttype")),
        "has_gift": False,
        "club_id": access_restriction(row),
        "_start_date": row.get("promotionstartdate"),
        "_start_hour": row.get("promotionstarthour"),
        "_end_date": row.get("promotionenddate"),
        "_end_hour": row.get("promotionendhour"),
    }


def _terms(node: dict, *, price_is_per_unit: bool = False) -> dict:
    """The pricing rule carried by one item (or one ITEMS row).

    `rewardtype` is only trusted where the price fields alone mislead:
      0     no reward — the item is a CONDITION of another group. Its "price" is
            the shelf price, not an offer.
      2     percent off. `discountedprice` is that item's own result.
      2, 9  with 100% and N >= 2 units: every Nth unit free ('2+1' ships N=3).
      9     with less than 100%: every Nth unit at that discount.
    """
    kind = _val(node.get("rewardtype"))
    price = _num(node.get("discountedprice"))
    rate = _percent(node.get("discountrate"))
    qty = _num(node.get("minqty"))
    units = qty or 1

    reward = None
    if kind == "0":
        reward = "UNKNOWN"
    elif not price and rate == 1 and units >= 2 and kind in ("2", "9"):
        reward = "NTH_FREE"
    elif rate is not None and 0 < rate < 1:
        if kind == "9" and not price and units >= 2:
            reward = "NTH_PCT"
        elif kind == "2":
            reward = "PCT_OFF"
    if reward is None and price and units < 1 and rate is not None and rate < 0:
        # '2 ק"ג ב-50' shipped as 0.1 kg for ₪50: the feed's own rate is negative,
        # i.e. dearer than the shelf. The real quantity is only in the text.
        reward = "UNKNOWN"
    if price_is_per_unit and price is not None and units >= 2:
        price = price * units
    return {
        "reward_kind": reward,
        "discounted_price": price,
        "discount_rate": rate,
        "min_qty": qty,
        "max_qty": _num(node.get("maxqty")),
        "reward_type_src": kind,
    }


def _linked(nodes: list[dict], is_gift: int = 0) -> list[dict]:
    return [{"itemcode": c, "is_gift": is_gift} for n in nodes if (c := _val(n.get("itemcode")))]


# Real bundles do carry a couple of prices inside one group (₪15 / ₪15.60).
MAX_BUNDLE_PRICES = 3


def _split_terms(
    nodes: list[dict], *, price_is_per_unit: bool = False
) -> list[tuple[dict, list[dict], str]]:
    """[(terms, items, id suffix)] — one entry per distinct rule in the group.

    A group is usually uniform ('N for ₪X across this set'), but not always:
    the first item's price used to be applied to all of them, which was wrong for
    half the items in Shufersal's sampled feed. Two shapes cover the exceptions:

      * every item has its own price but all share one percentage — that IS a
        percentage promotion, so it stays a single rule;
      * the prices really differ — each price becomes its own promotion, with a
        suffix derived from the terms so the id is stable between runs.
    """
    parsed = [(_terms(n, price_is_per_unit=price_is_per_unit), n) for n in nodes]
    if not parsed:
        return []
    first = parsed[0][0]
    prices = {t["discounted_price"] for t, _ in parsed}
    qtys = {t["min_qty"] for t, _ in parsed}
    rates = {t["discount_rate"] for t, _ in parsed}
    kinds = {t["reward_kind"] for t, _ in parsed}

    whole = [(first, _linked(nodes), "")]
    shared_rate = len(rates) == 1 and None not in rates
    if (
        first["reward_kind"] is None
        and (first["min_qty"] or 1) >= 2
        and len(prices) > MAX_BUNDLE_PRICES
        and not shared_rate
    ):
        # 'בקניית 2 פריטים 20% הנחה' lists every item's own reduced price. Nobody
        # sells one bundle at dozens of prices, so these are not bundle totals.
        return [({**first, "reward_kind": "UNKNOWN"}, _linked(nodes), "")]
    if len(qtys) == 1 and len(kinds) == 1:
        kind, rate = first["reward_kind"], first["discount_rate"]
        if kind == "UNKNOWN" or (kind is None and len(prices) == 1):
            return whole
        if len(rates) == 1:
            if kind is not None:
                return whole
            if rate is not None and 0 < rate < 1:
                return [({**first, "reward_kind": "PCT_OFF"}, _linked(nodes), "")]

    buckets: dict[tuple, list] = {}
    for t, n in parsed:
        value = f"{t['discount_rate']}r" if t["reward_kind"] else f"{t['discounted_price']}"
        buckets.setdefault((t["reward_kind"], value, t["min_qty"]), []).append((t, n))
    if len(buckets) == 1:
        return whole
    return [
        (members[0][0], _linked([n for _, n in members]), f"~{value}x{qty or 1}")
        for (_, value, qty), members in buckets.items()
    ]


# ── GROUPS family ───────────────────────────────────────────────────────────
def extract_groups_family(row: dict) -> list[tuple[dict, list[dict]]]:
    """One promotion per rule.

    NOTE `isgiftitem` on the row is NOT read. In this family the column holds the
    minimum quantity ('1', '2', '0.0100'), so testing it for '1' labelled every
    plain single-unit price as a 1+1 and hid it.
    """
    base_id = _val(row.get("promotionid"))
    if not base_id:
        return []
    if not _val(row.get("groups")) and _val(row.get("promotionitems")):
        # One file can hold both schemas (Rami Levy, Yohananof): the header has a
        # `groups` column but most rows are ITEMS rows. They used to be dropped.
        return extract_items_family(row)
    groups = []
    for gi, g in enumerate(_as_list(_load_json(row.get("groups")), "group")):
        nodes = _as_list(g.get("promotionitems"), "promotionitem")
        if nodes:
            groups.append((_val(g.get("groupid")) or str(gi + 1), g, nodes))

    row_level = {
        **_row_header(row),
        "discount_amount": None,
        "_start_datetime": row.get("promotionstartdatetime"),
        "_end_datetime": row.get("promotionenddatetime"),
    }

    def build(terms, group, promo_id):
        return {
            **row_level,
            **terms,
            "promo_id_src": promo_id,
            "min_basket_amount": _num(group.get("minpurchaseamount")),
            "discount_type_src": _val(group.get("discounttype")),
        }

    # A condition group ("buy this…") only means something next to its reward.
    conditions = [g for g in groups if all(_val(n.get("rewardtype")) == "0" for n in g[2])]
    rewards = [g for g in groups if g not in conditions]
    if conditions and rewards:
        return _conditional_groups(conditions, rewards, base_id, build)

    out = []
    for gid, group, nodes in groups:
        # A promo id can carry several groups with different terms — the group
        # id must be part of the key or they would overwrite each other.
        promo_id = base_id if len(groups) == 1 else f"{base_id}#{gid}"
        for terms, items, suffix in _split_terms(nodes):
            out.append((build(terms, group, promo_id + suffix), items))
    return out


def _conditional_groups(conditions, rewards, base_id, build):
    """'1+1', 'the second at 50%', 'X for ₪5 over ₪75': condition + reward.

    Read as two independent promotions, neither half is an offer, which is how
    every deal of this shape went missing. Anything that does not match a known
    pattern exactly is kept as UNKNOWN: shown by its description, never priced.
    """
    _, cond, cond_nodes = conditions[0]
    threshold = _num(cond.get("minpurchaseamount"))
    simple = len(conditions) == 1 and len(rewards) == 1

    out = []
    for gid, group, nodes in rewards:
        rid = base_id if len(rewards) == 1 else f"{base_id}#{gid}"

        # A spend threshold: the reward is an ordinary promotion with a minimum.
        if simple and threshold and threshold > 0:
            for terms, items, suffix in _split_terms(nodes):
                header = build(terms, group, rid + suffix)
                header["min_basket_amount"] = threshold
                out.append((header, items))
            continue

        buy = _num(cond_nodes[0].get("minqty")) or 1
        terms = _terms(nodes[0])
        get = terms["min_qty"] or 1
        price, rate = terms["discounted_price"], terms["discount_rate"]
        bought = {_val(n.get("itemcode")) for n in cond_nodes}
        given = {_val(n.get("itemcode")) for n in nodes}
        one_rate = len({_percent(n.get("discountrate")) for n in nodes}) == 1
        whole = buy >= 1 and buy == int(buy) and get == 1

        header = build({**terms, "reward_kind": "UNKNOWN"}, group, rid)
        items = _linked(nodes)
        if simple and whole and one_rate:
            free = not price and rate in (None, 1)
            if free and given <= bought:
                header.update(reward_kind="NTH_FREE", min_qty=buy + 1)
                items = _linked(cond_nodes)
            elif free and not (given & bought):
                header.update(reward_kind="NTH_FREE", min_qty=buy, has_gift=True)
                items = _linked(cond_nodes) + _linked(nodes, is_gift=1)
            elif rate is not None and 0 < rate < 1 and given <= bought:
                header.update(reward_kind="NTH_PCT", min_qty=buy + 1)
                items = _linked(cond_nodes)
        out.append((header, items))
    return out


# ── FLAT family ─────────────────────────────────────────────────────────────
def extract_flat_family(row: dict) -> list[tuple[dict, list[dict]]]:
    code = _val(row.get("itemcode"))
    price, qty = _num(row.get("discountedprice")), _num(row.get("minqty"))
    if price is not None and (qty or 1) >= 2 and _val(row.get("rewardtype")) in ("2", "3", "11"):
        price = price * qty         # Wolt: a per-unit price with a minimum quantity
    header = {
        "promo_id_src": _val(row.get("promotionid")),
        "description": _val(row.get("promotiondescription")),
        "discount_rate": _percent(row.get("discountrate")),
        "discount_amount": _num(row.get("discountamount")),
        "discounted_price": price,
        "min_qty": qty,
        "max_qty": _num(row.get("maxqty")),
        "min_basket_amount": _num(row.get("minpurchaseamnt")),
        "reward_type_src": _val(row.get("rewardtype")),
        "discount_type_src": _val(row.get("discounttype")),
        "has_gift": _val(row.get("isgiftitem")) == "1",
        "club_id": access_restriction(row),
        "_start_date": row.get("promotionstartdate"),
        "_start_hour": row.get("promotionstarthour"),
        "_end_date": row.get("promotionenddate"),
        "_end_hour": row.get("promotionendhour"),
    }
    items = [{"itemcode": code, "is_gift": 1 if header["has_gift"] else 0}] if code else []
    return [(header, items)]


EXTRACTORS = {
    "items": extract_items_family,
    "groups": extract_groups_family,
    "flat": extract_flat_family,
}


def classify_reward(header: dict) -> str:
    """Map a normalized header onto a reward_kind the rule engine understands.

    Driven by WHICH FIELDS ARE POPULATED rather than the `rewardtype` code:
    the codes differ between chains, the data shape is self-describing.
    `reward_type_src` is persisted so a correction never needs a re-ingest.
    """
    if header.get("reward_kind"):           # the adapter already knows
        return header["reward_kind"]
    price = header.get("discounted_price")
    rate = header.get("discount_rate")
    min_qty = header.get("min_qty") or 1
    basket_min = header.get("min_basket_amount")

    if header.get("has_gift"):
        return "NTH_FREE"
    if price is not None and price > 0:
        return "BUNDLE_PRICE" if min_qty >= 2 else "FIXED_PRICE"
    # A literal 100% GROUPS row is usually the free component of a coupon,
    # employee benefit or multi-group meal deal. We cannot apply it until the
    # feed's cross-group prerequisites are modeled, so preserve the raw fields
    # but classify the rule as UNKNOWN rather than inventing a free basket.
    if rate is not None and 0 < rate < 1:
        return "PCT_OFF"
    if basket_min is not None and basket_min > 0:
        return "AMOUNT_OFF"
    return "UNKNOWN"

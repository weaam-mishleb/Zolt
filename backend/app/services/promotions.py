"""Bridge between the database and the pure promotion rule engine.

Everything DB-shaped lives here; `promo_engine` stays pure. This module:
  1. resolves the basket's products to canonical ids (product_map),
  2. loads the promotions active at the candidate branches right now,
  3. hands both to the engine, per branch,
  4. re-ranks the branches by their POST-promotion price.

Step 4 is the point of the whole feature: the cheapest branch before discounts
is frequently not the cheapest after them.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta
from decimal import Decimal

from sqlalchemy import bindparam, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from .cache import TTLCache
from .promo_engine import (
    _MIN_BUNDLE_UNIT_RATIO,
    _MIN_SINGLE_UNIT_RATIO,
    BasketLine,
    Promotion,
    per_unit_price,
    price_basket,
)

log = logging.getLogger("zolt.promotions")

_SELECT_CANONICAL = text(
    "SELECT m.product_id, m.canonical_id FROM product_map m WHERE m.product_id IN :pids"
).bindparams(bindparam("pids", expanding=True))

_canonical_cache = TTLCache(maxsize=4_000, ttl=3_600)      # changes with the nightly load

# (query, branches, canonical id) → promotion rows. The rows are kept, never the
# answer: whether an offer is running is decided on every request (`_running`),
# so one that starts or ends meanwhile does so on time.
_ROWS_TTL_S = 600
_rows_cache = TTLCache(maxsize=6_000, ttl=_ROWS_TTL_S)


def clear_caches() -> None:
    _canonical_cache.clear()
    _rows_cache.clear()


# The largest bundle a real shop runs. Legitimate multi-buys are 2, 3, 4, 6, 12 —
# a case of 24 is already unusual — so 50 is generous and still rejects the
# garbage by three orders of magnitude.
MAX_PLAUSIBLE_MIN_QTY = 50

_SELECT_ACTIVE = text(
    """
    SELECT p.id, p.store_id, p.reward_kind, p.min_qty, p.max_qty,
           p.discounted_price, p.discount_rate, p.discount_amount,
           p.min_basket_amount, p.allow_stacking, p.description,
           p.starts_at, p.ends_at, pi.canonical_id, pi.is_gift
    FROM promotions p
    JOIN promotion_items pi ON pi.promotion_id = p.id
    WHERE p.store_id IN :stores
      AND pi.canonical_id IN :canon
      AND (p.starts_at IS NULL OR p.starts_at <= :until)
      AND (p.ends_at   IS NULL OR p.ends_at   >= :now)
      -- The comparison has no club/coupon identity. Applying a restricted
      -- price as though every shopper receives it is worse than omitting it.
      AND (p.club_id IS NULL
           OR TRIM(p.club_id) IN ('', '0', '0 - כלל הלקוחות'))
      -- A literal free line in the GROUPS feed is commonly one component of a
      -- coupon/employee/meal entitlement. Until we model its other required
      -- groups, it must not enter either basket pricing or the upsell badge.
      AND (p.reward_kind <> 'PCT_OFF'
           OR p.discount_rate IS NULL OR p.discount_rate < 1)
      AND (p.reward_kind NOT IN ('FIXED_PRICE', 'BUNDLE_PRICE')
           OR p.discounted_price IS NULL OR p.discounted_price > 0)
      -- Retailers put weights, barcodes and basket thresholds in min_qty. One
      -- live example: '5בום חודש יולי 100- שח פריטי אוסם' arrives as
      -- BUNDLE_PRICE with min_qty=10000 and discounted_price=100 — a
      -- spend-₪100-on-Osem offer wearing a bundle's clothes. The UI rendered it
      -- as "10000 ב-₪100 · עוד 9999", which is not a discount anyone can reach.
      -- Filtered rather than capped: capping 10000 to 50 would invent an offer
      -- the shop never made, and we have no idea what the real threshold is.
      AND p.min_qty <= :max_min_qty
    """
).bindparams(bindparam("stores", expanding=True), bindparam("canon", expanding=True))


# Everything running on these products at these branches, INCLUDING offers the
# engine must not price. Only ever shown to the shopper with its condition named
# (see `_attach_all`); pricing keeps reading the strict query above.
_SELECT_LISTED = text(
    """
    SELECT p.id, p.store_id, p.reward_kind, p.min_qty, p.max_qty,
           p.discounted_price, p.discount_rate, p.discount_amount,
           p.min_basket_amount, p.allow_stacking, p.description, p.club_id,
           p.starts_at, p.ends_at, pi.canonical_id, pi.is_gift
    FROM promotions p
    JOIN promotion_items pi ON pi.promotion_id = p.id
    WHERE p.store_id IN :stores
      AND pi.canonical_id IN :canon
      AND (p.starts_at IS NULL OR p.starts_at <= :until)
      AND (p.ends_at   IS NULL OR p.ends_at   >= :now)
    """
).bindparams(bindparam("stores", expanding=True), bindparam("canon", expanding=True))

_OPEN_TO_ALL = {"", "0", "0 - כלל הלקוחות"}      # same values as _SELECT_ACTIVE

# Rows that are not offers to a shopper: staff benefits, compensation vouchers,
# delivery fees, donations, deposits.
_NOT_AN_OFFER = ("עובד", "פיצוי", "משלוח", "תרומה", "פיקדון", "הצטרפות")


# ── conditional promotions ──────────────────────────────────────────────────
#
# The feed has no flag for "this offer has a condition", so a cross-sale arrives
# indistinguishable from an unconditional price cut. Production example:
#
#     'קרוסייל תכנית אוגוסט- אקסל ב5'   FIXED_PRICE, min_qty=1, ₪5.00
#
# Yellow never sells one XL for ₪5 — it is ₪5 *when you buy a sandwich*. Taken at
# face value the engine quotes ₪5 for a single can that the register rings up at
# ₪9.90, and it does it while claiming to have found the best price. A promotion
# we cannot honour is worse than no promotion: the whole product is a promise
# about what the shopper will pay.
#
# The description text is the only signal that exists, so it is what we filter on.
# Rejected BEFORE the engine sees them rather than only in `_worth_advertising`,
# because that function gates the upsell badge — it never touched the price.
#
# Both spellings of בקניה / בקנייה are listed deliberately. This codebase has
# already lost a fix to a single missing yod (the דלית / דליית alias that never
# fired), and a filter that silently stops matching is the failure mode that costs
# the most to find.
_CONDITIONAL_MARKERS = (
    "קרוסייל",      # cross-sale — conditional on buying something else
    "קרוס סייל",
    "מותנה",        # explicitly "conditional"
    "בקניה",        # "upon buying …"
    "בקנייה",
    "קופון",        # coupon — needs a code we cannot verify
)


# Paz-Yellow's internal marker for an ארוחה (meal deal), which arrives glued to
# the price: '/ במבה 80ג ב3AR'. A plain substring test is unusable — "AR" sits
# inside CARLSBERG, ARTIK, MARS — so it must be Latin-letter-bounded. Note \bAR\b
# does NOT work: in 'ב3AR' the character before A is a digit, which is a word
# character, so there is no word boundary there at all.
_AR_MARKER = re.compile(r"(?<![A-Za-z])AR(?![A-Za-z])")


# Chains the single-unit discount floor governs — forecourt/convenience only.
#
# Keyed on chain_id, which is an assigned barcode prefix and does not drift; the
# chain NAME is free text a supplier types. Same reasoning as the display-name
# overrides in etl/config.py.
#
# Supermarkets are deliberately EXEMPT. They run genuine loss leaders deeper than
# 60% — 'קטיף 3.90 ברוקולי ארוז במגשית' is ₪3.90 against a ₪11.90 shelf price on
# 158 branches — and enforcing the floor on them refused ~10,354 real promotions,
# 5,645 of those Shufersal alone. A forecourt shop discounting one snack by 70%
# is nearly always describing a meal deal it never encoded; a supermarket doing it
# is running a loss leader to get you through the door. Same arithmetic, opposite
# meaning, so the rule follows the retail format rather than the number.
#
# Adding a chain is one line. Wolt Market and City Market were considered and left
# out: they are delivery and urban grocery, and neither shows the meal-deal pattern
# that motivated this.
_CONVENIENCE_CHAIN_IDS = frozenset({
    "7290644700005",   # פז-yellow
    "7290492000005",   # דור אלון
})


def enforces_single_unit_floor(chain_id) -> bool:
    """True where a >60% single-unit cut should be read as an unencoded condition."""
    return str(chain_id or "") in _CONVENIENCE_CHAIN_IDS


def is_conditional(description) -> bool:
    """True when the description says the offer depends on something we cannot see.

    Deliberately a substring test on free text. It over-rejects — a legitimate
    offer whose blurb happens to mention a coupon is dropped too — and that is the
    right direction to err: a missed discount disappoints, an invented one is a
    price we quoted and cannot honour.
    """
    text_ = description or ""
    if any(marker in text_ for marker in _CONDITIONAL_MARKERS):
        return True
    return bool(_AR_MARKER.search(text_))


def canonical_ids_for(db: Session, product_ids: list[int]) -> dict[int, int]:
    """{product_id: canonical_id} for the basket's representative products."""
    found = {pid: hit for pid in product_ids if (hit := _canonical_cache.get(pid)) is not None}
    missing = [pid for pid in product_ids if pid not in found]
    if missing:
        for pid, cid in db.execute(_SELECT_CANONICAL, {"pids": missing}).all():
            found[pid] = cid
            _canonical_cache.set(pid, cid)
    return found


def _rows(
    db: Session, kind: str, branch_ids: tuple[int, ...], canonical_ids: list[int], now: datetime
) -> list[dict]:
    """Rows of the `kind` query that are running now, oldest promotion first."""
    found = {cid: _rows_cache.get((kind, branch_ids, cid)) for cid in canonical_ids}
    missing = [cid for cid, rows in found.items() if rows is None]
    if missing:
        params = {
            "stores": branch_ids,
            "canon": missing,
            "now": now,
            # Offers that start while the rows are still kept are read too.
            "until": now + timedelta(seconds=_ROWS_TTL_S),
        }
        if kind == "active":
            params["max_min_qty"] = MAX_PLAUSIBLE_MIN_QTY
        statement = _SELECT_ACTIVE if kind == "active" else _SELECT_LISTED
        fetched: dict[int, list[dict]] = {cid: [] for cid in missing}
        for r in db.execute(statement, params).mappings().all():
            fetched[r["canonical_id"]].append(dict(r))
        for cid, rows in fetched.items():
            _rows_cache.set((kind, branch_ids, cid), rows)
        found.update(fetched)
    return sorted(
        (r for rows in found.values() for r in rows if _running(r, now)),
        key=lambda r: r["id"],
    )


def _running(row: dict, now: datetime) -> bool:
    starts, ends = row["starts_at"], row["ends_at"]
    return (starts is None or starts <= now) and (ends is None or ends >= now)


def load_active_promotions(
    db: Session, store_ids: list[int], canonical_ids: list[int], now: datetime
) -> dict[int, list[Promotion]]:
    """{store_id: [Promotion]} — only promotions valid *now* that touch the basket."""
    if not store_ids or not canonical_ids:
        return {}

    rows = _rows(db, "active", tuple(store_ids), canonical_ids, now)

    # Dropped here — the single point where promotions enter the pricing path —
    # so no downstream caller can reintroduce one by accident.
    return _fold([r for r in rows if not is_conditional(r["description"])])


def _fold(rows) -> dict[int, list[Promotion]]:
    """Rows are (promotion × item); fold them back into {store_id: [Promotion]}."""
    acc: dict[tuple[int, int], dict] = {}
    for r in rows:
        key = (r["store_id"], r["id"])
        entry = acc.get(key)
        if entry is None:
            entry = acc[key] = {
                "id": r["id"],
                "store_id": r["store_id"],
                "reward_kind": r["reward_kind"],
                "min_qty": r["min_qty"] or Decimal("1"),
                "max_qty": r["max_qty"],
                "discounted_price": r["discounted_price"],
                "discount_rate": r["discount_rate"],
                "discount_amount": r["discount_amount"],
                "min_basket_amount": r["min_basket_amount"],
                "allow_stacking": bool(r["allow_stacking"]),
                "description": r["description"],
                "starts_at": r["starts_at"],
                "ends_at": r["ends_at"],
                "items": set(),
                "gifts": set(),
            }
        (entry["gifts"] if r["is_gift"] else entry["items"]).add(r["canonical_id"])

    out: dict[int, list[Promotion]] = {}
    for entry in acc.values():
        promo = Promotion(
            id=entry["id"],
            reward_kind=entry["reward_kind"],
            canonical_ids=frozenset(entry["items"]),
            gift_canonical_ids=frozenset(entry["gifts"]),
            min_qty=entry["min_qty"],
            max_qty=entry["max_qty"],
            discounted_price=entry["discounted_price"],
            discount_rate=entry["discount_rate"],
            discount_amount=entry["discount_amount"],
            min_basket_amount=entry["min_basket_amount"],
            allow_stacking=entry["allow_stacking"],
            description=entry["description"],
            starts_at=entry["starts_at"],
            ends_at=entry["ends_at"],
        )
        out.setdefault(entry["store_id"], []).append(promo)
    return out


def _restate_weighed(store: dict, promos: list[Promotion], canon_of: dict[int, int]):
    """Every promotion with weighed-goods prices restated per kilo at THIS branch."""
    shelf: dict[int, Decimal] = {}
    for it in store["items"]:
        cid = canon_of.get(it["product_id"])
        if it.get("found") and cid is not None and it.get("unit_price") is not None:
            shelf[cid] = max(shelf.get(cid, Decimal(0)), Decimal(str(it["unit_price"])))
    return [
        per_unit_price(p, max(prices))
        if (prices := [shelf[c] for c in p.canonical_ids if c in shelf])
        else p
        for p in promos
    ]


def _reprice_store(store: dict, promos: list[Promotion], canon_of: dict[int, int],
                   now: datetime) -> None:
    """Apply promotions to one branch, in place."""
    lines = [
        BasketLine(
            canonical_id=canon_of[it["product_id"]],
            quantity=Decimal(str(it["quantity"])),
            unit_price=Decimal(str(it["unit_price"])),
            product_id=it["product_id"],
        )
        for it in store["items"]
        if it["found"] and it["product_id"] in canon_of
    ]
    if not lines:
        return

    priced = price_basket(
        lines, promos, now,
        single_unit_floor=enforces_single_unit_floor(store.get("chain_id")),
    )
    if priced["total_savings"] <= 0:
        return

    by_canonical = {ln["canonical_id"]: ln for ln in priced["lines"]}
    for it in store["items"]:
        cid = canon_of.get(it["product_id"])
        priced_line = by_canonical.get(cid) if cid is not None else None
        if not it["found"] or priced_line is None:
            it["original_line_total"] = it["line_total"]
            it["applied_promotion"] = None
            continue
        it["original_line_total"] = priced_line["original_line_total"]
        it["line_total"] = priced_line["line_total"]
        it["applied_promotion"] = priced_line["applied_promotion"]

    # `total` stays the number the branch is ranked and displayed by.
    store["base_total"] = priced["base_total"]
    store["total"] = priced["final_total"]
    store["total_savings"] = priced["total_savings"]
    store["applied_promotions"] = priced["applied_promotions"]


def _ensure_promo_fields(stores: list[dict]) -> None:
    """Give every branch the promotion fields, discounted or not.

    The response shape must not depend on whether promotions happened to apply —
    a client should never have to handle 'this key exists sometimes'.
    """
    for store in stores:
        store.setdefault("base_total", store["total"])
        store.setdefault("total_savings", 0.0)
        store.setdefault("applied_promotions", [])
        for item in store.get("items", []):
            item.setdefault("original_line_total", item.get("line_total"))
            item.setdefault("applied_promotion", None)
            item.setdefault("available_promotion", None)
            item.setdefault("alternative_promotion", None)
            item.setdefault("promotions", [])


def _worth_advertising(
    promo: Promotion, unit_price: Decimal, *, single_unit_floor: bool = True
) -> bool:
    """Would this promotion actually make the line CHEAPER?

    The guard is the whole reason this is not a one-liner. A FIXED_PRICE or
    BUNDLE_PRICE promotion can sit above the shelf price — production has a
    'גריל עוף' promo at ₪40.90 on a line priced ₪6.90, and the engine correctly
    declines to apply it. Advertising it as a deal would be worse than showing
    nothing: it invents a saving that does not exist and asks the shopper to buy
    more to get it.
    """
    # Belt and braces: `load_active_promotions` already drops these before the
    # engine or the badge can see them. This fires only if a future caller
    # assembles promotions some other way, and it calls the same helper so the two
    # can never disagree about what "conditional" means.
    if is_conditional(promo.description):
        return False
    kind = promo.reward_kind
    if kind == "FIXED_PRICE":
        # Same floor the engine prices by, so the badge can never advertise an
        # offer the engine would refuse to charge.
        return (
            promo.discounted_price is not None
            and 0 < promo.discounted_price < unit_price
            and not (single_unit_floor
                     and promo.min_qty <= 1
                     and promo.discounted_price < unit_price * _MIN_SINGLE_UNIT_RATIO)
        )
    if kind == "BUNDLE_PRICE":
        return (
            promo.discounted_price is not None
            and promo.discounted_price > 0
            and promo.min_qty >= 1
            and _cheaper_than_shelf(promo, unit_price)
        )
    if kind == "PCT_OFF":
        return bool(promo.discount_rate and 0 < promo.discount_rate < 1)
    if kind == "NTH_PCT":
        return bool(promo.discount_rate and 0 < promo.discount_rate < 1 and promo.min_qty >= 2)
    if kind == "NTH_FREE":
        # Buy-one-X-get-Y may legitimately have min_qty=1. A same-item
        # NTH_FREE with min_qty=1 means every unit is free and is another feed
        # encoding of an unmodelled entitlement.
        has_separate_gift = bool(promo.gift_canonical_ids - promo.canonical_ids)
        return promo.min_qty >= (1 if has_separate_gift else 2)
    # AMOUNT_OFF is basket-level — it is not about this product, so a badge on
    # this line would be misleading. UNKNOWN has no numbers to reason about.
    return False


def _promo_payload(promo: Promotion, units_needed: float | None = None) -> dict:
    """The wire shape for a promotion that was NOT applied (available or runner-up)."""
    dec = lambda v: float(v) if v is not None else None   # noqa: E731
    return {
        "id": promo.id,
        "reward_kind": promo.reward_kind,
        "description": promo.description,
        "min_qty": float(promo.min_qty),
        "discounted_price": dec(promo.discounted_price),
        "discount_rate": dec(promo.discount_rate),
        "discount_amount": dec(promo.discount_amount),
        "min_basket_amount": dec(promo.min_basket_amount),
        "units_needed": units_needed,
    }


def _unit_cost(promo: Promotion) -> Decimal | None:
    """What one unit costs under this offer, or None when that is not a number.

    Only FIXED_PRICE and BUNDLE_PRICE state a price outright. PCT_OFF, NTH_FREE
    and AMOUNT_OFF depend on the shelf price or the whole basket, so quoting them
    as "₪X a unit" beside a rival offer would be a comparison we cannot stand
    behind.
    """
    if promo.discounted_price is None:
        return None
    if promo.reward_kind == "FIXED_PRICE":
        return promo.discounted_price
    if promo.reward_kind == "BUNDLE_PRICE" and promo.min_qty >= 1:
        return promo.discounted_price / promo.min_qty
    return None


def _attach_alternative(store: dict, promos: list[Promotion], canon_of: dict[int, int]) -> None:
    """Record the best offer the engine turned DOWN, per discounted line.

    Transparency, not an upsell: the shopper sees which rival offer existed and
    that it was the dearer one. Guarded so it can only ever show something that is
    genuinely no cheaper than what we charged — if a cheaper offer showed up here
    the engine would have taken it, so that combination means something is wrong
    and staying silent beats publishing a contradiction.
    """
    # The badge must never advertise what the engine would refuse to charge at
    # THIS store, so it reads the same per-chain setting the repricing used.
    floor = enforces_single_unit_floor(store.get("chain_id"))
    by_canonical: dict[int, list[Promotion]] = {}
    for promo in promos:
        for cid in promo.canonical_ids:
            by_canonical.setdefault(cid, []).append(promo)

    for item in store["items"]:
        applied = item.get("applied_promotion")
        if not applied or not item.get("found") or not item.get("quantity"):
            continue
        charged = Decimal(str(item["line_total"])) / Decimal(str(item["quantity"]))
        applied_min_qty = applied.get("min_qty")
        rivals = [
            (cost, p)
            for p in by_canonical.get(canon_of.get(item["product_id"]), [])
            if p.id != applied.get("id")
            # Same quantity tier ⇒ no information. Chains leave a stale promotion
            # active beside its replacement ("2 ב-25" beside "2 ב-22"), and telling
            # the shopper the same two units could have cost more reads as a bug,
            # not transparency. The runner-up earns its place only when the TIERS
            # differ — "₪5 ליחידה" against "3 ב-17" is a real choice. Matched on
            # min_qty alone, not (min_qty, kind): a same-tier rival of a different
            # kind is exactly as informationless, so a kind check would only let
            # graveyard entries back in.
            and not (applied_min_qty is not None and float(p.min_qty) == float(applied_min_qty))
            and (cost := _unit_cost(p)) is not None
            and cost >= charged                       # never advertise a better deal
            and _worth_advertising(p, Decimal(str(item["unit_price"])), single_unit_floor=floor)
        ]
        if not rivals:
            continue
        item["alternative_promotion"] = _promo_payload(min(rivals, key=lambda r: r[0])[1])


def _attach_available(store: dict, promos: list[Promotion], canon_of: dict[int, int]) -> None:
    """Surface a promotion the shopper has not unlocked yet, per line.

    Only ever set where `applied_promotion` is None, so the two cannot both be
    populated and the UI never has to choose between them.
    """
    # The badge must never advertise what the engine would refuse to charge at
    # THIS store, so it reads the same per-chain setting the repricing used.
    floor = enforces_single_unit_floor(store.get("chain_id"))
    by_canonical: dict[int, list[Promotion]] = {}
    for promo in promos:
        for cid in promo.canonical_ids:
            by_canonical.setdefault(cid, []).append(promo)

    for item in store["items"]:
        if not item.get("found") or item.get("applied_promotion") or item.get("unit_price") is None:
            continue
        unit_price = Decimal(str(item["unit_price"]))
        candidates = by_canonical.get(canon_of.get(item["product_id"]), ())
        # Reject fake/expensive deals before ranking reachability. Otherwise a
        # qty=1 meal deal above shelf price shadows a real qty=3 bundle merely
        # because its threshold sorts first.
        promo = min(
            (
                candidate
                for candidate in candidates
                if _worth_advertising(candidate, unit_price, single_unit_floor=floor)
            ),
            key=lambda candidate: (candidate.min_qty, candidate.id),
            default=None,
        )
        if promo is None:
            continue
        short = float(promo.min_qty) - float(item["quantity"])
        item["available_promotion"] = _promo_payload(promo, short if short > 0 else None)


def _restriction(club_id, description) -> str | None:
    """'coupon' | 'club' | 'conditional' — or None when every shopper gets it."""
    club = (club_id or "").strip()
    if "קופון" in club or "קופון" in (description or "") or "שובר" in (description or ""):
        return "coupon"
    if club not in _OPEN_TO_ALL:
        return "club"
    return "conditional" if is_conditional(description) else None


def _attach_all(
    store: dict, listed: list[tuple[Promotion, str | None]], canon_of: dict[int, int]
) -> None:
    """`promotions` on every line: all that is running on that product here.

    The single-promotion fields answer "what did I pay and why"; this answers
    "what offers exist". So it includes what the engine will not price — club,
    coupon and conditional offers — each labelled with its restriction. Offers
    whose terms we could not model are listed by the shop's own wording.

    A priced offer that is not below the shelf price is still left out: calling
    it a deal would be false.
    """
    floor = enforces_single_unit_floor(store.get("chain_id"))
    by_canonical: dict[int, list[tuple[Promotion, str | None]]] = {}
    for entry in listed:
        for cid in entry[0].canonical_ids | entry[0].gift_canonical_ids:
            by_canonical.setdefault(cid, []).append(entry)

    for item in store["items"]:
        if not item.get("found") or item.get("unit_price") is None:
            continue
        cid = canon_of.get(item["product_id"])
        shelf = Decimal(str(item["unit_price"]))
        applied_id = (item.get("applied_promotion") or {}).get("id")
        rows, seen = [], set()
        for promo, restriction in by_canonical.get(cid, ()):
            description = (promo.description or "").strip()
            if any(word in description for word in _NOT_AN_OFFER):
                continue
            gift = bool(promo.gift_canonical_ids - promo.canonical_ids)
            known = (
                promo.reward_kind not in ("UNKNOWN", "AMOUNT_OFF")
                and promo.min_qty <= MAX_PLAUSIBLE_MIN_QTY
                and not gift
                and not (promo.reward_kind == "PCT_OFF" and (promo.discount_rate or 0) >= 1)
                and not (promo.reward_kind == "NTH_FREE" and promo.min_qty < 2)
                and not (promo.reward_kind in ("FIXED_PRICE", "BUNDLE_PRICE")
                         and not promo.discounted_price)
            )
            if known and not _cheaper_than_shelf(promo, shelf):
                continue
            if known and restriction is None and not _worth_advertising(
                promo, shelf, single_unit_floor=floor
            ):
                restriction = "conditional"      # below the convenience-store floor
            if not known and not description:
                continue
            if not known and restriction is None:
                restriction = "conditional"      # terms we could not model
            payload = _promo_payload(promo)
            if not known:
                payload["reward_kind"] = "UNKNOWN"
            payload["restriction"] = restriction
            payload["applied"] = promo.id == applied_id
            key = (
                (promo.reward_kind, promo.min_qty, promo.discounted_price
                 if promo.reward_kind in ("FIXED_PRICE", "BUNDLE_PRICE") else promo.discount_rate,
                 promo.min_basket_amount or 0, restriction)
                if known else (description, restriction)
            )
            rows.append((not payload["applied"], restriction is not None, not known,
                         promo.min_qty, promo.id, key, payload))
        item["promotions"] = [
            r[-1] for r in sorted(rows, key=lambda r: r[:5])
            if not (r[5] in seen or seen.add(r[5]))
        ]


def _cheaper_than_shelf(promo: Promotion, shelf: Decimal) -> bool:
    if promo.reward_kind == "FIXED_PRICE":
        return promo.discounted_price < shelf
    if promo.reward_kind == "BUNDLE_PRICE":
        total = shelf * promo.min_qty
        return total * _MIN_BUNDLE_UNIT_RATIO <= promo.discounted_price < total
    return True


def _list_promotions(
    db: Session, stores: list[dict], branch_ids: list[int], canon_of: dict[int, int], now
) -> None:
    """Fill `promotions` for the branches on screen. Its own query and its own
    failure: losing the list must not lose the prices."""
    try:
        rows = _rows(db, "listed", tuple(branch_ids), sorted(set(canon_of.values())), now)
    except SQLAlchemyError:
        log.warning("promotion list unavailable", exc_info=True)
        db.rollback()
        return
    shown = {s["store_id"] for s in stores}
    rows = [r for r in rows if r["store_id"] in shown]
    restriction_of = {r["id"]: _restriction(r["club_id"], r["description"]) for r in rows}
    folded = _fold(rows)
    for store in stores:
        promos = _restate_weighed(store, folded.get(store["store_id"], []), canon_of)
        _attach_all(store, [(p, restriction_of[p.id]) for p in promos], canon_of)


def _rerank(result: dict, limit: int | None) -> None:
    """Re-apply the ranking rules against post-promotion totals."""
    from .comparison import _select_branches   # local import avoids a cycle

    stores = result["stores"]
    complete = [s for s in stores if s["is_complete"]]
    incomplete = [s for s in stores if not s["is_complete"]]
    complete.sort(key=lambda s: s["total"])
    for i, s in enumerate(complete, start=1):
        s["rank"] = i
    incomplete.sort(key=lambda s: (s["missing_count"], s["total"]))
    for s in incomplete:
        s["rank"] = None

    if complete and complete[0]["total"]:
        cheapest = complete[0]["total"]
        for s in complete:
            s["pct_above_cheapest"] = round((s["total"] - cheapest) / cheapest * 100, 1)
    for s in incomplete:
        s["pct_above_cheapest"] = None

    ordered = complete + incomplete
    shown = _select_branches(ordered, limit) if limit else ordered
    result["winner_store_id"] = complete[0]["store_id"] if complete else None
    result["complete_store_count"] = len(complete)
    result["store_count"] = len(ordered)
    result["shown_store_count"] = len(shown)
    result["stores"] = shown


def apply_promotions(
    db: Session,
    result: dict,
    *,
    now: datetime | None = None,
    limit: int | None = 10,
    branch_ids: list[int] | None = None,
) -> dict:
    """Layer promotions onto a comparison result and re-rank by final price.

    Best-effort by design: if entity resolution has not run, or no promotion is
    active, the comparison is returned exactly as it came in. A missing
    promotion must degrade to the old (correct) base-price behaviour rather
    than fail the request.

    `branch_ids` is every branch in the area. Which of them sell something from
    the basket differs per basket, so asking for all of them is what lets the
    next basket in the same city reuse the promotions read for this one.
    """
    now = now or datetime.now()
    stores = result.get("stores") or []
    branch_ids = branch_ids or [s["store_id"] for s in stores]
    product_ids = result.get("requested_product_ids") or []
    result.setdefault("promotions_applied", False)
    _ensure_promo_fields(stores)           # uniform shape on every code path

    if not stores or not product_ids:
        _rerank(result, limit)
        return result

    # Comparing prices is the product; promotions are an enhancement on top.
    # If the promotion tables are missing (schema not migrated yet) or the
    # queries fail for any reason, fall back to base-price comparison rather
    # than failing the request — the user still gets a correct, useful answer.
    try:
        canon_of = canonical_ids_for(db, product_ids)
        if not canon_of:                   # entity resolution has not run yet
            _rerank(result, limit)
            return result

        promos_by_store = load_active_promotions(
            db,
            branch_ids,
            sorted(set(canon_of.values())),
            now,
        )
    except SQLAlchemyError:
        log.warning("promotions unavailable — serving base prices", exc_info=True)
        db.rollback()                      # the session may be poisoned; keep it usable
        _rerank(result, limit)
        return result

    for store in stores:
        promos = promos_by_store.get(store["store_id"])
        if promos:
            promos = _restate_weighed(store, promos, canon_of)
            _reprice_store(store, promos, canon_of, now)
            # Both run after repricing, so they can see which lines actually got a
            # discount. They are complements: `available` speaks to lines with no
            # discount, `alternative` to lines that got one.
            _attach_available(store, promos, canon_of)
            _attach_alternative(store, promos, canon_of)

    _rerank(result, limit)
    result["promotions_applied"] = any(s.get("total_savings", 0) > 0 for s in stores)
    _list_promotions(db, result["stores"], branch_ids, canon_of, now)
    return result

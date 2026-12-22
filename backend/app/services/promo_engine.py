"""Promotion rule engine — pure, DB-free, unit-testable.

    price_basket(lines, promotions, now) -> priced basket

WHY PURE
--------
`build_comparison` is testable without a database because it takes rows and
returns rows. This engine follows the same contract deliberately: it never
touches the DB, never reads the clock (`now` is injected), and never parses a
Hebrew description. Given the same inputs it returns the same output — which is
the only way promotion maths can be trusted with someone's grocery bill.

WHAT IT MODELS
--------------
    FIXED_PRICE   'ב-9.90'        each unit costs `discounted_price`
    BUNDLE_PRICE  '2 ב-40'        every `min_qty` units cost `discounted_price`
    PCT_OFF       '30% הנחה'      `discount_rate` off each unit
    AMOUNT_OFF    '₪20 מעל ₪100'  flat `discount_amount` once, basket-level
    NTH_FREE      '1+1'           1 free unit per `min_qty` bought
    NTH_PCT       'השני ב-50%'    `discount_rate` off one unit per `min_qty`

A promotion may span SEVERAL basket lines: 'מאגדת שלגוני 2 ב-40' is valid across
flavours, so eligible units are pooled across every line the promo covers.

CONFLICTS
---------
`allow_stacking` (feed field `allowmultiplediscounts`) decides whether a promo
may combine with another on the same units. Non-stacking promos compete, and
are resolved greedily by value — see `_resolve_conflicts` for the honest
limitation.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal

_ZERO = Decimal("0")

# Floor for a SINGLE-UNIT FIXED_PRICE offer, as a fraction of the shelf price.
# 0.40 => anything more than 60% off one unit is treated as an unencoded
# condition rather than a price cut. Bundles (min_qty >= 2) are exempt: they state
# their own condition, so a steep per-unit drop there is legitimate.
#
# Applied only where the CALLER asks for it. Supermarkets run genuine loss leaders
# this deep — 'קטיף 3.90 ברוקולי ארוז במגשית' is ₪3.90 against a ₪11.90 shelf price
# across 158 branches — so enforcing it everywhere refused ~10,354 real promotions,
# 5,645 of them Shufersal. Which chains it governs is a retail judgement, not
# arithmetic, so it lives with the DB bridge (see _CONVENIENCE_CHAIN_IDS).
_MIN_SINGLE_UNIT_RATIO = Decimal("0.40")

# The same idea for bundles, far lower because '5 ב-10' genuinely halves a price.
# Below this the "bundle" is a tie-in reward ('ציפר 10 שח' ships as 10 units for
# ₪10.01 on a ₪39 item), not a price for buying N of the item.
_MIN_BUNDLE_UNIT_RATIO = Decimal("0.15")
_CENT = Decimal("0.01")


def _money(value: Decimal) -> Decimal:
    return value.quantize(_CENT, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class BasketLine:
    """One basket row, already resolved to a canonical product and a price."""

    canonical_id: int
    quantity: Decimal
    unit_price: Decimal
    product_id: int | None = None
    name: str | None = None

    @property
    def line_total(self) -> Decimal:
        return self.unit_price * self.quantity


@dataclass(frozen=True)
class Promotion:
    """A promotion as the engine sees it — rules and numbers only, no text."""

    id: int
    reward_kind: str
    canonical_ids: frozenset[int]
    min_qty: Decimal = Decimal("1")
    max_qty: Decimal | None = None
    discounted_price: Decimal | None = None
    discount_rate: Decimal | None = None
    discount_amount: Decimal | None = None
    min_basket_amount: Decimal | None = None
    allow_stacking: bool = False
    description: str | None = None
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    gift_canonical_ids: frozenset[int] = field(default_factory=frozenset)

    def is_active(self, now: datetime) -> bool:
        """Open-ended bounds count as active — the feed frequently omits them."""
        if self.starts_at and now < self.starts_at:
            return False
        if self.ends_at and now > self.ends_at:
            return False
        return True


def per_unit_price(promo: Promotion, shelf_price: Decimal) -> Promotion:
    """Restate a weighed-goods offer so its price means what its kind says.

    Suppliers disagree about what the price refers to. '9.90 לק"ג' arrives both
    as (0.01 kg, ₪9.90) and as (0.01 kg, ₪0.10), and '2 ק"ג ב-70' as
    (1.85 kg, ₪64.75). Taken literally the second quotes tomatoes at ten agorot.
    The shelf price tells them apart: price ÷ quantity is the per-kilo price when
    it is below the shelf price, or when the literal figure is too small to be
    one. It is also the dearer reading, so a row is never quoted too cheaply.
    """
    qty, price = promo.min_qty, promo.discounted_price
    if not price or qty <= 0 or qty == 1:
        return promo
    if promo.reward_kind == "BUNDLE_PRICE":
        # '3 ק"ג ב-70' as (2.8 kg, ₪23.33): a total below the price of ONE kilo is
        # not a total. Whole quantities are left alone; those are real bundles.
        if qty != int(qty) and price < shelf_price:
            return replace(promo, discounted_price=_money(price * qty))
        return promo
    if promo.reward_kind != "FIXED_PRICE" or qty >= 2:
        return promo
    if qty > 1 and price < shelf_price:         # the same, just under two kilos
        return promo
    scaled = price / qty
    literal_is_absurd = price < shelf_price * _MIN_SINGLE_UNIT_RATIO
    if qty > 1 or scaled < shelf_price or literal_is_absurd:
        return replace(promo, discounted_price=_money(scaled))
    return promo


@dataclass
class _Candidate:
    """A promotion priced against this basket, before conflict resolution."""

    promo: Promotion
    savings: Decimal
    # canonical_id -> units this promo would consume (for conflict detection)
    consumed: dict[int, Decimal]


def _eligible_units(promo: Promotion, lines: list[BasketLine]) -> list[tuple[BasketLine, Decimal]]:
    """(line, usable_qty) for every basket line this promotion covers.

    `max_qty` caps the total units the promo may price, pooled across lines —
    the feed uses it for 'מוגבל ל-3'.
    """
    covered = [ln for ln in lines if ln.canonical_id in promo.canonical_ids]
    if not covered:
        return []
    # Most expensive units first: when a cap or a bundle can only take some of
    # them, discounting the dearest maximizes the customer's saving.
    covered.sort(key=lambda ln: ln.unit_price, reverse=True)

    out: list[tuple[BasketLine, Decimal]] = []
    remaining = promo.max_qty if promo.max_qty and promo.max_qty > 0 else None
    for ln in covered:
        take = ln.quantity if remaining is None else min(ln.quantity, remaining)
        if take <= 0:
            break
        out.append((ln, take))
        if remaining is not None:
            remaining -= take
            if remaining <= 0:
                break
    return out


def _evaluate(
    promo: Promotion,
    lines: list[BasketLine],
    basket_total: Decimal,
    *,
    single_unit_floor: bool = True,
) -> _Candidate | None:
    """Compute what this promotion is worth against this basket, or None.

    `min_basket_amount` is deliberately tested against the PRE-discount total —
    'הנחה בקנייה מעל ₪100' normally means ₪100 of goods, not ₪100 after other
    promotions. The feed does not state which basis applies, so the choice is
    documented here rather than left implicit; it also keeps the result
    order-independent (a post-discount basis would make the outcome depend on
    which promotion was evaluated first).
    """
    if promo.min_basket_amount and basket_total < promo.min_basket_amount:
        return None

    # AMOUNT_OFF is basket-level: it consumes no specific units.
    if promo.reward_kind == "AMOUNT_OFF":
        if not promo.discount_amount or promo.discount_amount <= 0:
            return None
        savings = min(promo.discount_amount, basket_total)
        return _Candidate(promo, _money(savings), {})

    units = _eligible_units(promo, lines)
    if not units:
        return None

    savings = _ZERO
    consumed: dict[int, Decimal] = {}
    kind = promo.reward_kind
    # 'בקניית 2 ומעלה — 20% הנחה': below the minimum there is no offer at all.
    if (
        kind in ("PCT_OFF", "FIXED_PRICE")
        and promo.min_qty > 1
        and sum(q for _, q in units) < promo.min_qty
    ):
        return None

    if kind == "FIXED_PRICE":
        if promo.discounted_price is None or promo.discounted_price <= 0:
            return None
        for ln, qty in units:
            per_unit = ln.unit_price - promo.discounted_price
            if per_unit <= 0:            # promo is not actually cheaper — ignore it
                continue
            # A single-unit price cut this deep is almost never unconditional. The
            # case that forced this: '/ במבה 80ג ב3AR' — ₪3.00 against a ₪9.90
            # shelf price, 70% off one snack at a filling station. Real single-unit
            # loss leaders exist but sit nearer 30-50%; past this line the feed is
            # nearly always describing a bundle or meal deal whose condition it
            # never encoded. Bundles are exempt: min_qty >= 2 states its own
            # condition, and "3 for 17" is allowed to be a steep per-unit drop.
            if (
                single_unit_floor
                and promo.min_qty <= 1
                and promo.discounted_price < ln.unit_price * _MIN_SINGLE_UNIT_RATIO
            ):
                continue
            savings += per_unit * qty
            consumed[ln.canonical_id] = consumed.get(ln.canonical_id, _ZERO) + qty

    elif kind == "PCT_OFF":
        # 100% rows in the feed are not public price cuts. Measured on Yellow,
        # every one is a coupon, employee benefit, free gift or one component
        # of a multi-group meal deal. The engine cannot prove those external
        # conditions, so accepting >=100% fabricates free baskets.
        if not promo.discount_rate or not 0 < promo.discount_rate < 1:
            return None
        for ln, qty in units:
            savings += ln.unit_price * qty * promo.discount_rate
            consumed[ln.canonical_id] = consumed.get(ln.canonical_id, _ZERO) + qty

    elif kind == "BUNDLE_PRICE":
        if (
            promo.discounted_price is None
            or promo.discounted_price <= 0
            or promo.min_qty < 1
        ):
            return None
        # Pool units across every covered line, then form whole bundles.
        pool = [(ln, q) for ln, q in units]
        total_units = sum(q for _, q in pool)
        bundles = int(total_units // promo.min_qty)
        if bundles < 1:
            return None
        needed = Decimal(bundles) * promo.min_qty
        bundled_cost = _ZERO
        for ln, qty in pool:              # dearest first (see _eligible_units)
            if needed <= 0:
                break
            take = min(qty, needed)
            bundled_cost += ln.unit_price * take
            consumed[ln.canonical_id] = consumed.get(ln.canonical_id, _ZERO) + take
            needed -= take
        promo_cost = Decimal(bundles) * promo.discounted_price
        if promo_cost < bundled_cost * _MIN_BUNDLE_UNIT_RATIO:
            return None
        savings = bundled_cost - promo_cost

    elif kind == "NTH_PCT":
        if not promo.discount_rate or not 0 < promo.discount_rate < 1 or promo.min_qty < 2:
            return None
        sets = int(sum(q for _, q in units) // promo.min_qty)
        if sets < 1:
            return None
        reduced = Decimal(sets)
        for ln, qty in sorted(units, key=lambda t: t[0].unit_price):   # cheapest, as in 1+1
            take = min(qty, reduced)
            savings += ln.unit_price * take * promo.discount_rate
            reduced -= take
            consumed[ln.canonical_id] = consumed.get(ln.canonical_id, _ZERO) + qty

    elif kind == "NTH_FREE":
        # Buy `min_qty` of the trigger items, get one unit free.
        gift_ids = promo.gift_canonical_ids - promo.canonical_ids
        if promo.min_qty < (1 if gift_ids else 2):
            return None
        sets = int(sum(q for _, q in units) // promo.min_qty)
        if sets < 1:
            return None

        # A gift may be a DIFFERENT product ('קנה X קבל Y'). When it is, the
        # free unit must come from the gift lines — and if the shopper did not
        # put the gift in the basket there is no saving to claim, only an offer.
        if gift_ids:
            free_pool = [
                (ln, ln.quantity) for ln in lines if ln.canonical_id in gift_ids
            ]
            if not free_pool:
                return None
        else:
            free_pool = list(units)       # same-item 1+1

        # The freed unit is the CHEAPEST eligible one — how retailers actually
        # apply it; assuming otherwise would overstate the saving.
        remaining_free = Decimal(sets)
        for ln, qty in sorted(free_pool, key=lambda t: t[0].unit_price):
            if remaining_free <= 0:
                break
            take = min(qty, remaining_free)
            savings += ln.unit_price * take
            remaining_free -= take
            consumed[ln.canonical_id] = consumed.get(ln.canonical_id, _ZERO) + take

        # The trigger units are committed to the deal too, so no other
        # promotion may also claim them.
        for ln, qty in units:
            consumed[ln.canonical_id] = consumed.get(ln.canonical_id, _ZERO) + qty

    else:                                  # UNKNOWN — never guess a discount
        return None

    if savings <= 0:
        return None
    return _Candidate(promo, _money(savings), consumed)


# Components up to this size are solved exactly (2^n subsets); larger ones fall
# back to greedy. Real conflict sets are 1–3 promotions, so the exact path is
# what actually runs — the cap only bounds the pathological case.
_EXACT_MAX = 14


def _compatible(subset: list[_Candidate]) -> bool:
    """True if these promotions may all apply together.

    Rule: for any canonical product, EITHER a single non-stacking promotion
    (`allowmultiplediscounts = 0`) OR any number of stacking ones — never both.

    Stacking only ever means percentages. Every saving here is measured from the
    shelf price, so adding up two offers that each SET a price ('8.90' and '10.00'
    on one ₪16.10 toothpaste) charged ₪2.80 for it.
    """
    def exclusive(cand: _Candidate) -> bool:
        return not cand.promo.allow_stacking or cand.promo.reward_kind != "PCT_OFF"

    by_item: dict[int, list[_Candidate]] = {}
    for cand in subset:
        for cid in cand.consumed:
            by_item.setdefault(cid, []).append(cand)
    return not any(
        len(cands) > 1 and any(exclusive(c) for c in cands)
        for cands in by_item.values()
    )


def _components(candidates: list[_Candidate]) -> list[list[_Candidate]]:
    """Split candidates into groups that can interact (share a product)."""
    owners: dict[int, list[int]] = {}
    for i, cand in enumerate(candidates):
        for cid in cand.consumed:
            owners.setdefault(cid, []).append(i)

    seen: set[int] = set()
    out: list[list[_Candidate]] = []
    for start in range(len(candidates)):
        if start in seen:
            continue
        stack, group = [start], []
        seen.add(start)
        while stack:
            i = stack.pop()
            group.append(candidates[i])
            for cid in candidates[i].consumed:
                for j in owners.get(cid, ()):
                    if j not in seen:
                        seen.add(j)
                        stack.append(j)
        out.append(group)
    return out


def _best_exact(group: list[_Candidate]) -> list[_Candidate]:
    """Exhaustive search for the highest-saving compatible subset."""
    best: list[_Candidate] = []
    best_value = _ZERO
    for mask in range(1 << len(group)):
        subset = [group[i] for i in range(len(group)) if mask & (1 << i)]
        if not subset or not _compatible(subset):
            continue
        value = sum((c.savings for c in subset), _ZERO)
        if value > best_value:
            best_value, best = value, subset
    return best


def _best_greedy(group: list[_Candidate]) -> list[_Candidate]:
    """Best-value-first fallback for pathologically large conflict groups."""
    chosen: list[_Candidate] = []
    for cand in sorted(group, key=lambda c: c.savings, reverse=True):
        if _compatible(chosen + [cand]):
            chosen.append(cand)
    return chosen


def _resolve_conflicts(candidates: list[_Candidate]) -> list[_Candidate]:
    """Choose the most valuable set of promotions that may legally combine.

    Promotions that share no products cannot interact, so the problem splits
    into independent components. Each component is solved EXACTLY (it is a
    small set-packing instance); only an implausibly large one degrades to
    greedy, and that boundary is explicit rather than silent.
    """
    chosen: list[_Candidate] = []
    for group in _components(candidates):
        if len(group) == 1:
            chosen.extend(group)
        elif len(group) <= _EXACT_MAX:
            chosen.extend(_best_exact(group))
        else:
            chosen.extend(_best_greedy(group))
    return chosen


def price_basket(
    lines: list[BasketLine],
    promotions: list[Promotion],
    now: datetime,
    *,
    single_unit_floor: bool = True,
) -> dict:
    """Price a basket at one store, applying the best compatible promotions.

    Returns the shape the API and the CartBreakdown component consume:
        base_total, final_total, total_savings, lines[], applied_promotions[]
    """
    base_total = _money(sum((ln.line_total for ln in lines), _ZERO))

    active = [p for p in promotions if p.is_active(now)]
    candidates = [
        c
        for p in active
        if (c := _evaluate(p, lines, base_total, single_unit_floor=single_unit_floor))
    ]
    applied = _resolve_conflicts(candidates)

    # Attribute each promotion's saving back to the lines it consumed, so the UI
    # can strike through a per-line price instead of only showing a lump sum.
    line_savings: dict[int, Decimal] = {}
    line_promo: dict[int, Promotion] = {}
    for cand in applied:
        weights = {
            cid: qty * next(ln.unit_price for ln in lines if ln.canonical_id == cid)
            for cid, qty in cand.consumed.items()
        }
        weight_total = sum(weights.values(), _ZERO)
        for cid, weight in weights.items():
            share = cand.savings if weight_total == 0 else cand.savings * weight / weight_total
            line_savings[cid] = line_savings.get(cid, _ZERO) + share
            line_promo.setdefault(cid, cand.promo)

    out_lines = []
    for ln in lines:
        original = _money(ln.line_total)
        saved = _money(min(line_savings.get(ln.canonical_id, _ZERO), original))
        promo = line_promo.get(ln.canonical_id)
        out_lines.append({
            "canonical_id": ln.canonical_id,
            "product_id": ln.product_id,
            "name": ln.name,
            "quantity": float(ln.quantity),
            "unit_price": float(ln.unit_price),
            "original_line_total": float(original),
            "line_total": float(original - saved),
            "found": True,
            "applied_promotion": (
                {
                    "id": promo.id,
                    "reward_kind": promo.reward_kind,
                    "description": promo.description,
                    "min_qty": float(promo.min_qty),
                    "discount_rate": float(promo.discount_rate) if promo.discount_rate else None,
                    "discount_amount": float(promo.discount_amount) if promo.discount_amount else None,
                    "discounted_price": float(promo.discounted_price) if promo.discounted_price else None,
                    "min_basket_amount": (
                        float(promo.min_basket_amount) if promo.min_basket_amount else None
                    ),
                }
                if promo
                else None
            ),
        })

    total_savings = _money(sum((c.savings for c in applied), _ZERO))
    # Never let rounding or a pathological promo produce a negative bill.
    final_total = _money(max(base_total - total_savings, _ZERO))

    return {
        "base_total": float(base_total),
        "final_total": float(final_total),
        "total_savings": float(base_total - final_total),
        "lines": out_lines,
        "applied_promotions": [
            {
                "id": c.promo.id,
                "reward_kind": c.promo.reward_kind,
                "description": c.promo.description,
                "savings": float(c.savings),
                "min_qty": float(c.promo.min_qty),
                "discounted_price": (
                    float(c.promo.discounted_price) if c.promo.discounted_price else None
                ),
                "discount_rate": float(c.promo.discount_rate) if c.promo.discount_rate else None,
                "discount_amount": (
                    float(c.promo.discount_amount) if c.promo.discount_amount else None
                ),
                "min_basket_amount": (
                    float(c.promo.min_basket_amount) if c.promo.min_basket_amount else None
                ),
            }
            for c in applied
        ],
    }

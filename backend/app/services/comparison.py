"""Basket comparison engine.

Given a basket (product ids + quantities) and a city, compute the total cost of
the basket at every relevant branch of Shufersal / Rami Levy / Osher Ad in that
city, then rank them.

Ranking rule (important):
  * A store is "complete" only if it carries *every* requested product.
  * Only complete stores compete for the winner and receive a numeric `rank`
    (1 = cheapest).
  * Incomplete stores are still returned (with their partial total and the list
    of missing products) but get `rank = None` — they are excluded from the
    competition for first place, not hidden.
"""
from __future__ import annotations

import json
import re
from datetime import timezone
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import bindparam, text
from sqlalchemy.orm import Session

from . import fulltext
from .cache import TTLCache
from .store_filters import LIVE_STORES_JOIN, LIVE_STORES_WHERE

_TWO_PLACES = Decimal("0.01")
_NAME_WS = re.compile(r"\s+")

# Characters that are operators in MySQL FULLTEXT BOOLEAN MODE — stripped from tokens.
_FT_OPERATORS = re.compile(r'[+\-><()~*"@]')
# Pure numbers / sizes / percentages — not "prominent".
_NUMERIC = re.compile(r"^[0-9]+([.,][0-9]+)?%?$")
# Size / packaging / unit words to skip when picking prominent words.
_STOP_TOKENS = {
    # units / sizes / packaging
    "ליטר", "ל", "מל", "מיליליטר", "גרם", "גר", "ג", "קג", "קילו", "קילוגרם",
    "יחידה", "יח", "יחי", "מארז", "שישיה", "שישייה", "אריזה", "אריזת", "זוג",
    "חבילה", "בקבוק", "פחית", "קרטון", "ק", "מ", "כ",
    # common Hebrew function words
    "על", "של", "עם", "או", "גם", "את", "אל",
}
# Cap matches per basket item so a generic word can't blow up the price query.
_MATCH_CAP = 80

# What a comparison needs from the database changes once a night, and reading it
# is most of what a comparison costs. So it is kept for a while per PRODUCT, not
# per basket: two baskets are rarely the same, but both have milk in them. Prices
# are kept for less time, so a new load shows within ten minutes. Promotions are
# not kept, since they start and end during the day.
_product_cache = TTLCache(maxsize=3_000, ttl=6 * 3_600)  # id → (its row, its matches)
_branch_cache = TTLCache(maxsize=300, ttl=600)         # city or branch → branches
_price_cache = TTLCache(maxsize=3_000, ttl=600)        # (city or branch, id) → prices
_coverage_cache = TTLCache(maxsize=4_000, ttl=600)     # id → chain, sum, count
_name_cache = TTLCache(maxsize=5_000, ttl=6 * 3_600)   # id → name

# How the product priced at a branch relates to the one in the basket, by tier.
_MATCH = {1: "exact", 2: "same_name", 3: "similar"}


def clear_caches() -> None:
    for cache in (_product_cache, _branch_cache, _price_cache, _coverage_cache, _name_cache):
        cache.clear()


def _norm_name(name: str | None) -> str:
    """Trim and collapse inner whitespace so the same item matches by name."""
    return _NAME_WS.sub(" ", (name or "").strip())


def prominent_tokens(name: str | None, limit: int = 4) -> list[str]:
    """The first few brand/product words of a name (skip numbers/sizes/units).

    'קוקה קולה שישיה 1.5 ליטר' → ['קוקה', 'קולה']

    Up to 4 words: a distinguishing 4th word ('...עם תות') tightens fuzzy
    matching so a plainer variant of the same base can't stand in for it.
    """
    out: list[str] = []
    for raw in re.split(r"[\s\-/,]+", _norm_name(name)):
        word = _FT_OPERATORS.sub("", raw).strip("'\"").strip()
        if len(word) < 2 or _NUMERIC.match(word) or word in _STOP_TOKENS:
            continue
        out.append(word)
        if len(out) >= limit:
            break
    return out


_DIGITS_RE = re.compile(r"\d+")
_PACK_RE = re.compile(r"(\d+)\s*[*x×X]\s*(\d+)")


def size_tokens(name: str | None, limit: int = 2) -> list[str]:
    """Numeric size/quantity tokens that distinguish, e.g., a 10-pack from an
    80g single. 'מארז במבה 10*25 גרם' → ['10', '25'].

    Pack patterns (count×unit, e.g. '4*55גרם') keep BOTH numbers even when the
    count is a single digit — otherwise a 4-pack's signature collapses onto the
    single bag's ('4*55' → ['55']) and the multipack price hijacks the
    comparison. Standalone single digits stay ignored ('חלב 3% 1 ליטר' → [])."""
    text_ = name or ""
    out: list[str] = []

    def _add(n: str) -> None:
        if n not in out and len(out) < limit:
            out.append(n)

    for m in _PACK_RE.finditer(text_):
        _add(m.group(1))
        _add(m.group(2))
    for n in _DIGITS_RE.findall(text_):
        if len(n) >= 2:  # FULLTEXT min token size is 2
            _add(n)
    return out


def _same_name_ids(db: Session, ids: list[int]) -> dict[int, list[int]]:
    """{product id: ids of products with the same (trim+collapsed) name} — the same
    item sold under different barcodes across chains."""
    # Joins on the pre-normalized generated column (indexed) — normalizing
    # inside the query would disable the index and full-scan products.
    rows = db.execute(
        text(
            """
            SELECT rep.id, p2.id
            FROM products rep
            JOIN products p2 ON p2.name_norm = rep.name_norm
            WHERE rep.id IN :ids AND rep.name_norm <> ''
            """
        ).bindparams(bindparam("ids", expanding=True)),
        {"ids": ids},
    ).all()
    out: dict[int, list[int]] = {pid: [] for pid in ids}
    for pid, other in sorted(tuple(r) for r in rows):
        if len(out[pid]) < _MATCH_CAP:
            out[pid].append(other)
    return out


# Hebrew final letters → base form, so a suffixed word still prefix-matches its
# root ('מגבון' vs 'מגבוני': final ן ≠ medial נ in Unicode). MySQL FULLTEXT
# normalizes these; Python str.startswith does not, so we do it ourselves.
_FINALS = str.maketrans("ךםןףץ", "כמנפצ")


def _definal(s: str) -> str:
    return s.translate(_FINALS)


def _head_ok(cand_name: str, head: str | None) -> bool:
    """Candidate keeps the query's HEAD word (its first prominent token).

    FULLTEXT containment is one-directional, so 'קוקוס טבעי' matched
    'שמן קוקוס טבעי' / 'קמח קוקוס' — different products that merely contain the
    query words. Requiring the candidate's own first prominent word to
    prefix-match the query's head rejects those (head שמן/קמח ≠ קוקוס) while
    keeping true variants ('אוכמניות' ↔ 'אוכמניות טריות', 'מגבון' ↔ 'מגבוני')."""
    if not head:
        return True
    ct = prominent_tokens(cand_name)
    if not ct:
        return True  # nothing to compare — don't over-reject
    c, h = _definal(ct[0]), _definal(head)
    return c.startswith(h) or h.startswith(c)


def _fuzzy_filter(rows: list, sizes: list[str], head: str | None) -> list[int]:
    """Keep candidates whose OWN size signature equals the query's AND whose
    head prominent word matches — the two bidirectional guards on fuzzy match.

    Size: FULLTEXT/LIKE is one-directional, so a 4-pack '4*55גרם' still matches a
    '55 גר' query; comparing full signatures both ways rejects it."""
    want = set(sizes)
    out = []
    for rid, name in rows:
        if sizes and set(size_tokens(name)) != want:
            continue
        if not _head_ok(name, head):
            continue
        out.append(rid)
    return out


def _fuzzy_ids(db: Session, names: dict[int, str | None]) -> dict[int, list[int]]:
    """{product id: strict fuzzy matches} for a whole basket at once.

    Strict: require EVERY brand word (prefix) AND every size token, then keep only
    candidates with a matching size signature and head word.

    Including the size tokens is what stops a cheap single bag from matching an
    expensive multipack (their numeric signatures differ). Items with no numbers
    (e.g. produce) fall back to brand-only matching.
    """
    out: dict[int, list[int]] = {pid: [] for pid in names}
    unmatched: dict[int, tuple[list[str], list[str]]] = {}
    for pid, name in names.items():
        brand, sizes = prominent_tokens(name), size_tokens(name)
        if not brand and not sizes:
            continue
        # None ⇒ this database has no FULLTEXT; the LIKE fallback below covers it.
        rows = fulltext.fetch(
            db,
            text(
                """
                SELECT id, name FROM products
                WHERE MATCH(name) AGAINST (:expr IN BOOLEAN MODE)
                LIMIT :cap
                """
            ),
            {
                "expr": " ".join([f"+{t}*" for t in brand] + [f"+{n}" for n in sizes]),
                "cap": _MATCH_CAP,
            },
        )
        if rows:
            out[pid] = _fuzzy_filter(
                [(r["id"], r["name"]) for r in rows], sizes, brand[0] if brand else None
            )
        else:
            unmatched[pid] = (brand, sizes)
    if unmatched:
        out.update(_like_ids(db, unmatched))
    return out


def _like_ids(
    db: Session, wanted: dict[int, tuple[list[str], list[str]]]
) -> dict[int, list[int]]:
    """Precise LIKE fallback: require ALL tokens as substrings (not just one).

    No index helps a LIKE '%word%', and reading all 250,000 names took a second,
    or three with a few shoppers at once. But `_head_ok` keeps only candidates
    that lead with the item's own head word, and those the name index can find.
    """
    found: dict[int, list[int]] = {}
    headed = {pid: tokens for pid, tokens in wanted.items() if tokens[0]}
    if headed:
        found.update(_like_pass(db, headed, *_lead_ranges({b[0] for b, _ in headed.values()})))
    # Nothing but numbers to go by: such a name can match anywhere.
    bare = {pid: tokens for pid, tokens in wanted.items() if not tokens[0]}
    if bare:
        found.update(_like_pass(db, bare, "", {}))
    return found


# Every letter a one-letter word can be, and the longer words that are skipped
# when looking for a name's head word.
_SKIPPED_LEADS = (
    [chr(c) for c in range(ord("א"), ord("ת") + 1)]
    + [chr(c) for c in range(ord("a"), ord("z") + 1)]
    + sorted(w for w in _STOP_TOKENS if len(w) > 1)
)


def _lead_ranges(heads: set[str]) -> tuple[str, dict[str, str]]:
    """SQL (and its parameters) for every name `_head_ok` could accept for `heads`.

    That is a name that starts with the head word, or with a shorter word the
    head word starts with ('מגבון' for 'מגבוני'), or with something that is not a
    head word at all: a number, a sign, a single letter, a unit. It may let in
    too much, never too little; the caller still filters.
    """
    words = set(_SKIPPED_LEADS)
    for head in heads:
        words.update(head[:k] for k in range(2, len(head)))
    # Spaces, signs and digits sort before 'a', so this range is "the word, and
    # then no further letter".
    parts = ["name_norm < 'a'"]
    params: dict[str, str] = {}
    for n, word in enumerate(sorted(words)):
        parts.append(f"(name_norm >= :w{n} AND name_norm < :x{n})")
        params |= {f"w{n}": word, f"x{n}": word + "a"}
    for n, head in enumerate(sorted(heads)):
        parts.append(f"name_norm LIKE :h{n}")
        params[f"h{n}"] = f"{head}%"
    return f"({' OR '.join(parts)}) AND", params


def _like_pass(
    db: Session, wanted: dict[int, tuple[list[str], list[str]]], leads: str, params: dict[str, str]
) -> dict[int, list[int]]:
    """One query for all of `wanted`, limited to the names in `leads` if given."""
    params = dict(params)
    conditions = []
    for n, (brand, sizes) in enumerate(wanted.values()):
        tokens = brand + sizes
        conditions.append(" AND ".join(f"name_norm LIKE :t{n}_{i}" for i in range(len(tokens))))
        params.update({f"t{n}_{i}": f"%{token}%" for i, token in enumerate(tokens)})
    # The database also says WHICH item each row matched, so that its own rules
    # for comparing letters apply and not Python's.
    flags = ", ".join(f"({c}) AS m{n}" for n, c in enumerate(conditions))
    # Left to itself the planner still reads the whole table.
    index = "FORCE INDEX (idx_products_name_norm)" if leads else ""
    rows = db.execute(
        text(
            f"SELECT id, name, {flags} FROM products {index} "
            f"WHERE {leads} ({' OR '.join(f'({c})' for c in conditions)})"
        ),
        params,
    ).all()
    rows = sorted(rows, key=lambda r: r[0])
    return {
        pid: _fuzzy_filter(
            [(r[0], r[1]) for r in rows if r[2 + n]][:_MATCH_CAP], sizes, brand[0] if brand else None
        )
        for n, (pid, (brand, sizes)) in enumerate(wanted.items())
    }


def _money(value: Decimal | None) -> float | None:
    if value is None:
        return None
    return float(value.quantize(_TWO_PLACES, rounding=ROUND_HALF_UP))


def _select_branches(ordered: list[dict], limit: int) -> list[dict]:
    """Cap the result to `limit` branches, favouring the cheapest while keeping
    a mix of chains: take the cheapest branch of each chain first, then fill the
    remaining slots with the next-cheapest branches. Display order is preserved.
    """
    if len(ordered) <= limit:
        return ordered

    rank_of = {s["store_id"]: i for i, s in enumerate(ordered)}
    chosen: list[dict] = []
    seen: set[int] = set()

    seen_chains: set[str] = set()
    for s in ordered:  # cheapest branch per chain (ordered is already cheapest-first)
        if s["chain_name"] not in seen_chains:
            seen_chains.add(s["chain_name"])
            chosen.append(s)
            seen.add(s["store_id"])

    for s in ordered:  # fill remaining slots with the cheapest branches left
        if len(chosen) >= limit:
            break
        if s["store_id"] not in seen:
            chosen.append(s)
            seen.add(s["store_id"])

    chosen = chosen[:limit]
    chosen.sort(key=lambda s: rank_of[s["store_id"]])
    return chosen


_RANKING_FIELDS = (
    "store_id", "chain_id", "chain_name", "store_name", "address", "city", "total",
    "missing_count", "is_complete", "rank", "pct_above_cheapest",
)


def ranking_rows(ordered: list[dict]) -> list[dict]:
    """Every branch in its true place, without its lines.

    `stores` holds a mix of chains, so a place counted off that list is wrong:
    the seventh branch in it can be the 58th in the city.
    """
    return [
        {field: s.get(field) for field in _RANKING_FIELDS}
        | {
            "prices_loaded_at": s.get("prices_loaded_at"),
            "similar_count": sum(i.get("match") == "similar" for i in s["items"]),
        }
        for s in ordered
    ]


def basket_summary(db: Session, items: list) -> dict:
    """FR-3.6 — lightweight basket summary for the sidebar: estimated cost
    (average price of each item across every branch carrying it, × quantity)
    and per-chain coverage.

    The averages are shelf prices, BEFORE promotions, so they compare with a
    branch's `base_total` and never with its `total`. With `priced_count` below
    `item_count` the estimate lacks a product and compares with neither.

    Uses the cheap same-name tier only — deliberately NOT the full tiered
    comparison — so coverage may under-count fuzzy-only matches but never
    over-promises what the comparison will find.
    """
    qty: dict[int, Decimal] = {}
    for it in items:
        qty[it.product_id] = qty.get(it.product_id, Decimal("0")) + Decimal(str(it.quantity))
    ids = list(qty)
    if not ids:
        return {"item_count": 0, "priced_count": 0, "estimated_total": None, "chains": []}

    coverage = _coverage(db, ids)
    est = Decimal("0")
    priced = 0
    items_covered: dict[str, int] = {}
    for rid in ids:
        chains = coverage[rid]
        count = sum(n for _, _, n in chains)
        if count:
            priced += 1
            est += sum((total for _, total, _ in chains), Decimal("0")) / count * qty[rid]
        for chain_name, _, _ in chains:
            items_covered[chain_name] = items_covered.get(chain_name, 0) + 1

    return {
        "item_count": len(ids),
        "priced_count": priced,
        "estimated_total": _money(est) if priced else None,
        "chains": [
            {"chain_name": c, "items_covered": items_covered[c]}
            for c in sorted(items_covered, key=str.casefold)
        ],
    }


def _coverage(db: Session, ids: list[int]) -> dict[int, list[tuple[str, Decimal, int]]]:
    """{product id: [(chain name, sum of prices, number of prices)]}, matched by name."""
    found = {rid: _coverage_cache.get(rid) for rid in ids}
    missing = [rid for rid, chains in found.items() if chains is None]
    if missing:
        rows = db.execute(
            text(
                f"""
                SELECT rep.id, s.chain_name, SUM(pr.price), COUNT(pr.price)
                FROM products rep
                JOIN products p2 ON p2.name_norm = rep.name_norm
                JOIN prices pr ON pr.product_id = p2.id
                JOIN stores s ON s.id = pr.store_id
                {LIVE_STORES_JOIN}
                WHERE rep.id IN :ids
                  AND pr.price > 0
                  AND {LIVE_STORES_WHERE}
                GROUP BY rep.id, s.chain_name
                """
            ).bindparams(bindparam("ids", expanding=True)),
            {"ids": missing},
        ).all()
        for rid in missing:
            found[rid] = []
        for rid, chain_name, total, count in rows:
            found[rid].append((chain_name, Decimal(str(total or 0)), int(count)))
        for rid in missing:
            _coverage_cache.set(rid, found[rid])
    return found


def _dedup_twin_stores(result_stores: list[dict]) -> list[dict]:
    """Collapse duplicate feed entries for the same physical branch.

    The chains' own store files sometimes publish TWO store codes for one
    physical branch (e.g. Shufersal 'BE אריאל' under codes 639 and 787 — one
    with no address and a stale, thinner price list), so the comparison showed
    the same branch twice, occasionally with outdated prices.

    Twins = same (chain_id, city, store_name). They are kept apart only when
    every entry carries its own distinct real address (genuinely two branches,
    e.g. two same-named stores along one long street). The surviving
    representative is the richest entry: most basket items found, then the one
    with an address, then the cheaper total.
    """
    groups: dict[tuple, list[dict]] = {}
    for s in result_stores:
        key = (s["chain_id"], s["city"], (s["store_name"] or "").strip())
        groups.setdefault(key, []).append(s)

    out: list[dict] = []
    for group in groups.values():
        if len(group) > 1:
            addresses = {(s["address"] or "").strip() for s in group}
            addresses.discard("")
            if len(addresses) < len(group):  # not all distinct+real → collapse
                group.sort(
                    key=lambda s: (
                        -s["found_count"],
                        not (s["address"] or "").strip(),
                        s["total"],
                    )
                )
                group = group[:1]
        out.extend(group)
    return out


def build_comparison(
    city: str,
    pids: list[int],
    qty_by_pid: dict[int, Decimal],
    products: dict[int, dict],
    price_rows: list[dict],
    limit: int | None = 10,
) -> dict:
    """Pure ranking logic (no DB) — unit-testable.

    `price_rows` are dict rows with: store_id, chain_id, chain_name, store_name,
    address, city, product_id, price (Decimal), and optionally `match` and
    `matched_product_id`, which say what was priced. Results are capped to `limit`
    branches (cheapest-first, with a mix of chains).
    """
    # group prices by store; guard against accidental duplicates (keep cheapest)
    stores: dict[int, dict] = {}
    for r in price_rows:
        sid = r["store_id"]
        acc = stores.get(sid)
        if acc is None:
            acc = stores[sid] = {
                "store_id": sid,
                "chain_id": r["chain_id"],
                "chain_name": r["chain_name"],
                "store_name": r["store_name"],
                "address": r["address"],
                "city": r["city"],
                "prices_loaded_at": r.get("prices_loaded_at"),
                "prices": {},
            }
        pid = r["product_id"]
        price = r["price"]
        if price is not None and (pid not in acc["prices"] or price < acc["prices"][pid][0]):
            acc["prices"][pid] = (price, r.get("match", "exact"), r.get("matched_product_id", pid))

    # Most branches of a chain charge the same, so a line is worked out once per
    # (product, what was priced) and copied for each branch that charges it.
    lines: dict[tuple, tuple[Decimal, dict]] = {}
    result_stores: list[dict] = []
    for acc in stores.values():
        items_out = []
        total = Decimal("0")
        missing: list[int] = []
        for pid in pids:
            qty = qty_by_pid[pid]
            priced = acc["prices"].get(pid)
            if priced is None:
                missing.append(pid)
                items_out.append(
                    {
                        "product_id": pid,
                        "quantity": float(qty),
                        "unit_price": None,
                        "line_total": None,
                        "found": False,
                    }
                )
            else:
                known = lines.get((pid, priced))
                if known is None:
                    price, match, matched_id = priced
                    line = price * qty
                    known = lines[pid, priced] = (
                        line,
                        {
                            "product_id": pid,
                            "quantity": float(qty),
                            "unit_price": _money(price),
                            "line_total": _money(line),
                            "found": True,
                            "match": match,
                            "matched_product_id": matched_id,
                        },
                    )
                total += known[0]
                items_out.append(dict(known[1]))
        result_stores.append(
            {
                "store_id": acc["store_id"],
                "chain_id": acc["chain_id"],
                "chain_name": acc["chain_name"],
                "store_name": acc["store_name"],
                "address": acc["address"],
                "city": acc["city"],
                "prices_loaded_at": acc["prices_loaded_at"],
                "total": _money(total),
                "found_count": len(pids) - len(missing),
                "missing_count": len(missing),
                "missing_product_ids": missing,
                "is_complete": not missing,
                "rank": None,
                "pct_above_cheapest": None,
                "items": items_out,
            }
        )

    # collapse duplicate feed entries for the same physical branch (stale twin
    # store codes in the source files) before ranking
    result_stores = _dedup_twin_stores(result_stores)

    # complete stores compete for the winner; incomplete are shown but unranked
    complete = [s for s in result_stores if s["is_complete"]]
    incomplete = [s for s in result_stores if not s["is_complete"]]
    complete.sort(key=lambda s: s["total"])
    for i, s in enumerate(complete, start=1):
        s["rank"] = i
    # price gap (%) vs the cheapest complete basket (FR-4.2); incomplete stores
    # keep None — a partial total is not comparable.
    if complete and complete[0]["total"]:
        cheapest = complete[0]["total"]
        for s in complete:
            s["pct_above_cheapest"] = round((s["total"] - cheapest) / cheapest * 100, 1)
    # show the "closest to complete, then cheapest" incomplete stores first
    incomplete.sort(key=lambda s: (s["missing_count"], s["total"]))

    ordered = complete + incomplete
    winner_id = complete[0]["store_id"] if complete else None
    # `limit=None` returns every branch — used when promotions are priced
    # afterwards, so a branch that only wins *after* a discount is not cut
    # before it was ever evaluated.
    shown = _select_branches(ordered, limit) if limit else ordered

    return {
        "city": city,
        "requested_product_ids": pids,
        "products": [
            products.get(pid, {"id": pid, "name": None, "barcode": None}) for pid in pids
        ],
        "store_count": len(ordered),          # total branches found in the city
        "complete_store_count": len(complete),
        "shown_store_count": len(shown),      # branches actually returned (≤ limit)
        "winner_store_id": winner_id,
        "message": None if shown else "No stores in this city",
        "ranking": ranking_rows(ordered),
        "stores": shown,
    }


def _products(db: Session, ids: list[int]) -> dict[int, tuple[dict, dict[int, int]]]:
    """{id: (display row, {candidate product id: match tier})} for the ids that exist.

    Tiers: 1 = the exact product, 2 = same normalized name, 3 = strict fuzzy with
    brand + size tokens.
    """
    found = {pid: hit for pid in ids if (hit := _product_cache.get(pid)) is not None}
    missing = [pid for pid in ids if pid not in found]
    if not missing:
        return found
    rows = db.execute(
        text(
            "SELECT id, name, barcode, manufacturer, unit_of_measure, is_weighted "
            "FROM products WHERE id IN :ids"
        ).bindparams(bindparam("ids", expanding=True)),
        {"ids": missing},
    ).mappings().all()
    if not rows:
        return found
    same_name = _same_name_ids(db, [r["id"] for r in rows])
    fuzzy = _fuzzy_ids(db, {r["id"]: r["name"] for r in rows})
    for r in rows:
        tiers: dict[int, int] = {r["id"]: 1}
        for pid in same_name[r["id"]]:
            tiers.setdefault(pid, 2)
        for pid in fuzzy[r["id"]]:
            tiers.setdefault(pid, 3)
        found[r["id"]] = (dict(r), tiers)
        _product_cache.set(r["id"], found[r["id"]])
    return found


def _branches(db: Session, city: str, store_id: int | None) -> dict[int, dict]:
    """{store id: branch details} of the live branches in a city, or of one branch."""
    scope = city if store_id is None else store_id
    branches = _branch_cache.get(scope)
    if branches is None:
        rows = db.execute(
            text(
                f"""
                SELECT s.id AS store_id, s.chain_id, s.chain_name, s.store_name,
                       s.address, s.city, s.last_seen_at
                FROM stores s
                {LIVE_STORES_JOIN}
                WHERE {"s.id = :sid" if store_id is not None else "s.city = :city"}
                  AND {LIVE_STORES_WHERE}
                ORDER BY s.id
                """
            ),
            {"sid": store_id} if store_id is not None else {"city": city},
        ).mappings().all()
        branches = {}
        for r in rows:
            branch = dict(r)
            seen = branch.pop("last_seen_at", None)     # the database keeps UTC, unmarked
            branch["prices_loaded_at"] = seen.replace(tzinfo=timezone.utc) if seen else None
            branches[branch["store_id"]] = branch
        if branches:
            _branch_cache.set(scope, branches)
    return branches


def _item_prices(
    db: Session, city: str, store_id: int | None, tiers_of: dict[int, dict[int, int]]
) -> dict[int, dict[int, tuple[int, Decimal, int]]]:
    """{basket product id: {store id: (match tier, price, id of the product priced)}}.

    At each branch the best available tier wins, then the cheapest price in it.
    """
    scope = city if store_id is None else store_id
    found = {rid: hit for rid in tiers_of
             if (hit := _price_cache.get((scope, rid))) is not None}
    missing = [rid for rid in tiers_of if rid not in found]
    if not missing:
        return found

    # One row per product, holding {store id: price} as JSON. The driver parses
    # rows in pure Python, and a thousand (branch, product) rows, each repeating
    # the branch's name and address, were most of the cost of a comparison.
    # Prices travel as text so that no digit passes through a float.
    rows = db.execute(
        text(
            f"""
            SELECT pr.product_id,
                   JSON_OBJECTAGG(pr.store_id, CAST(pr.price AS CHAR)) AS price_by_store
            FROM stores s
            {LIVE_STORES_JOIN}
            JOIN prices pr ON pr.store_id = s.id
            WHERE {"s.id = :sid" if store_id is not None else "s.city = :city"}
              AND pr.product_id IN :pids
              AND pr.price > 0          -- 0 in the feed means "not priced"
              AND {LIVE_STORES_WHERE}
            GROUP BY pr.product_id
            """
        ).bindparams(bindparam("pids", expanding=True)),
        {
            "pids": sorted({pid for rid in missing for pid in tiers_of[rid]}),
            **({"sid": store_id} if store_id is not None else {"city": city}),
        },
    ).all()

    # One product can be a candidate for several basket lines.
    wanted: dict[int, list[tuple[int, int]]] = {}
    for rid in missing:
        for pid, tier in tiers_of[rid].items():
            wanted.setdefault(pid, []).append((rid, tier))
    best: dict[int, dict[int, tuple[int, Decimal, int]]] = {rid: {} for rid in missing}
    for pid, price_by_store in rows:
        prices = [(int(sid), Decimal(p)) for sid, p in json.loads(price_by_store).items()]
        for rid, tier in wanted[pid]:
            line = best[rid]
            for sid, price in prices:
                current = line.get(sid)
                if current is None or (tier, price, pid) < current:
                    line[sid] = (tier, price, pid)
    for rid in missing:
        found[rid] = best[rid]
        _price_cache.set((scope, rid), found[rid])
    return found


def _name_matches(db: Session, stores: list[dict]) -> None:
    """Put the name of what was priced on each line that is only a similar product."""
    lines = [i for s in stores for i in s["items"] if i.get("match") == "similar"]
    names = {pid: _name_cache.get(pid) for pid in {i["matched_product_id"] for i in lines}}
    missing = [pid for pid, name in names.items() if name is None]
    if missing:
        rows = db.execute(
            text("SELECT id, name FROM products WHERE id IN :ids").bindparams(
                bindparam("ids", expanding=True)
            ),
            {"ids": missing},
        ).mappings().all()
        for r in rows:
            names[r["id"]] = (r["name"] or "").strip()
            _name_cache.set(r["id"], names[r["id"]])
    for item in lines:
        item["matched_name"] = names[item["matched_product_id"]] or None


def compare_basket(
    db: Session,
    city: str,
    items: list,
    *,
    store_id: int | None = None,
    limit: int | None = 10,
    exact_only: bool = False,
) -> dict:
    """Compare a basket with tiered product matching (per store, per item):

      Tier 1 — the exact submitted product_id, if the store carries it.
      Tier 2 — products with the same (normalized) name (same item, different
               barcode across chains).
      Tier 3 — strict fuzzy: brand words AND size tokens (so a 10-pack never
               borrows a cheap single bag's price).

    For each (store, item) we take the BEST available tier and the cheapest price
    within it — an exact/name match is never overridden by a cheaper-but-wrong
    fuzzy match. Each line says which tier it was (`match`), and `ranking` holds
    every branch in its true place. With `exact_only` only tier 1 counts: the very
    same barcode, so a branch that sells the item under another one lacks it.

    With `store_id` the same matching runs for that one branch only (the
    "my branch" view), whatever its city: the result holds that branch alone,
    or no branch when it sells none of the items. `limit=None` returns every
    branch instead of the ten worth showing.
    """
    empty = {
        "city": city,
        "requested_product_ids": [],
        "products": [],
        "store_count": 0,
        "complete_store_count": 0,
        "shown_store_count": 0,
        "winner_store_id": None,
        "message": "No stores in this city",
        "ranking": [],
        "stores": [],
    }

    # 1. one basket line per distinct submitted id; sum quantities for repeats
    qty_by_repr: dict[int, Decimal] = {}
    for it in items:
        qty_by_repr[it.product_id] = qty_by_repr.get(it.product_id, Decimal("0")) + Decimal(
            str(it.quantity)
        )
    repr_ids = list(qty_by_repr)
    if not repr_ids:
        return empty

    # 2. the submitted products and every product that may stand in for them
    products = _products(db, repr_ids)
    repr_ids = [rid for rid in repr_ids if rid in products]
    if not repr_ids:
        return empty
    products_meta = {
        rid: {
            "id": rid,
            "name": (info["name"] or "").strip(),
            "barcode": info["barcode"],
            # Carried purely so the product TILE is identical here and in search:
            # ProductImage seeds its colour on the manufacturer and its glyph on the
            # unit/weight, so a ProductBrief without them rendered the same product
            # in a different colour on this surface than in the cart.
            "manufacturer": info["manufacturer"],
            "unit_of_measure": info["unit_of_measure"],
            "is_weighted": info["is_weighted"],
        }
        for rid in repr_ids
        for info in (products[rid][0],)
    }

    # 3. one price per (branch, basket line)
    branches = _branches(db, city, store_id)
    prices = _item_prices(db, city, store_id, {rid: products[rid][1] for rid in repr_ids})
    chosen = [
        {**branch, "product_id": rid, "price": price, "match": _MATCH[tier], "matched_product_id": pid}
        for sid, branch in branches.items()
        for rid in repr_ids
        if sid in prices[rid]
        for tier, price, pid in (prices[rid][sid],)
        if tier == 1 or not exact_only
    ]

    # Rank on base prices WITHOUT capping, then let the promotion layer reprice
    # and re-rank — a branch that only wins after a discount must still be in
    # the running when discounts are applied.
    result = build_comparison(city, repr_ids, qty_by_repr, products_meta, chosen, limit=None)

    from .promotions import apply_promotions   # local import avoids a cycle

    result = apply_promotions(db, result, limit=limit, branch_ids=list(branches))
    _name_matches(db, result["stores"])
    return result

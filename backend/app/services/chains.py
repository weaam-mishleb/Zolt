"""Browse by chain: every chain, its branches, and what one branch sells.

The comparison answers "where is my basket cheapest in this city". This answers
the other question shoppers ask: "I shop at this branch — what does my basket
cost there?" Both read the same live-branch rule (store_filters), so a branch
that the comparison would hide is never offered here either.
"""
from __future__ import annotations

import re

from sqlalchemy import bindparam, text
from sqlalchemy.orm import Session

from .cache import TTLCache
from .store_filters import LIVE_STORES_JOIN, LIVE_STORES_WHERE, ONLINE_STORES

# The chain list changes only when the nightly ETL runs.
_chains_cache = TTLCache(maxsize=4, ttl=600)


def merge_chains(rows: list[dict]) -> list[dict]:
    """Fold chain ids that carry the same name into one entry (pure).

    A few retailers publish under two chain ids (משנת יוסף has two). To a
    shopper that is one chain, so it is listed once, and its branches are the
    union. The id of the larger half is the entry's key, so the key is stable
    between runs.
    """
    by_name: dict[str, dict] = {}
    for r in sorted(rows, key=lambda r: -r["store_count"]):
        name = (r["chain_name"] or "").strip()
        if not name:
            continue
        entry = by_name.get(name)
        if entry is None:
            by_name[name] = {
                "chain_id": r["chain_id"],
                "chain_ids": [r["chain_id"]],
                "chain_name": name,
                "store_count": int(r["store_count"]),
                "city_count": int(r["city_count"]),
            }
        else:
            entry["chain_ids"].append(r["chain_id"])
            entry["store_count"] += int(r["store_count"])
            # Cities can overlap between the halves; the larger count is a floor.
            entry["city_count"] = max(entry["city_count"], int(r["city_count"]))
    return sorted(by_name.values(), key=lambda c: (-c["store_count"], c["chain_name"]))


def list_chains(db: Session) -> list[dict]:
    cached = _chains_cache.get("all")
    if cached is not None:
        return [dict(c, chain_ids=list(c["chain_ids"])) for c in cached]
    rows = db.execute(
        text(
            f"""
            SELECT s.chain_id, MAX(s.chain_name) AS chain_name,
                   COUNT(*) AS store_count, COUNT(DISTINCT s.city) AS city_count
            FROM stores s
            {LIVE_STORES_JOIN}
            WHERE {LIVE_STORES_WHERE}
            GROUP BY s.chain_id
            """
        )
    ).mappings().all()
    chains = merge_chains([dict(r) for r in rows])
    _chains_cache.set("all", chains)
    return [dict(c, chain_ids=list(c["chain_ids"])) for c in chains]


def chain_branches(db: Session, chain_id: str) -> list[dict]:
    """Live branches of a chain (and of any id merged with it), by city."""
    chain = next((c for c in list_chains(db) if chain_id in c["chain_ids"]), None)
    if chain is None:
        return []
    rows = db.execute(
        text(
            f"""
            SELECT s.id, s.chain_id, s.sub_chain_id, s.store_code,
                   s.chain_name, s.store_name, s.address, s.city
            FROM stores s
            {LIVE_STORES_JOIN}
            WHERE s.chain_id IN :cids AND {LIVE_STORES_WHERE}
            ORDER BY s.city, s.store_name
            """
        ).bindparams(bindparam("cids", expanding=True)),
        {"cids": chain["chain_ids"]},
    ).mappings().all()
    return [{**dict(r), "online": is_online(r)} for r in rows]


# A chain's web shop is published as a branch; its name or "address" gives it
# away ("אינטרנט", "משלוחים", a URL). ONLINE_STORES covers the ones that don't.
_ONLINE_RE = re.compile(r"אינטרנט|משלוחים|אתר|online|https?:|www\.|\.co\b|\.org\b", re.I)


def is_online(row) -> bool:
    key = (row.get("chain_id"), row.get("sub_chain_id") or "", row.get("store_code"))
    if key in ONLINE_STORES:
        return True
    if row.get("city"):
        return False
    return bool(_ONLINE_RE.search(f"{row.get('store_name') or ''} {row.get('address') or ''}"))


def get_store(db: Session, store_id: int) -> dict | None:
    """One live branch, or None (unknown, retired, or not a grocery store)."""
    row = db.execute(
        text(
            f"""
            SELECT s.id, s.chain_id, s.chain_name, s.store_name, s.address, s.city
            FROM stores s
            {LIVE_STORES_JOIN}
            WHERE s.id = :sid AND {LIVE_STORES_WHERE}
            """
        ),
        {"sid": store_id},
    ).mappings().first()
    return dict(row) if row else None


def search_in_store(db: Session, store_id: int, q: str, limit: int = 20) -> list[dict]:
    """Products this branch sells whose name, maker or barcode matches `q`,
    with the branch's own price.

    Starts from the branch's price rows (idx_price_store), so it never offers a
    product the branch does not sell, and it does not need FULLTEXT, which the
    production database lacks. One entry per name, like the main search.
    """
    q = q.strip()
    if not q:
        return []
    params = {"sid": store_id, "contains": f"%{q}%", "prefix": f"{q}%", "limit": limit}
    if q.isdigit() and len(q) >= 4:
        match = "p.barcode LIKE :prefix"
    else:
        match = "(p.name LIKE :contains OR p.manufacturer LIKE :contains)"
    rows = db.execute(
        text(
            f"""
            SELECT MIN(p.id) AS id, MIN(p.barcode) AS barcode, p.name,
                   MIN(p.manufacturer) AS manufacturer, MIN(p.unit_qty) AS unit_qty,
                   MIN(p.unit_of_measure) AS unit_of_measure,
                   MIN(p.quantity) AS quantity, MAX(p.is_weighted) AS is_weighted,
                   MAX(p.availability) AS availability, MIN(pr.price) AS price
            FROM prices pr
            JOIN products p ON p.id = pr.product_id
            WHERE pr.store_id = :sid AND pr.price IS NOT NULL AND {match}
            GROUP BY p.name
            ORDER BY (p.name LIKE :prefix) DESC, availability DESC, CHAR_LENGTH(p.name) ASC
            LIMIT :limit
            """
        ),
        params,
    ).mappings().all()
    return [dict(r) for r in rows]

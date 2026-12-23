"""What a product costs across the country, before any city is chosen.

`price` is the lowest shelf price in any live branch, and `branches` how many
live branches sell the product. Read from `prices` itself: `price_history` holds
the same numbers in fewer rows, but only for chains loaded since it was added.
"""
from __future__ import annotations

import threading
from collections.abc import Hashable
from statistics import median

from sqlalchemy import bindparam, text
from sqlalchemy.orm import Session

from .cache import TTLCache
from .store_filters import LIVE_STORES_JOIN, LIVE_STORES_WHERE

MAX_IDS = 100

# A lowest price under this share of what chains usually ask is a typing error in
# one branch's file, not an offer: 0.90 for a 9 shekel item. It is passed over.
_TOO_CHEAP = 0.4

_cache = TTLCache(maxsize=4_000, ttl=1_800)      # product id → its price, or False
_lock = threading.Lock()


def lowest_price(chain_prices: list[float]) -> float | None:
    """The lowest of the chains' lowest prices that can be believed."""
    if not chain_prices:
        return None
    floor = _TOO_CHEAP * median(chain_prices)
    return min(p for p in chain_prices if p >= floor)


def nationwide(db: Session, groups: dict[Hashable, list[int]]) -> dict[Hashable, dict]:
    """{key: {"price", "branches"}} for groups of product ids that are one item.

    One item may be sold under several barcodes, and a branch may stock two of
    them, so branches are counted once per group instead of added up. A group no
    live branch sells is left out.
    """
    keys = [k for k, ids in groups.items() if ids]
    if not keys:
        return {}
    ids = [pid for k in keys for pid in groups[k]]
    params: dict = {"ids": ids}
    if len(ids) == len(keys):
        group, key_of = "pr.product_id", {groups[k][0]: k for k in keys}
    else:
        cases = []
        for i, k in enumerate(keys):
            for pid in groups[k]:
                cases.append(f"WHEN {int(pid)} THEN {i}")
        group, key_of = f"CASE pr.product_id {' '.join(cases)} END", dict(enumerate(keys))
    rows = db.execute(
        text(
            f"""
            SELECT {group} AS item, s.chain_id, MIN(pr.price) AS price,
                   COUNT(DISTINCT pr.store_id) AS branches
            FROM prices pr
            JOIN stores s ON s.id = pr.store_id
            {LIVE_STORES_JOIN}
            WHERE pr.product_id IN :ids AND pr.price >= 0.1 AND {LIVE_STORES_WHERE}
            GROUP BY item, s.chain_id
            """
        ).bindparams(bindparam("ids", expanding=True)),
        params,
    ).mappings().all()
    found: dict[Hashable, dict] = {}
    for r in rows:
        item = found.setdefault(key_of[r["item"]], {"chains": [], "branches": 0})
        item["chains"].append(float(r["price"]))
        item["branches"] += int(r["branches"])
    return {k: {"price": lowest_price(v["chains"]), "branches": v["branches"]} for k, v in found.items()}


def product_prices(db: Session, ids: list[int]) -> dict[int, float]:
    """{product id: lowest price in the country}; ids nobody sells are left out."""
    ids = list(dict.fromkeys(ids))
    if any(_cache.get(pid) is None for pid in ids):
        # The shelves are the same for everyone: one visitor reads, the rest wait.
        with _lock:
            missing = [pid for pid in ids if _cache.get(pid) is None]
            if missing:
                found = nationwide(db, {pid: [pid] for pid in missing})
                for pid in missing:
                    _cache.set(pid, found[pid]["price"] if pid in found else False)
    return {pid: price for pid in ids if (price := _cache.get(pid))}


def clear_cache() -> None:
    _cache.clear()

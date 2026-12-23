"""A ready basket, priced: what the comparison does, shown before anyone asks.

Ten everyday products in the city with the most branches. The numbers come from
the same comparison a shopper gets, over branches that sell all ten.
"""
from __future__ import annotations

import threading
from types import SimpleNamespace

from sqlalchemy import bindparam, text
from sqlalchemy.orm import Session

from . import comparison
from .cache import TTLCache

CITY = "תל אביב"
BARCODES = (
    "7290004131074",  # חלב תנובה 3%
    "7290018500361",  # לחם אחיד פרוס
    "7290011194246",  # קוטג׳ 5%
    "7290102394821",  # גבינה צהובה נעם
    "7290005201882",  # קפה שחור
    "7290000211442",  # אורז פרסי
    "7290000060781",  # פסטה
    "7290000144474",  # שמן קנולה
    "7290104508943",  # במבה
    "7290111347115",  # נייר טואלט
)
MIN_PRODUCTS = 6         # fewer than this is no basket
MIN_BRANCHES = 5         # fewer than this is no comparison

_cache = TTLCache(maxsize=1, ttl=3_600)
_lock = threading.Lock()


def example_basket(db: Session) -> dict | None:
    """The products, the cheapest branch and the dearest total, or None when the
    data cannot support the claim."""
    found = _cache.get("it")
    if found is None:
        with _lock:
            found = _cache.get("it")
            if found is None:
                found = _build(db)
                if found:
                    _cache.set("it", found)
    return found


def _build(db: Session) -> dict | None:
    rows = db.execute(
        text(
            """
            SELECT id, barcode, name, manufacturer, unit_qty, unit_of_measure,
                   quantity, is_weighted, availability
            FROM products WHERE barcode IN :barcodes AND availability > 0
            """
        ).bindparams(bindparam("barcodes", expanding=True)),
        {"barcodes": list(BARCODES)},
    ).mappings().all()
    products = sorted((dict(r) for r in rows), key=lambda r: BARCODES.index(r["barcode"]))
    if len(products) < MIN_PRODUCTS:
        return None
    items = [SimpleNamespace(product_id=p["id"], quantity=1) for p in products]
    result = comparison.compare_basket(db, CITY, items, limit=None)
    complete = [s for s in result["stores"] if s["is_complete"]]
    if len(complete) < MIN_BRANCHES:
        return None
    best = min(complete, key=lambda s: s["total"])
    return {
        "city": CITY,
        "products": products,
        "branches": len(complete),
        "cheapest": {k: best[k] for k in ("store_id", "chain_id", "chain_name", "store_name", "total")},
        "dearest_total": max(s["total"] for s in complete),
    }

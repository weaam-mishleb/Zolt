"""Discovery carousels for the landing page."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from ..db import get_db
from ..services import categories

router = APIRouter(prefix="/discovery", tags=["discovery"])


@router.get("", summary="Product carousels grouped into the eight macro-categories")
def get_discovery(
    per_category: int = Query(12, ge=1, le=50, description="Products per carousel"),
    db: Session = Depends(get_db),
):
    """Eight shelves, each holding its most widely-stocked products.

    Ranked by `availability` — how many branches carry the item — because that is
    the closest thing we have to "a shopper would recognise this", and discovery is
    a shop window rather than a catalogue.

    A category with nothing in it is omitted, not returned empty: an empty shelf on
    a landing page reads as a loading failure.
    """
    return {"categories": categories.discovery(db, per_category=per_category)}


@router.get("/{slug}", summary="One category, expanded")
def get_category(
    slug: str,
    limit: int = Query(50, ge=1, le=50, description="Products to return"),
    db: Session = Depends(get_db),
):
    """The full shelf for one category — what "הצג הכל" fetches.

    Separate from the eight-carousel call so expanding one shelf does not re-fetch
    the other seven, and capped at 50 because past that a horizontal shelf stops
    being browsable and the answer is search, not a longer list.
    """
    if slug not in categories.CATEGORY_NAMES:
        raise HTTPException(status_code=404, detail="Unknown category")
    shelves = categories.discovery(db, per_category=limit)
    match = next((c for c in shelves if c["slug"] == slug), None)
    return match or {"slug": slug, "title": categories.CATEGORY_NAMES[slug], "products": []}

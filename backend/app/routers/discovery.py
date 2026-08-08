"""Discovery carousels for the landing page."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ..db import get_db
from ..services import categories

router = APIRouter(prefix="/discovery", tags=["discovery"])


@router.get("", summary="Product carousels grouped into the eight macro-categories")
def get_discovery(
    per_category: int = Query(12, ge=1, le=30, description="Products per carousel"),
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

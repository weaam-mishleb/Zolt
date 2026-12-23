"""Discovery carousels for the landing page."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from ..db import get_db
from ..services import categories, example
from ..services.cache import TTLCache

router = APIRouter(prefix="/discovery", tags=["discovery"])

# Every visitor gets the same shelves, so the encoded reply is kept too: turning
# a hundred products into JSON was most of what a home page visit cost.
_reply_cache = TTLCache(maxsize=50, ttl=60)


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
    body = _reply_cache.get(per_category)
    if body is None:
        shelves = categories.discovery(db, per_category=per_category)
        body = JSONResponse(jsonable_encoder({"categories": shelves})).body
        if not shelves:          # the catalogue is mid-load; nobody should keep this
            return Response(body, media_type="application/json")
        _reply_cache.set(per_category, body)
    return Response(
        body, media_type="application/json", headers={"Cache-Control": "public, max-age=300"}
    )


@router.get("/example", summary="A ready basket and what it costs, cheapest to dearest branch")
def get_example(response: Response, db: Session = Depends(get_db)) -> dict | None:
    """Ten everyday products compared in one city; null when there is not enough
    data today to compare them honestly."""
    found = example.example_basket(db)
    if found:
        response.headers["Cache-Control"] = "public, max-age=600"
    return found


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

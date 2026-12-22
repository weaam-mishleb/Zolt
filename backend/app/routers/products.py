"""Product search / autocomplete endpoints."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from sqlalchemy.orm import Session

from ..db import get_db
from ..schemas import ProductFamily, ProductOut
from ..services import family, search

router = APIRouter(prefix="/products", tags=["products"])


@router.get("/search", response_model=list[ProductOut], summary="Search products (autocomplete)")
def search_products(
    q: str = Query(..., min_length=1, description="Free-text query (Hebrew product name)"),
    limit: int = Query(10, ge=1, le=50, description="Max results"),
    db: Session = Depends(get_db),
):
    """Text search over product names, suitable for autocomplete.

    Uses MySQL FULLTEXT (prefix, boolean mode) with a LIKE substring fallback.
    """
    return search.search_products(db, q=q, limit=limit)


@router.get("/{product_id}/family", response_model=ProductFamily, summary="Other flavors, and similar products")
def product_family(
    product_id: int = Path(..., ge=1),
    city: str | None = Query(None, max_length=100, description="Adds each product's cheapest price in this city"),
    db: Session = Depends(get_db),
):
    """The same product in its other flavors and sizes, then its rivals."""
    found = family.find_family(db, product_id, city or None)
    if found is None:
        raise HTTPException(status_code=404, detail="המוצר לא נמצא")
    return found

"""Basket comparison + summary endpoints."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from ..db import get_db
from ..schemas import (
    BasketAtStoreRequest,
    BasketCompareRequest,
    BasketCompareResponse,
    BasketSummaryRequest,
    BasketSubstitutesRequest,
    BasketSummaryResponse,
    SubstituteSuggestion,
)
from ..services import chains, comparison, substitutes

router = APIRouter(prefix="/basket", tags=["basket"])

_MAX_BASKET_ITEMS = 50  # SRS constraint: basket capped at 50 lines


def _validate_items(items, *, allow_empty: bool = False) -> None:
    """Shared explicit input validation → HTTP 400 with a clear message."""
    if not items and not allow_empty:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Basket cannot be empty"
        )
    if len(items) > _MAX_BASKET_ITEMS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Basket is limited to {_MAX_BASKET_ITEMS} items",
        )
    if any(it.quantity <= 0 for it in items):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Quantity must be a positive number",
        )


@router.post("/compare", response_model=BasketCompareResponse, summary="Compare a basket across every branch in a city")
def compare(req: BasketCompareRequest, db: Session = Depends(get_db)):
    """Σ(price × quantity) per branch in the requested city, ranked ascending.

    Complete stores (carry every item) compete for the win; incomplete stores
    are returned with their missing items marked but without a rank.
    """
    _validate_items(req.items)
    return comparison.compare_basket(db, req.city, req.items, exact_only=req.exact_only)


@router.post(
    "/summary",
    response_model=BasketSummaryResponse,
    summary="Basket summary: estimated average cost + per-chain coverage (FR-3.6)",
)
def summary(req: BasketSummaryRequest, db: Session = Depends(get_db)):
    """Lightweight sidebar summary — no city needed: estimated cost (average
    price across all branches, × quantity) and how many of the basket items
    each chain carries. An empty basket yields an empty summary, not an error."""
    _validate_items(req.items, allow_empty=True)
    return comparison.basket_summary(db, req.items)


@router.post(
    "/substitutes",
    response_model=list[SubstituteSuggestion],
    summary="Cheaper equivalents of basket items in a city (per liter / kg / unit)",
)
def basket_substitutes(req: BasketSubstitutesRequest, db: Session = Depends(get_db)):
    """For each basket item, at most one equivalent product that is at least 15%
    cheaper per unit. Items with no such product are simply absent from the
    list. Validated like /compare: an empty basket is a 400, not an empty answer.

    With `store_id` (send the comparison's winner) both products are priced at
    that branch and only products it sells are offered, so a swap keeps the
    basket buyable there. Without it, prices are the cheapest in the city."""
    _validate_items(req.items)
    return substitutes.find_substitutes(
        db, req.city, [it.product_id for it in req.items], store_id=req.store_id
    )


@router.post(
    "/store",
    response_model=BasketCompareResponse,
    summary="Price a basket at one branch",
)
def basket_at_store(req: BasketAtStoreRequest, db: Session = Depends(get_db)):
    """The same matching and promotions as /compare, for one chosen branch.

    `stores` holds that branch with a line per item (missing ones marked), or is
    empty when the branch sells none of them. 404 for an unknown or retired
    branch."""
    _validate_items(req.items)
    store = chains.get_store(db, req.store_id)
    if store is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Branch not found")
    return comparison.compare_basket(
        db, store["city"] or "", req.items, store_id=req.store_id, exact_only=req.exact_only
    )

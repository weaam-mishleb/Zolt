"""Store listing endpoints (filter by city)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from ..db import get_db
from ..schemas import BranchOut, ChainOut, StoreOut, StoreProductOut
from ..services import chains, search

router = APIRouter(prefix="/stores", tags=["stores"])


@router.get("", response_model=list[StoreOut], summary="List stores (filter by city)")
def list_stores(
    city: str | None = Query(None, description="Filter by city (partial match)"),
    chain: str | None = Query(None, description="Filter by chain name or chain id"),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    return search.list_stores(db, city=city, chain=chain, limit=limit, offset=offset)


@router.get("/cities", response_model=list[str], summary="Distinct cities with stores")
def list_cities(db: Session = Depends(get_db)):
    return search.list_cities(db)


@router.get("/chains", response_model=list[ChainOut], summary="Every chain with live branches")
def list_chains(db: Session = Depends(get_db)):
    """Largest first. Chain ids that share a name are listed once."""
    return chains.list_chains(db)


@router.get(
    "/chains/{chain_id}/branches",
    response_model=list[BranchOut],
    summary="A chain's live branches, ordered by city",
)
def chain_branches(chain_id: str, db: Session = Depends(get_db)):
    branches = chains.chain_branches(db, chain_id)
    if not branches:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Chain not found")
    return branches


@router.get("/{store_id}", response_model=BranchOut, summary="One live branch")
def get_store(store_id: int, db: Session = Depends(get_db)):
    store = chains.get_store(db, store_id)
    if store is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Branch not found")
    return store


@router.get(
    "/{store_id}/products",
    response_model=list[StoreProductOut],
    summary="Search what one branch sells, with its prices",
)
def search_store_products(
    store_id: int,
    q: str = Query(..., min_length=1, description="Name, manufacturer or barcode"),
    limit: int = Query(20, ge=1, le=50),
    db: Session = Depends(get_db),
):
    return chains.search_in_store(db, store_id, q, limit)

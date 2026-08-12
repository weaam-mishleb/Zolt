"""Saved carts: name a basket, list them, load one back, delete one.

Every route is scoped to the caller's own user id, taken from the JWT and never
from the request body or path. `/carts/{id}` reads as if the id identified the
resource on its own; the WHERE clause on each statement carries `user_id` too,
so guessing a neighbour's cart id returns 404 rather than their shopping list.
"""
from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, Path, status
from sqlalchemy import bindparam, text
from sqlalchemy.orm import Session

from ..db import get_db
from ..schemas import (
    ProductOut,
    SavedCartDetail,
    SavedCartItem,
    SavedCartSummary,
    SaveCartRequest,
)
from ..security import get_current_user_id

router = APIRouter(prefix="/carts", tags=["carts"])

# One shopper's carts. A person with hundreds of saved lists is not a use case,
# it is a script filling the table.
MAX_CARTS_PER_USER = 50


@router.get("", response_model=list[SavedCartSummary], summary="My saved carts")
def list_carts(user_id: int = Depends(get_current_user_id), db: Session = Depends(get_db)):
    rows = db.execute(
        text(
            # JSON_LENGTH beats fetching the blob and counting in Python: the
            # list view never needs the items themselves, only how many.
            "SELECT id, cart_name, JSON_LENGTH(cart_data) AS item_count, updated_at "
            "FROM saved_carts WHERE user_id = :uid "
            "ORDER BY updated_at DESC"
        ),
        {"uid": user_id},
    ).mappings().all()
    return [SavedCartSummary(**r) for r in rows]


@router.post(
    "",
    response_model=SavedCartSummary,
    status_code=status.HTTP_201_CREATED,
    summary="Save the current basket under a name",
)
def save_cart(
    body: SaveCartRequest,
    user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    name = body.cart_name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="שם הסל לא יכול להיות ריק")

    # Only the fields the shape promises, so a client cannot smuggle extra keys
    # into a JSON column that later code will read back and trust.
    payload = json.dumps(
        [{"product_id": i.product_id, "quantity": i.quantity} for i in body.items],
        ensure_ascii=False,
    )

    existing = db.execute(
        text("SELECT id FROM saved_carts WHERE user_id = :uid AND cart_name = :name"),
        {"uid": user_id, "name": name},
    ).scalar()

    if existing is None:
        count = db.execute(
            text("SELECT COUNT(*) FROM saved_carts WHERE user_id = :uid"), {"uid": user_id}
        ).scalar()
        if count >= MAX_CARTS_PER_USER:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"הגעתם למקסימום {MAX_CARTS_PER_USER} סלים שמורים",
            )

    # Upsert on (user_id, cart_name) — the UNIQUE key the schema defines.
    # Saving "קניות לשבת" again is the shopper updating one list they keep,
    # not asking for a second list with the same name.
    db.execute(
        text(
            "INSERT INTO saved_carts (user_id, cart_name, cart_data) "
            "VALUES (:uid, :name, :data) "
            "ON DUPLICATE KEY UPDATE cart_data = VALUES(cart_data)"
        ),
        {"uid": user_id, "name": name, "data": payload},
    )
    db.commit()

    row = db.execute(
        text(
            "SELECT id, cart_name, JSON_LENGTH(cart_data) AS item_count, updated_at "
            "FROM saved_carts WHERE user_id = :uid AND cart_name = :name"
        ),
        {"uid": user_id, "name": name},
    ).mappings().first()
    return SavedCartSummary(**row)


@router.get("/{cart_id}", response_model=SavedCartDetail, summary="Load one cart")
def load_cart(
    cart_id: int = Path(..., ge=1),
    user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    row = db.execute(
        text(
            "SELECT id, cart_name, cart_data, updated_at "
            "FROM saved_carts WHERE id = :id AND user_id = :uid"
        ),
        {"id": cart_id, "uid": user_id},
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="הסל לא נמצא")

    # MySQL's JSON type comes back as a str through PyMySQL, but a driver that
    # pre-parses it would hand us a list. Accept both rather than assume.
    stored = row["cart_data"]
    entries = json.loads(stored) if isinstance(stored, (str, bytes)) else (stored or [])

    quantities = {int(e["product_id"]): float(e["quantity"]) for e in entries}
    items: list[SavedCartItem] = []

    if quantities:
        products = db.execute(
            text(
                "SELECT id, barcode, name, manufacturer, unit_qty, unit_of_measure, "
                "       quantity, is_weighted, availability "
                "FROM products "
                # The same availability rule the rest of the catalogue follows:
                # a product no branch stocks cannot be compared, so reloading
                # one into the basket would only produce a row missing
                # everywhere. Delisted items are dropped from the load, which
                # is why item_count can exceed len(items).
                "WHERE id IN :ids AND availability > 0"
            ).bindparams(bindparam("ids", expanding=True)),
            {"ids": list(quantities)},
        ).mappings().all()

        by_id = {p["id"]: p for p in products}
        # Preserve the order the cart was saved in — dict order follows the
        # JSON array, and a basket that reshuffles itself on load looks broken.
        for pid, qty in quantities.items():
            product = by_id.get(pid)
            if product:
                items.append(SavedCartItem(product=ProductOut(**product), quantity=qty))

    return SavedCartDetail(
        id=row["id"],
        cart_name=row["cart_name"],
        item_count=len(entries),
        updated_at=row["updated_at"],
        items=items,
    )


@router.delete(
    "/{cart_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a saved cart"
)
def delete_cart(
    cart_id: int = Path(..., ge=1),
    user_id: int = Depends(get_current_user_id),
    db: Session = Depends(get_db),
):
    result = db.execute(
        text("DELETE FROM saved_carts WHERE id = :id AND user_id = :uid"),
        {"id": cart_id, "uid": user_id},
    )
    db.commit()
    if result.rowcount == 0:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="הסל לא נמצא")

"""Pydantic request/response models for the public API."""
from __future__ import annotations

import re
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ProductOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    barcode: str
    name: str
    manufacturer: str | None = None
    unit_qty: str | None = None
    unit_of_measure: str | None = None
    quantity: float | None = None        # package size, e.g. 55 (גרם)
    is_weighted: bool | None = None      # sold by weight (butcher/produce counter)
    availability: int | None = None      # branches carrying it (search ranking + UI)


class ProductFound(ProductOut):
    price: float | None = None           # lowest in the country


class FamilyProduct(ProductOut):
    flavor: str | None = None            # as printed: 'קרם נוגט'
    flavors: list[str] = []              # what to filter by: ['נוגט']
    price: float | None = None           # cheapest in the city, when one was given


class ProductFamily(BaseModel):
    product: FamilyProduct
    family: list[FamilyProduct]          # same line: its other flavors and sizes
    similar: list[FamilyProduct]         # same kind, other lines and brands


class StoreOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    chain_id: str
    chain_name: str
    sub_chain_id: str | None = None
    store_code: str
    store_name: str | None = None
    address: str | None = None
    city: str | None = None
    zip_code: str | None = None


class ChainOut(BaseModel):
    chain_id: str                 # key: the larger of the merged ids
    chain_ids: list[str]          # every chain id listed under this name
    chain_name: str
    store_count: int              # live branches
    city_count: int


class BranchOut(BaseModel):
    id: int
    chain_id: str
    chain_name: str
    store_name: str | None = None
    address: str | None = None
    city: str | None = None
    online: bool = False


class StoreProductOut(ProductOut):
    price: float                  # this branch's shelf price


# ── Basket comparison ────────────────────────────────────────────
class BasketItemIn(BaseModel):
    product_id: int
    # No gt=0 here — the basket endpoint validates manually and returns HTTP 400
    # with a clear message (instead of FastAPI's default 422).
    quantity: float = Field(1, description="Units of this product (weighted items may be fractional)")


class BasketCompareRequest(BaseModel):
    city: str = Field(..., min_length=1, description="City whose branches are compared")
    # min_length intentionally omitted — empty baskets are rejected in the router
    # with HTTP 400 "Basket cannot be empty".
    items: list[BasketItemIn] = Field(default_factory=list, description="Basket lines")
    exact_only: bool = Field(False, description="Only the very same barcode counts as the product")


class BasketSubstitutesRequest(BasketCompareRequest):
    store_id: int | None = Field(
        None,
        description="Price at this branch only (e.g. the comparison's winner); "
        "omit for the cheapest price anywhere in the city",
    )


class BasketAtStoreRequest(BaseModel):
    store_id: int = Field(..., description="The branch to price the basket at")
    items: list[BasketItemIn] = Field(default_factory=list, description="Basket lines")
    exact_only: bool = Field(False, description="Only the very same barcode counts as the product")


class BasketSummaryRequest(BaseModel):
    items: list[BasketItemIn] = Field(default_factory=list, description="Basket lines")


class BasketSummaryChain(BaseModel):
    chain_name: str
    items_covered: int                   # basket items this chain carries (same-name tier)


class BasketSummaryResponse(BaseModel):
    item_count: int
    priced_count: int = 0                 # items the estimate includes
    # Σ(avg price across branches × qty) — FR-3.6. Before promotions.
    estimated_total: float | None = None
    chains: list[BasketSummaryChain] = []


class ProductBrief(BaseModel):
    id: int
    name: str | None = None
    barcode: str | None = None
    # Not displayed as text — these feed ProductImage, which derives a tile's colour
    # from the manufacturer and its glyph from the unit/weight. Without them the
    # same product renders a different tile here than in search and the cart.
    manufacturer: str | None = None
    unit_of_measure: str | None = None
    is_weighted: bool | None = None


class SubstituteSuggestion(BaseModel):
    """A cheaper equivalent of one basket item in the chosen city.

    Prices are each product's cheapest price among the city's branches; unit
    prices are per `unit_label` (לליטר / לק״ג / ליחידה), so a 1-liter original
    and a 1.5-liter substitute compare fairly.
    """

    product_id: int                      # the basket item this replaces
    substitute: ProductBrief
    price: float                         # the substitute's package price
    unit_price: float                    # the substitute's price per unit_label
    original_price: float
    original_unit_price: float
    saving_pct: float                    # % cheaper per unit, e.g. 25.0
    unit_label: str                      # "לליטר" | "לק״ג" | "ליחידה"


class AppliedPromotion(BaseModel):
    """A promotion the engine actually applied — what the UI explains to the user."""

    id: int
    reward_kind: str                      # FIXED_PRICE | BUNDLE_PRICE | PCT_OFF | ...
    description: str | None = None        # feed text, display only
    savings: float | None = None          # ILS this promotion took off the basket
    min_qty: float | None = None
    discounted_price: float | None = None
    discount_rate: float | None = None
    discount_amount: float | None = None
    min_basket_amount: float | None = None


class AvailablePromotion(BaseModel):
    """A promotion that EXISTS on this line but has NOT been applied — almost
    always because the basket quantity has not reached `min_qty`.

    Separate from AppliedPromotion on purpose: that model carries `savings`, and
    there are no savings here yet. Reporting a number the shopper has not earned
    is exactly the kind of thing this response should not do.
    """

    id: int
    reward_kind: str
    description: str | None = None
    min_qty: float | None = None          # how many units unlock it
    discounted_price: float | None = None
    discount_rate: float | None = None
    discount_amount: float | None = None
    min_basket_amount: float | None = None
    units_needed: float | None = None     # min_qty − quantity already in the basket


class ListedPromotion(AvailablePromotion):
    """One entry of "every promotion on this product at this branch"."""

    # Who can use it: None = everyone, else "club" | "coupon" | "conditional".
    restriction: str | None = None
    applied: bool = False                 # already reflected in the line's price


class StoreItemPrice(BaseModel):
    product_id: int
    quantity: float
    unit_price: float | None = None  # None when the store does not carry the item
    line_total: float | None = None  # after promotions
    original_line_total: float | None = None  # before promotions (struck through in the UI)
    applied_promotion: AppliedPromotion | None = None
    # Set only when `applied_promotion` is None — the two are mutually exclusive,
    # so the UI never has to decide which of them to believe.
    available_promotion: AvailablePromotion | None = None
    # The offer that LOST. Set only alongside `applied_promotion`: a shopper who
    # knows the branch runs "3 ב-17" and sees us charge ₪5 a unit has no way to
    # tell we compared them — this is that receipt. Only ever an offer that is
    # genuinely not cheaper than what we charged.
    alternative_promotion: AvailablePromotion | None = None
    # Everything running on this product here, including offers the price above
    # deliberately ignores because not every shopper can use them.
    promotions: list[ListedPromotion] = []
    found: bool
    # What was priced: "exact" (the same barcode), "same_name" (the same name under
    # another barcode) or "similar" (`matched_name`). None when not found.
    match: str | None = None
    matched_name: str | None = None


class StoreComparison(BaseModel):
    store_id: int
    chain_id: str
    chain_name: str
    store_name: str | None = None
    address: str | None = None
    city: str | None = None
    total: float                         # FINAL price — after promotions; ranking uses this
    base_total: float | None = None      # before promotions
    total_savings: float | None = None   # base_total − total
    applied_promotions: list[AppliedPromotion] = []
    found_count: int
    missing_count: int
    missing_product_ids: list[int]
    is_complete: bool                    # carries every requested product
    rank: int | None = None              # 1 = cheapest complete store; None if incomplete
    prices_loaded_at: datetime | None = None  # when the chain's file was last read
    pct_above_cheapest: float | None = None  # % gap vs the cheapest complete basket (FR-4.2)
    items: list[StoreItemPrice]


class RankedBranch(BaseModel):
    """One branch of the full ranking, without its lines."""

    store_id: int
    chain_id: str
    chain_name: str
    store_name: str | None = None
    address: str | None = None
    city: str | None = None
    total: float
    missing_count: int
    is_complete: bool
    rank: int | None = None              # its true place among ALL complete branches
    pct_above_cheapest: float | None = None
    prices_loaded_at: datetime | None = None
    similar_count: int = 0               # lines priced by a similar product


class BasketCompareResponse(BaseModel):
    city: str
    requested_product_ids: list[int]
    products: list[ProductBrief]
    store_count: int                 # total branches found in the city
    complete_store_count: int
    shown_store_count: int = 0        # branches returned after the 10-branch cap
    winner_store_id: int | None = None
    message: str | None = None        # e.g. "No stores in this city" when empty
    promotions_applied: bool = False   # did any branch get a discount?
    ranking: list[RankedBranch] = []   # every branch: complete by price, then partial
    stores: list[StoreComparison]      # the branches shown in detail, a mix of chains


# ── Admin auth ───────────────────────────────────────────────────
class LoginRequest(BaseModel):
    username: str = Field(..., min_length=1)
    password: str = Field(..., min_length=1)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int  # seconds until expiry


# ── Shopper accounts ─────────────────────────────────────────────
# bcrypt hashes at most 72 BYTES and raises above that — it does not silently
# truncate. Bytes, not characters, is the part that bites here: Hebrew is two
# bytes per letter in UTF-8, so only 36 Hebrew characters fit, and a perfectly
# ordinary Hebrew passphrase ("סיסמה ארוכה מאוד עם הרבה מילים בעברית כאן",
# 41 chars / 75 bytes) would reach bcrypt and raise a 500. Validating here
# turns that into a clean 422 with a message the UI can show.
MAX_PASSWORD_BYTES = 72

# Deliberately NOT pydantic's EmailStr. That pulls in `email-validator`, and
# requirements.txt is pinned precisely because an unpinned resolve once shipped
# an untested stack to production; a new runtime dependency that fails to
# install takes the whole API down at boot, and this repo's deploy is not
# something a change like this can verify. This shape check rejects the input
# a signup form actually receives — blanks, spaces, a missing @ or TLD — and
# the only authority on whether an address exists is delivering to it anyway.
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s.]+(\.[^@\s.]+)+$")


class UserCredentials(BaseModel):
    email: str = Field(..., max_length=255)
    password: str = Field(..., min_length=8)

    @field_validator("email")
    @classmethod
    def normalise_email(cls, v: str) -> str:
        # Lowercased here so the stored value is canonical. The column's
        # utf8mb4_unicode_ci collation already makes the UNIQUE index
        # case-insensitive, so this keeps the data agreeing with the index
        # rather than being what enforces it.
        v = v.strip().lower()
        if not _EMAIL_RE.match(v):
            raise ValueError("כתובת אימייל לא תקינה")
        return v

    @field_validator("password")
    @classmethod
    def password_fits_bcrypt(cls, v: str) -> str:
        if len(v.encode("utf-8")) > MAX_PASSWORD_BYTES:
            raise ValueError(
                f"הסיסמה ארוכה מדי (מקסימום {MAX_PASSWORD_BYTES} בתים; "
                "אות בעברית תופסת שניים)"
            )
        return v


class RegisterRequest(UserCredentials):
    display_name: str | None = Field(None, max_length=120)


class OAuthLoginRequest(BaseModel):
    """The ID token the provider's JS SDK hands the browser."""

    id_token: str = Field(..., min_length=1)
    # Apple only ever reveals the name on the first authorisation, outside the
    # signed token, so for that provider it can only reach us this way.
    # Untrusted by definition — it is used solely as a display name on a
    # newly-created account, never to overwrite one, and never for identity.
    display_name: str | None = Field(None, max_length=120)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    display_name: str | None = None
    # Which sign-in methods this account can actually use, so the UI can say
    # "you signed up with Google" instead of failing a password login.
    has_password: bool = False
    providers: list[str] = []


# ── Saved carts ──────────────────────────────────────────────────
# The frontend already caps a basket at 50 distinct products; this is the
# server-side half of that rule, so a hand-rolled POST cannot store a
# multi-megabyte JSON blob under someone's account.
MAX_CART_ITEMS = 50


class SaveCartRequest(BaseModel):
    cart_name: str = Field(..., min_length=1, max_length=120)
    items: list[BasketItemIn] = Field(..., min_length=1, max_length=MAX_CART_ITEMS)


class SavedCartItem(BaseModel):
    """One line of a loaded cart: the product as it stands today, plus quantity."""

    product: ProductOut
    quantity: float


class SavedCartSummary(BaseModel):
    """A row in "my saved carts" — no product details, the list only needs a count."""

    id: int
    cart_name: str
    item_count: int
    updated_at: datetime


class SavedCartDetail(SavedCartSummary):
    """One cart, with its products hydrated.

    The basket in the browser holds whole product objects, so returning bare
    ids would force the client into a second round-trip to render anything.
    Hydrating here also silently drops products that have since left the
    catalogue, which is the only sane thing to do with a cart saved in March
    and loaded in August.
    """

    items: list[SavedCartItem] = []

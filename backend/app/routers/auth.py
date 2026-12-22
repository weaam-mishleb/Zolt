"""Shopper accounts: email/password registration and login, plus OAuth sign-in.

Mounted at /auth, not /api/auth: every existing router in this app is mounted
at its bare name (/products, /basket, /stores, /admin) and the frontend client
builds URLs from a single BASE with no prefix, so an /api segment here would be
the only one of its kind.

Distinct from the admin auth in routers/admin.py, which authenticates ONE
identity out of config. These are rows in `users`, and their tokens carry
role="user" so they cannot reach an admin endpoint.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import rate_limit
from ..config import settings
from ..db import get_db
from ..schemas import (
    OAuthLoginRequest,
    RegisterRequest,
    TokenResponse,
    UserCredentials,
    UserOut,
)
from ..security import (
    create_access_token,
    get_current_user_id,
    hash_password,
    password_stamp,
    verify_password,
)
from ..services import oauth

router = APIRouter(prefix="/auth", tags=["auth"])

# A real bcrypt hash of a value nobody can supply, used to spend the same ~100ms
# on a login for an address that does not exist as on one that does. Without it
# the response time answers "is this email registered?" to anyone who asks.
_DUMMY_HASH = hash_password("no-account-with-this-email")

_INVALID_CREDENTIALS = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    # One message for "no such user" AND "wrong password", on purpose.
    detail="אימייל או סיסמה שגויים",
)


def _issue(user_id: int, password_hash: str | None) -> TokenResponse:
    token = create_access_token(str(user_id), role="user", stamp=password_stamp(password_hash))
    return TokenResponse(access_token=token, expires_in=settings.jwt_expire_hours * 3600)


def _load_user(db: Session, user_id: int) -> UserOut:
    row = db.execute(
        text(
            "SELECT id, email, display_name, password_hash, google_sub, apple_sub "
            "FROM users WHERE id = :id"
        ),
        {"id": user_id},
    ).mappings().first()
    if not row:
        # The token verified but its subject is gone — the account was deleted
        # while a valid token was still in someone's browser.
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Account not found")
    return UserOut(
        id=row["id"],
        email=row["email"],
        display_name=row["display_name"],
        has_password=bool(row["password_hash"]),
        providers=[p for p, k in (("google", "google_sub"), ("apple", "apple_sub")) if row[k]],
    )


@router.post(
    "/register",
    response_model=TokenResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create an account → JWT",
)
def register(body: RegisterRequest, request: Request, db: Session = Depends(get_db)):
    rate_limit.register_by_ip.take(rate_limit.client_ip(request))
    password_hash = hash_password(body.password)
    try:
        result = db.execute(
            text(
                "INSERT INTO users (email, password_hash, display_name) "
                "VALUES (:email, :hash, :name)"
            ),
            {
                "email": body.email,  # already lowercased by the schema
                "hash": password_hash,
                "name": (body.display_name or "").strip() or None,
            },
        )
        db.commit()
    except IntegrityError:
        db.rollback()
        # This does tell an attacker the address is taken. Every registration
        # form that answers immediately has the same property; hiding it needs
        # a verify-by-email flow, which is a bigger feature than this one.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="כתובת האימייל כבר רשומה"
        )
    return _issue(result.lastrowid, password_hash)


@router.post("/login", response_model=TokenResponse, summary="Email + password → JWT")
def login(body: UserCredentials, request: Request, db: Session = Depends(get_db)):
    ip = rate_limit.client_ip(request)
    rate_limit.sign_in_by_ip.take(ip)
    rate_limit.sign_in_by_account.take(body.email)

    row = db.execute(
        text("SELECT id, password_hash FROM users WHERE email = :email"),
        {"email": body.email},
    ).mappings().first()

    # Hash against the dummy when there is no row, so both paths cost the same.
    stored = (row and row["password_hash"]) or _DUMMY_HASH
    ok = verify_password(body.password, stored)

    # `row and ok` — not `ok` alone: an OAuth-only account has a NULL hash, so
    # `stored` fell back to the dummy and a caller who happened to send the
    # dummy's plaintext would otherwise authenticate as them.
    if not row or not row["password_hash"] or not ok:
        raise _INVALID_CREDENTIALS
    rate_limit.sign_in_by_ip.give_back(ip)
    rate_limit.sign_in_by_account.give_back(body.email)
    return _issue(row["id"], row["password_hash"])


@router.post(
    "/oauth/{provider}",
    response_model=TokenResponse,
    summary="Google / Apple ID token → JWT",
)
def oauth_login(
    provider: str, body: OAuthLoginRequest, request: Request, db: Session = Depends(get_db)
):
    """Exchange a provider ID token for one of ours.

    Returns 501 until GOOGLE_CLIENT_ID / APPLE_CLIENT_ID are set — see
    services/oauth.py for why an unconfigured provider must refuse rather than
    wave the token through.
    """
    ip = rate_limit.client_ip(request)
    rate_limit.provider_sign_in_by_ip.take(ip)
    try:
        identity = oauth.verify(provider, body.id_token)
    except oauth.ProviderNotConfigured:
        raise HTTPException(
            status_code=status.HTTP_501_NOT_IMPLEMENTED,
            detail=f"התחברות עם {provider} עדיין לא זמינה",
        )
    except oauth.ProviderVerificationBroken:
        # 503, not 401. The token may well be perfectly good — we could not
        # check it. Returning "Invalid token" here is what made a missing
        # dependency look like a Google Cloud misconfiguration for a whole
        # debugging session. The cause is already in the server log.
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="שירות ההתחברות אינו זמין כרגע",
        )
    except oauth.InvalidProviderToken:
        # Deliberately unspecific to the client — which claim failed is not
        # something an unauthenticated caller should be told. The log has it.
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token")

    rate_limit.provider_sign_in_by_ip.give_back(ip)
    column = f"{identity.provider}_sub"

    # 1. Seen this provider account before.
    row = db.execute(
        text(f"SELECT id, password_hash FROM users WHERE {column} = :sub"),
        {"sub": identity.subject},
    ).mappings().first()
    if row:
        return _issue(row["id"], row["password_hash"])

    # 2. Same person, different door: they registered with a password and are
    #    now using the provider. Link it to the existing account rather than
    #    creating a second one that would have its own, empty, saved carts.
    #
    #    The password goes. Registration never checks that the address belongs to
    #    whoever typed it, so that password may be a stranger's, set in advance to
    #    share the account once its owner arrives. The provider is the first real
    #    proof of ownership. Removing it also ends that stranger's open sessions.
    if identity.email:
        row = db.execute(
            text("SELECT id FROM users WHERE email = :email"), {"email": identity.email}
        ).mappings().first()
        if row:
            db.execute(
                text(f"UPDATE users SET {column} = :sub, password_hash = NULL WHERE id = :id"),
                {"sub": identity.subject, "id": row["id"]},
            )
            db.commit()
            return _issue(row["id"], None)

    # 3. New account. Apple with Hide My Email can leave us no address at all,
    #    and `email` is NOT NULL, so fall back to the provider's own relay-style
    #    placeholder — unique per subject, and never collides with a real one.
    email = identity.email or f"{identity.subject}@{identity.provider}.oauth.local"
    # Prefer the name inside the signed token; fall back to the one the client
    # sent. That fallback exists for Apple, which puts the name outside the
    # token and only on the first authorisation — so this is the one chance to
    # record it. Used on INSERT only: an unsigned value must never be able to
    # rewrite an existing account's name.
    display_name = identity.display_name or (body.display_name or "").strip() or None
    result = db.execute(
        text(
            f"INSERT INTO users (email, display_name, {column}) "
            "VALUES (:email, :name, :sub)"
        ),
        {"email": email, "name": display_name, "sub": identity.subject},
    )
    db.commit()
    return _issue(result.lastrowid, None)


@router.get("/me", response_model=UserOut, summary="The signed-in shopper")
def me(user_id: int = Depends(get_current_user_id), db: Session = Depends(get_db)):
    return _load_user(db, user_id)


@router.delete(
    "/me", status_code=status.HTTP_204_NO_CONTENT, summary="Delete my account and everything in it"
)
def delete_me(user_id: int = Depends(get_current_user_id), db: Session = Depends(get_db)):
    """Permanent: the account and its saved carts go in one transaction.

    The schema would cascade to the carts, but a promise made to the shopper
    should not depend on foreign keys being enforced. Every open session ends
    too, because a token whose account is gone is refused.
    """
    db.execute(text("DELETE FROM saved_carts WHERE user_id = :id"), {"id": user_id})
    db.execute(text("DELETE FROM users WHERE id = :id"), {"id": user_id})
    db.commit()

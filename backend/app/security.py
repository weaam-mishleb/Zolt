"""Password hashing (bcrypt) and JWT issuing/verification for admin auth."""
from __future__ import annotations

import hashlib
import hmac
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import text
from sqlalchemy.orm import Session

from .config import settings
from .db import get_db

_ALGORITHM = "HS256"
_bearer = HTTPBearer(auto_error=True)


def hash_password(plain: str) -> str:
    """bcrypt hash (for seeding ADMIN_PASSWORD_HASH)."""
    return bcrypt.hashpw(plain.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    if not hashed:
        return False
    try:
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))
    except (ValueError, TypeError):
        return False


def password_stamp(password_hash: str | None) -> str:
    """Short fingerprint of an account's current password, carried in its tokens.

    When the password changes or is removed the stamp no longer matches, so every
    token issued before that stops working without keeping a list of sessions.
    """
    key = settings.jwt_secret.encode("utf-8")
    return hmac.new(key, (password_hash or "").encode("utf-8"), hashlib.sha256).hexdigest()[:16]


def create_access_token(subject: str, role: str = "admin", stamp: str | None = None) -> str:
    """Signed JWT for `subject`.

    `role` defaults to "admin" because that was the only caller when this was
    written and the admin router still relies on it. Shopper logins pass
    role="user": both roles are signed with the same secret, so the ONLY thing
    keeping a shopper out of /admin is this claim being checked on the way in —
    see get_current_admin, which rejects anything that is not "admin".
    """
    now = datetime.now(timezone.utc)
    payload = {
        "sub": subject,
        "role": role,
        "iat": now,
        "exp": now + timedelta(hours=settings.jwt_expire_hours),
    }
    if stamp is not None:
        payload["pwd"] = stamp
    return jwt.encode(payload, settings.jwt_secret, algorithm=_ALGORITHM)


def get_current_admin(creds: HTTPAuthorizationCredentials = Depends(_bearer)) -> str:
    """FastAPI dependency: require a valid, non-expired admin JWT (Bearer)."""
    try:
        payload = jwt.decode(creds.credentials, settings.jwt_secret, algorithms=[_ALGORITHM])
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token expired")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token")

    if payload.get("role") != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized")
    return payload.get("sub", "")


def _decode(token: str) -> dict:
    try:
        return jwt.decode(token, settings.jwt_secret, algorithms=[_ALGORITHM])
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token expired")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token")


def get_current_user_id(
    creds: HTTPAuthorizationCredentials = Depends(_bearer), db: Session = Depends(get_db)
) -> int:
    """FastAPI dependency: require a valid shopper JWT, return the user id.

    Deliberately rejects an admin token instead of treating it as a superset.
    The admin identity is a username from config, not a `users` row, so an
    admin token's `sub` would not resolve to a user id — accepting it here
    would mean saved-cart queries running against an id that does not exist,
    or worse, one that coincidentally does.
    """
    payload = _decode(creds.credentials)
    if payload.get("role") != "user":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized")
    try:
        user_id = int(payload.get("sub", ""))
    except (TypeError, ValueError):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token")

    row = db.execute(
        text("SELECT password_hash FROM users WHERE id = :id"), {"id": user_id}
    ).first()
    # No row: the account was deleted. Another stamp: its password has changed since.
    if row is None or not hmac.compare_digest(
        str(payload.get("pwd", "")).encode("utf-8"), password_stamp(row[0]).encode("utf-8")
    ):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token expired")
    return user_id


if __name__ == "__main__":  # `python -m backend.app.security <password>` → print a hash
    import sys

    pw = sys.argv[1] if len(sys.argv) > 1 else "admin"
    print(hash_password(pw))

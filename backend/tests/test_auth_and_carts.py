"""Auth and saved-cart tests (no DB required).

Every request here is answered before any SQL runs — either by Pydantic
validation, by the JWT dependency, or by the unconfigured-OAuth guard — so
these stay DB-free like the rest of the unit suite. The paths that DO touch the
database (register, upsert, per-user isolation) were exercised against a live
database by hand; putting them in the suite would mean every `pytest` run
writing user rows into whatever database DATABASE_URL happens to point at.
"""
from __future__ import annotations

import os

os.environ.setdefault("SCHEDULER_ENABLED", "false")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from backend.app.main import app  # noqa: E402
from backend.app.security import create_access_token  # noqa: E402

client = TestClient(app)

USER_TOKEN = {"Authorization": "Bearer " + create_access_token("1", role="user")}
ADMIN_TOKEN = {"Authorization": "Bearer " + create_access_token("admin", role="admin")}


# ── Password / email validation ──────────────────────────────────
def test_password_over_72_bytes_is_rejected_not_a_500():
    """bcrypt RAISES above 72 bytes rather than truncating.

    Bytes, not characters, is what bites: Hebrew is two bytes a letter, so this
    41-character passphrase is 75 bytes and would reach bcrypt and 500.
    """
    long_hebrew = "סיסמה ארוכה מאוד עם הרבה מילים בעברית כאן"
    assert len(long_hebrew.encode("utf-8")) > 72

    r = client.post("/auth/register", json={"email": "a@b.com", "password": long_hebrew})
    assert r.status_code == 422


def test_password_of_exactly_72_bytes_is_accepted_by_validation():
    """The boundary itself must pass — 72 is the limit, not the first failure."""
    from backend.app.schemas import RegisterRequest

    pw = "a" * 72
    assert len(RegisterRequest(email="a@b.com", password=pw).password) == 72


def test_short_password_is_rejected():
    r = client.post("/auth/register", json={"email": "a@b.com", "password": "short"})
    assert r.status_code == 422


@pytest.mark.parametrize("email", ["notanemail", "no@tld", "two words@x.com", "", "@x.com"])
def test_malformed_emails_are_rejected(email):
    r = client.post("/auth/register", json={"email": email, "password": "hunter2hunter2"})
    assert r.status_code == 422


def test_email_is_lowercased_and_trimmed():
    """The stored value must be canonical, so the same person is one row."""
    from backend.app.schemas import RegisterRequest

    assert RegisterRequest(email="  Weaam@Example.COM  ", password="hunter2hunter2").email == (
        "weaam@example.com"
    )


# ── Token role separation ────────────────────────────────────────
# One secret signs both kinds of token, so the role claim is the only thing
# keeping them apart. Both directions are asserted.
def test_admin_token_cannot_read_saved_carts():
    assert client.get("/carts", headers=ADMIN_TOKEN).status_code == 403


def test_admin_token_is_not_a_shopper():
    assert client.get("/auth/me", headers=ADMIN_TOKEN).status_code == 403


def test_user_token_cannot_reach_admin():
    assert client.get("/admin/me", headers=USER_TOKEN).status_code == 403
    assert client.get("/admin/scheduler", headers=USER_TOKEN).status_code == 403


@pytest.mark.parametrize("path", ["/carts", "/auth/me"])
def test_protected_routes_require_a_token(path):
    assert client.get(path).status_code == 401


def test_garbage_token_is_rejected():
    bad = {"Authorization": "Bearer not.a.real.jwt"}
    assert client.get("/carts", headers=bad).status_code == 401


def test_token_signed_with_another_secret_is_rejected():
    """Guards against ever trusting an unverified token."""
    import jwt

    forged = jwt.encode({"sub": "1", "role": "user"}, "not-our-secret", algorithm="HS256")
    r = client.get("/carts", headers={"Authorization": f"Bearer {forged}"})
    assert r.status_code == 401


# ── OAuth fails closed ───────────────────────────────────────────
@pytest.mark.parametrize("provider", ["google", "apple"])
def test_oauth_returns_501_while_unconfigured(provider):
    """With no client ID there is nothing to pin `aud` to.

    A valid-looking Google token proves only that SOME Google app issued it, so
    accepting one here would let anyone sign in as anyone. Unconfigured must
    refuse, never wave it through.
    """
    r = client.post(f"/auth/oauth/{provider}", json={"id_token": "ey.not.real"})
    assert r.status_code == 501


def test_unknown_oauth_provider_is_rejected():
    r = client.post("/auth/oauth/facebook", json={"id_token": "x"})
    assert r.status_code == 401


# ── Saved-cart request validation ────────────────────────────────
def _items(n: int):
    return [{"product_id": i + 1, "quantity": 1} for i in range(n)]


def test_saving_more_than_50_items_is_rejected():
    """Server-side half of the 50-product basket cap the UI enforces."""
    r = client.post(
        "/carts", json={"cart_name": "גדול מדי", "items": _items(51)}, headers=USER_TOKEN
    )
    assert r.status_code == 422


def test_saving_an_empty_cart_is_rejected():
    r = client.post("/carts", json={"cart_name": "ריק", "items": []}, headers=USER_TOKEN)
    assert r.status_code == 422


def test_cart_name_is_required():
    r = client.post("/carts", json={"cart_name": "", "items": _items(1)}, headers=USER_TOKEN)
    assert r.status_code == 422


def test_cart_name_length_is_capped():
    r = client.post(
        "/carts", json={"cart_name": "x" * 121, "items": _items(1)}, headers=USER_TOKEN
    )
    assert r.status_code == 422

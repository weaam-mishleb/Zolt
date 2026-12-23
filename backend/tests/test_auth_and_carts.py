"""Auth and saved-cart tests.

Accounts live in an in-memory SQLite table created per test, never in whatever
database DATABASE_URL happens to point at. The cart SQL is MySQL-only, so cart
requests here are the ones answered before it runs.
"""
from __future__ import annotations

import os

os.environ.setdefault("SCHEDULER_ENABLED", "false")

import bcrypt  # noqa: E402
import jwt as jwt_lib  # noqa: E402
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from backend.app import rate_limit  # noqa: E402
from backend.app.db import get_db  # noqa: E402
from backend.app.main import app  # noqa: E402
from backend.app.routers import auth as auth_router  # noqa: E402
from backend.app.security import create_access_token, hash_password, password_stamp  # noqa: E402

client = TestClient(app)

USER_TOKEN = {"Authorization": "Bearer " + create_access_token(
    "1", role="user", stamp=password_stamp(None))}
ADMIN_TOKEN = {"Authorization": "Bearer " + create_access_token("admin", role="admin")}


@pytest.fixture(autouse=True)
def accounts(monkeypatch):
    """A fresh users table holding account 1, and no attempts counted yet."""
    # Cheapest bcrypt cost: these tests hash about a hundred passwords.
    cheap = bcrypt.gensalt
    monkeypatch.setattr(bcrypt, "gensalt", lambda: cheap(rounds=4))
    monkeypatch.setattr(auth_router, "_DUMMY_HASH", hash_password("no-such-account"))
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    with engine.begin() as conn:
        conn.execute(text(
            "CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT, email TEXT UNIQUE NOT NULL,"
            " password_hash TEXT, display_name TEXT, google_sub TEXT, apple_sub TEXT)"
        ))
        conn.execute(text("INSERT INTO users (email) VALUES ('first@example.com')"))
    make = sessionmaker(bind=engine)

    def _db():
        with make() as session:
            yield session

    for limiter in rate_limit.ALL:
        limiter.reset()
    app.dependency_overrides[get_db] = _db
    yield engine
    app.dependency_overrides.pop(get_db, None)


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


# ── OAuth signature verification, end to end ─────────────────────
# These sign a real RS256 token with a throwaway key and feed it through the
# whole verifier with the JWKS lookup stubbed. No network.
#
# The absence of exactly this test is why provider sign-in shipped broken:
# PyJWT ships HMAC only, so RS256 raised "requires 'cryptography'" on every
# call, and the verifier flattened that into 401 "Invalid token". Only the
# unconfigured (501) path had been exercised, which never reaches the crypto.
def _rsa_signed(claims, kid="test-key"):
    from cryptography.hazmat.primitives.asymmetric import rsa

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    token = jwt_lib.encode(claims, key, algorithm="RS256", headers={"kid": kid})
    return token, key.public_key()


def _google_claims(**overrides):
    import time

    now = int(time.time())
    claims = {
        "iss": "https://accounts.google.com",
        "sub": "1234567890",
        "aud": "test-client-id.apps.googleusercontent.com",
        "email": "Shopper@Example.COM",
        "email_verified": True,
        "name": "ועם",
        "iat": now,
        "exp": now + 3600,
    }
    claims.update(overrides)
    return claims


@pytest.fixture
def google_configured(monkeypatch):
    from backend.app.config import settings

    monkeypatch.setattr(
        settings, "google_client_id", "test-client-id.apps.googleusercontent.com"
    )


def _stub_jwks(monkeypatch, public_key):
    from backend.app.services import oauth

    class _Key:
        key = public_key

    monkeypatch.setattr(
        oauth._JWKS["google"], "get_signing_key_from_jwt", lambda _t: _Key()
    )


def test_rs256_is_actually_verifiable(google_configured, monkeypatch):
    """The regression test. Fails outright if `cryptography` is not installed."""
    from backend.app.services import oauth

    token, public_key = _rsa_signed(_google_claims())
    _stub_jwks(monkeypatch, public_key)

    identity = oauth.verify("google", token)
    assert identity.subject == "1234567890"
    assert identity.email == "shopper@example.com"  # lowercased for the users lookup
    assert identity.display_name == "ועם"


def test_token_for_another_client_id_is_refused(google_configured, monkeypatch):
    """`aud` pinning is the whole security of this flow.

    Google issues valid, correctly-signed ID tokens to every app; without this
    check anyone could mint one from their own project and sign in as any user.
    """
    from backend.app.services import oauth

    token, public_key = _rsa_signed(_google_claims(aud="someone-elses-app.apps.googleusercontent.com"))
    _stub_jwks(monkeypatch, public_key)

    with pytest.raises(oauth.InvalidProviderToken):
        oauth.verify("google", token)


def test_expired_token_is_refused(google_configured, monkeypatch):
    import time

    from backend.app.services import oauth

    now = int(time.time())
    token, public_key = _rsa_signed(_google_claims(iat=now - 7200, exp=now - 3600))
    _stub_jwks(monkeypatch, public_key)

    with pytest.raises(oauth.InvalidProviderToken):
        oauth.verify("google", token)


def test_token_from_a_different_issuer_is_refused(google_configured, monkeypatch):
    from backend.app.services import oauth

    token, public_key = _rsa_signed(_google_claims(iss="https://evil.example.com"))
    _stub_jwks(monkeypatch, public_key)

    with pytest.raises(oauth.InvalidProviderToken):
        oauth.verify("google", token)


def test_token_signed_by_the_wrong_key_is_refused(google_configured, monkeypatch):
    """A correctly-shaped token signed by a key that is not the provider's."""
    from cryptography.hazmat.primitives.asymmetric import rsa

    from backend.app.services import oauth

    token, _ = _rsa_signed(_google_claims())
    unrelated = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    _stub_jwks(monkeypatch, unrelated.public_key())

    with pytest.raises(oauth.InvalidProviderToken):
        oauth.verify("google", token)


def test_apple_id_tokens_are_rs256_not_es256(monkeypatch):
    """Apple signs ID tokens with RS256 — every key in its live JWKS is alg=RS256.

    ES256 is what YOU sign Apple's client secret with, in the server-side token
    exchange this app does not use. Conflating the two is an easy way to end up
    with an algorithm list that rejects every real Apple token.
    """
    import time

    from backend.app.config import settings
    from backend.app.services import oauth

    monkeypatch.setattr(settings, "apple_client_id", "com.zolt.web")
    now = int(time.time())
    token, public_key = _rsa_signed(
        {
            "iss": "https://appleid.apple.com",
            "sub": "apple-sub-1",
            "aud": "com.zolt.web",
            # Hide My Email gives a relay address, and Apple sends no name at all
            # inside the token — not on the first sign-in, not ever.
            "email": "relay@privaterelay.appleid.com",
            "email_verified": "true",
            "iat": now,
            "exp": now + 3600,
        }
    )

    class _Key:
        key = public_key

    monkeypatch.setattr(oauth._JWKS["apple"], "get_signing_key_from_jwt", lambda _t: _Key())

    identity = oauth.verify("apple", token)
    assert identity.subject == "apple-sub-1"
    assert identity.email == "relay@privaterelay.appleid.com"
    assert identity.display_name is None


def _apple_sign_in(monkeypatch, name=None, **claims):
    import time

    from backend.app.config import settings
    from backend.app.services import oauth

    monkeypatch.setattr(settings, "apple_client_id", "com.zolt.web")
    now = int(time.time())
    base = {
        "iss": "https://appleid.apple.com",
        "sub": "apple-sub-1",
        "aud": "com.zolt.web",
        "email": "relay@privaterelay.appleid.com",
        "email_verified": "true",
        "iat": now,
        "exp": now + 3600,
    }
    token, public_key = _rsa_signed(base | claims)

    class _Key:
        key = public_key

    monkeypatch.setattr(oauth._JWKS["apple"], "get_signing_key_from_jwt", lambda _t: _Key())
    return client.post("/auth/oauth/apple", json={"id_token": token, "display_name": name})


def test_apple_sign_in_keeps_the_name_it_gives_only_once(monkeypatch):
    first = _apple_sign_in(monkeypatch, name="Noa Levi")
    assert first.status_code == 200
    me = client.get("/auth/me", headers=_bearer(first)).json()
    assert me["display_name"] == "Noa Levi"
    assert me["providers"] == ["apple"]

    # Every later sign-in: no name, and possibly no address either.
    again = client.get(
        "/auth/me", headers=_bearer(_apple_sign_in(monkeypatch, email=None))
    ).json()
    assert again == me


def test_apple_token_for_another_app_is_refused(monkeypatch):
    assert _apple_sign_in(monkeypatch, aud="com.someone.else").status_code == 401


def test_apple_joins_the_account_with_the_same_address(monkeypatch):
    client.post("/auth/register", json=CREDS)
    me = client.get(
        "/auth/me", headers=_bearer(_apple_sign_in(monkeypatch, email=CREDS["email"]))
    ).json()
    assert me["email"] == CREDS["email"]
    assert me["providers"] == ["apple"]


def test_missing_algorithm_backend_is_a_503_not_a_401(google_configured, monkeypatch):
    """A broken deployment must not be reported as a bad token.

    That conflation is what sent a whole debugging session to Google Cloud's
    console when the real fault was a missing package on the server.
    """
    from backend.app.services import oauth

    def _raise(*_a, **_kw):
        raise jwt_lib.InvalidAlgorithmError("RS256 requires 'cryptography' to be installed.")

    monkeypatch.setattr(oauth._JWKS["google"], "get_signing_key_from_jwt", _raise)

    with pytest.raises(oauth.ProviderVerificationBroken):
        oauth.verify("google", "any.token.here")

    r = client.post("/auth/oauth/google", json={"id_token": "any.token.here"})
    assert r.status_code == 503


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


# ── A stranger cannot get into an account ────────────────────────
CREDS = {"email": "owner@example.com", "password": "set-by-a-stranger"}


def _bearer(response):
    return {"Authorization": "Bearer " + response.json()["access_token"]}


def _google_sign_in(monkeypatch, **claims):
    token, public_key = _rsa_signed(_google_claims(email="owner@example.com", **claims))
    _stub_jwks(monkeypatch, public_key)
    return client.post("/auth/oauth/google", json={"id_token": token})


def test_a_password_set_before_the_owner_arrived_stops_working(google_configured, monkeypatch):
    """Registration does not check the address, so anyone can register yours and
    wait for you to sign in with Google. That must not leave them a way in."""
    stranger = _bearer(client.post("/auth/register", json=CREDS))
    assert client.get("/auth/me", headers=stranger).status_code == 200

    owner = _google_sign_in(monkeypatch)
    assert owner.status_code == 200
    assert client.get("/auth/me", headers=_bearer(owner)).json()["has_password"] is False

    assert client.post("/auth/login", json=CREDS).status_code == 401
    assert client.get("/auth/me", headers=stranger).status_code == 401
    assert client.get("/carts", headers=stranger).status_code == 401


@pytest.mark.parametrize("verified", [False, "false", None])
def test_an_unverified_provider_email_does_not_open_an_existing_account(
    google_configured, monkeypatch, verified
):
    existing = client.get("/auth/me", headers=_bearer(client.post("/auth/register", json=CREDS)))
    other = _google_sign_in(monkeypatch, email_verified=verified)
    assert client.get("/auth/me", headers=_bearer(other)).json()["id"] != existing.json()["id"]
    assert client.post("/auth/login", json=CREDS).status_code == 200


def test_password_sign_in_still_works():
    client.post("/auth/register", json=CREDS)
    r = client.post("/auth/login", json=CREDS)
    assert client.get("/auth/me", headers=_bearer(r)).json()["email"] == "owner@example.com"


def test_token_of_a_deleted_account_is_rejected(accounts):
    with accounts.begin() as conn:
        conn.execute(text("DELETE FROM users"))
    assert client.get("/carts", headers=USER_TOKEN).status_code == 401


# ── Password guessing ────────────────────────────────────────────
def test_guessing_is_cut_off_even_for_the_right_password():
    client.post("/auth/register", json=CREDS)
    wrong = {**CREDS, "password": "wrong-password"}
    codes = [client.post("/auth/login", json=wrong).status_code for _ in range(11)]
    assert codes == [401] * 10 + [429]
    r = client.post("/auth/login", json=CREDS)
    assert r.status_code == 429 and int(r.headers["Retry-After"]) > 0


def test_successful_sign_ins_are_not_counted():
    client.post("/auth/register", json=CREDS)
    assert {client.post("/auth/login", json=CREDS).status_code for _ in range(15)} == {200}


def test_admin_guessing_is_cut_off():
    body = {"username": "admin", "password": "wrong-password"}
    codes = [client.post("/admin/login", json=body).status_code for _ in range(11)]
    assert codes == [401] * 10 + [429]


def test_guesses_from_many_addresses_hit_the_account_limit(monkeypatch):
    from backend.app.config import settings

    monkeypatch.setattr(settings, "on_render", True)
    codes = [
        client.post("/auth/login", json=CREDS, headers={"CF-Connecting-IP": f"10.0.0.{i}"}).status_code
        for i in range(51)
    ]
    assert codes == [401] * 50 + [429]


@pytest.mark.parametrize(
    "on_render, headers, expected",
    [
        (True, {"cf-connecting-ip": "1.2.3.4", "x-forwarded-for": "9.9.9.9"}, "1.2.3.4"),
        (False, {"cf-connecting-ip": "1.2.3.4"}, "127.0.0.1"),     # not behind Cloudflare
        (True, {"cf-connecting-ip": "2001:db8:1:2:aaaa::1"}, "2001:db8:1:2::"),
        (True, {}, "127.0.0.1"),
    ],
)
def test_client_ip(monkeypatch, on_render, headers, expected):
    from types import SimpleNamespace

    monkeypatch.setattr(rate_limit.settings, "on_render", on_render)
    request = SimpleNamespace(headers=headers, client=SimpleNamespace(host="127.0.0.1"))
    assert rate_limit.client_ip(request) == expected


def test_the_attempt_table_stays_bounded(monkeypatch):
    monkeypatch.setattr(rate_limit, "_MAX_KEYS", 100)
    limiter = rate_limit.AttemptLimiter(limit=5, window_seconds=60)
    for i in range(500):
        limiter.take(str(i))
    assert len(limiter._hits) <= 100


# ── Deleting an account ──────────────────────────────────────────
def test_deleting_an_account_removes_it_its_carts_and_nobody_elses(accounts):
    with accounts.begin() as conn:
        conn.execute(text("INSERT INTO users (email) VALUES ('second@example.com')"))
        conn.execute(text("CREATE TABLE saved_carts (id INTEGER PRIMARY KEY, user_id INTEGER)"))
        conn.execute(text("INSERT INTO saved_carts (user_id) VALUES (1), (1), (2)"))

    assert client.delete("/auth/me", headers=USER_TOKEN).status_code == 204

    with accounts.connect() as conn:
        assert conn.execute(text("SELECT email FROM users")).scalars().all() == ["second@example.com"]
        assert conn.execute(text("SELECT user_id FROM saved_carts")).scalars().all() == [2]
    # The session that asked is over too, and asking again deletes nothing.
    assert client.get("/auth/me", headers=USER_TOKEN).status_code == 401
    assert client.delete("/auth/me", headers=USER_TOKEN).status_code == 401


def test_only_a_shopper_can_delete_an_account(accounts):
    assert client.delete("/auth/me").status_code == 401
    assert client.delete("/auth/me", headers=ADMIN_TOKEN).status_code == 403
    with accounts.connect() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM users")).scalar() == 1

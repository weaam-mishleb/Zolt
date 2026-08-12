"""Verification of Google / Apple ID tokens.

An "ID token" is a JWT the provider signs and hands to the browser. The client
posts it to us and we decide whether to believe it. Everything that makes that
safe happens here, and all of it matters:

  · **Signature** against the provider's published JWKS. Without it the token is
    just a base64 string the caller wrote.
  · **`iss`** — issued by the provider we think it was.
  · **`aud` == our own client ID.** The one people skip, and the one that turns
    the whole thing into an impersonation hole: Google will happily issue a
    valid, correctly-signed ID token to ANY app. Without pinning `aud`, an
    attacker signs into their own Google project, takes that token, posts it
    here, and we log them in as whoever the token names.
  · **`exp`/`iat`** — PyJWT enforces these once `verify_exp` is on.

PyJWT's PyJWKClient fetches and caches the provider's keys, so this needs no
dependency beyond what the admin auth already uses.

Neither provider is configured yet. `verify()` raises ProviderNotConfigured
when the client ID is empty, and the router turns that into a 501 — the code
below is live, not a stub, but it stays switched off until the deployment has
a client ID to pin `aud` to.
"""
from __future__ import annotations

from dataclasses import dataclass

import jwt
from jwt import PyJWKClient

from ..config import settings

_ALGORITHMS = ["RS256", "ES256"]  # Google signs RS256, Apple ES256

# Cache the key sets. `lifespan` bounds how long a rotated-out key stays
# trusted; the default 300s is the provider's own recommended ballpark.
_JWKS = {
    "google": PyJWKClient("https://www.googleapis.com/oauth2/v3/certs", cache_jwk_set=True),
    "apple": PyJWKClient("https://appleid.apple.com/auth/keys", cache_jwk_set=True),
}

_ISSUERS = {
    # Google has issued both spellings for years and still does.
    "google": ["https://accounts.google.com", "accounts.google.com"],
    "apple": ["https://appleid.apple.com"],
}


class ProviderNotConfigured(RuntimeError):
    """No client ID for this provider, so `aud` cannot be pinned. Fail closed."""


class InvalidProviderToken(ValueError):
    """Signature, issuer, audience or expiry did not check out."""


@dataclass(frozen=True)
class ProviderIdentity:
    provider: str          # "google" | "apple"
    subject: str           # the provider's stable user id (`sub`)
    email: str | None
    display_name: str | None


def _client_id(provider: str) -> str:
    return {
        "google": settings.google_client_id,
        "apple": settings.apple_client_id,
    }.get(provider, "")


def verify(provider: str, id_token: str) -> ProviderIdentity:
    """Verify a provider ID token and return the identity it asserts.

    Raises ProviderNotConfigured (→ 501) or InvalidProviderToken (→ 401).
    """
    if provider not in _JWKS:
        raise InvalidProviderToken(f"unknown provider {provider!r}")

    audience = _client_id(provider)
    if not audience:
        raise ProviderNotConfigured(provider)

    try:
        signing_key = _JWKS[provider].get_signing_key_from_jwt(id_token)
        claims = jwt.decode(
            id_token,
            signing_key.key,
            algorithms=_ALGORITHMS,
            audience=audience,
            issuer=_ISSUERS[provider],
            options={"require": ["sub", "exp", "iat", "aud", "iss"]},
        )
    except Exception as err:  # noqa: BLE001 — every failure is one answer: no
        raise InvalidProviderToken(str(err)) from err

    subject = claims.get("sub")
    if not subject:
        raise InvalidProviderToken("token carries no subject")

    # Apple only sends the name on the very FIRST authorisation, and in the
    # form body rather than the token; every later sign-in has neither name
    # nor (with Hide My Email) a real address. So treat both as optional and
    # never overwrite a stored name with None.
    email = claims.get("email")
    if email:
        email = email.strip().lower()

    return ProviderIdentity(
        provider=provider,
        subject=str(subject),
        email=email,
        display_name=claims.get("name") or claims.get("given_name"),
    )

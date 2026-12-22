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

import logging
from dataclasses import dataclass

import jwt
from jwt import PyJWKClient

from ..config import settings

log = logging.getLogger(__name__)

# BOTH providers sign ID tokens with RS256 — confirmed against their live JWKS,
# every Apple key is alg=RS256. ES256 is kept only because it is what Apple
# expects on the *client secret* you sign for the server-side token exchange, a
# different flow this app does not use; it costs nothing to accept and stops
# the list from looking wrong to anyone who has done that flow.
_ALGORITHMS = ["RS256", "ES256"]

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


class ProviderVerificationBroken(RuntimeError):
    """We could not verify, as opposed to verified-and-rejected.

    A missing algorithm backend or an unreachable JWKS endpoint is OUR fault,
    and answering 401 for it sends whoever is debugging to look at Google's
    console, their client ID, and their browser — everywhere except the server.
    That is precisely how the missing `cryptography` dependency stayed hidden:
    every sign-in returned a flat "Invalid token".
    """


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

    # Split by WHOSE fault it is. Everything below is logged with the real
    # exception, because the previous version raised one opaque 401 for all of
    # them and left no way to tell a stale token from a broken deployment.
    except jwt.InvalidAlgorithmError as err:
        # Reached when PyJWT has no backend for RS256/ES256 — i.e. the
        # `cryptography` package is missing from the install.
        log.error("%s: cannot verify, algorithm unavailable: %s", provider, err)
        raise ProviderVerificationBroken(str(err)) from err
    except jwt.PyJWKClientError as err:
        # JWKS unreachable, or no key matching the token's `kid`. Providers do
        # rotate keys, so this can also be a genuinely stale cache.
        log.error("%s: could not fetch a signing key: %s", provider, err)
        raise ProviderVerificationBroken(str(err)) from err

    except jwt.ExpiredSignatureError as err:
        log.info("%s: token expired", provider)
        raise InvalidProviderToken("expired") from err
    except jwt.InvalidAudienceError as err:
        # The single most common real misconfiguration: the client ID on the
        # API does not match the one the frontend used. Log both so the
        # mismatch is visible without a redeploy to add a print.
        log.warning(
            "%s: audience mismatch — token was not issued for %r (%s)", provider, audience, err
        )
        raise InvalidProviderToken("audience") from err
    except jwt.InvalidIssuerError as err:
        log.warning("%s: unexpected issuer: %s", provider, err)
        raise InvalidProviderToken("issuer") from err
    except jwt.InvalidSignatureError as err:
        log.warning("%s: signature did not verify: %s", provider, err)
        raise InvalidProviderToken("signature") from err
    except jwt.InvalidTokenError as err:
        log.warning("%s: rejected (%s): %s", provider, type(err).__name__, err)
        raise InvalidProviderToken(str(err)) from err
    except Exception as err:  # noqa: BLE001 — never 500 on a login attempt
        log.exception("%s: unexpected failure verifying an ID token", provider)
        raise ProviderVerificationBroken(str(err)) from err

    subject = claims.get("sub")
    if not subject:
        raise InvalidProviderToken("token carries no subject")

    # Apple only sends the name on the very FIRST authorisation, and in the
    # form body rather than the token; every later sign-in has neither name
    # nor (with Hide My Email) a real address. So treat both as optional and
    # never overwrite a stored name with None.
    #
    # An address the provider has not verified proves nothing about who owns it,
    # and the router links accounts by address, so it is treated as absent.
    # Apple has sent this claim both as a boolean and as the string "true".
    email = claims.get("email")
    if email and str(claims.get("email_verified")).lower() == "true":
        email = email.strip().lower()
    else:
        email = None

    return ProviderIdentity(
        provider=provider,
        subject=str(subject),
        email=email,
        display_name=claims.get("name") or claims.get("given_name"),
    )

"""Limits on sign-in attempts, so a password cannot be guessed by brute force.

Counts live in this process's memory: the API runs as a single instance, and a
restart forgetting them only hands a guesser one more small batch.
"""
from __future__ import annotations

import ipaddress
import math
import threading
import time

from fastapi import HTTPException, Request, status

from .config import settings

_MAX_KEYS = 10_000   # keeps a flood of made-up emails from filling the memory


class AttemptLimiter:
    def __init__(self, limit: int, window_seconds: int):
        self.limit = limit
        self.window = window_seconds
        self._hits: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def take(self, key: str) -> None:
        """Count one attempt, or raise 429 when the key has used them all.

        Called BEFORE the password check, so parallel requests cannot all slip
        in under the limit. A successful sign-in gives its attempt back.
        """
        now = time.monotonic()
        with self._lock:
            hits = [t for t in self._hits.get(key, ()) if now - t < self.window]
            if len(hits) >= self.limit:
                self._hits[key] = hits
                wait = math.ceil(self.window - (now - hits[0]))
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail=f"יותר מדי ניסיונות. נסו שוב בעוד {math.ceil(wait / 60)} דקות",
                    headers={"Retry-After": str(wait)},
                )
            if key not in self._hits and len(self._hits) >= _MAX_KEYS:
                self._make_room(now)
            self._hits[key] = [*hits, now]

    def give_back(self, key: str) -> None:
        with self._lock:
            hits = self._hits.get(key)
            if hits:
                hits.pop()
            if not hits:
                self._hits.pop(key, None)

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()

    def _make_room(self, now: float) -> None:
        self._hits = {k: h for k, h in self._hits.items() if h and now - h[-1] < self.window}
        while len(self._hits) >= _MAX_KEYS:
            self._hits.pop(next(iter(self._hits)))


# Two limits per sign-in. The tight one is per address. The loose one is per
# account, for guesses spread over many addresses; it is loose because anyone
# can use it up and so keep the real owner waiting.
sign_in_by_ip = AttemptLimiter(limit=10, window_seconds=15 * 60)
sign_in_by_account = AttemptLimiter(limit=50, window_seconds=15 * 60)
provider_sign_in_by_ip = AttemptLimiter(limit=30, window_seconds=15 * 60)
register_by_ip = AttemptLimiter(limit=20, window_seconds=60 * 60)

ALL = (sign_in_by_ip, sign_in_by_account, provider_sign_in_by_ip, register_by_ip)


def client_ip(request: Request) -> str:
    """The caller's address.

    On Render every request arrives through Cloudflare, which overwrites
    CF-Connecting-IP. X-Forwarded-For is not used: the caller can write it.
    An IPv6 caller owns a whole /64, so that is what counts as one address.
    """
    raw = request.client.host if request.client else ""
    if settings.on_render:
        raw = request.headers.get("cf-connecting-ip") or raw
    try:
        ip = ipaddress.ip_address(raw)
    except ValueError:
        return raw or "unknown"
    if ip.version == 6:
        return str(ipaddress.ip_network(f"{ip}/64", strict=False).network_address)
    return str(ip)

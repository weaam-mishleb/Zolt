"""SQLAlchemy engine + connection pool and the FastAPI DB dependency."""
from __future__ import annotations

import socket
import ssl
from collections.abc import Generator

from sqlalchemy import create_engine, make_url
from sqlalchemy.orm import Session, sessionmaker

from .config import settings


def _force_ipv4(url_str: str) -> str:
    """Pin the URL's host to its IPv4 address.

    GitHub Actions runners can take a broken IPv6 path to a managed DB proxy: the
    TCP socket connects but the server drops it before the MySQL handshake greeting
    (pymysql -> _get_server_information -> 2013 'Lost connection during query').
    Resolving to IPv4 and pinning it avoids that. IP literals are left untouched.
    """
    try:
        url = make_url(url_str)
    except Exception:  # noqa: BLE001 — never block engine creation on parsing
        return url_str
    host = url.host
    if not host or ":" in host:  # missing or IPv6 literal
        return url_str
    if _is_tidb(host):
        # Pinning would swap the hostname for an IP, and PyMySQL passes the host
        # it was given as the TLS server name — so the certificate's hostname
        # check, which TiDB is the one host here that lets us enforce, would
        # fail against an IP literal. TiDB's gateway also is not the Railway
        # proxy whose broken IPv6 path this pin exists for.
        return url_str
    try:
        socket.inet_aton(host)  # already an IPv4 literal → leave as-is
        return url_str
    except OSError:
        pass
    try:
        ipv4 = socket.getaddrinfo(host, url.port or 3306, socket.AF_INET, socket.SOCK_STREAM)[0][4][0]
    except (socket.gaierror, IndexError, OSError):
        return url_str  # couldn't resolve IPv4 → fall back to the hostname
    # NB: str(url) would mask the password as '***' (1045 access-denied!) — render
    # the real password explicitly.
    return url.set(host=ipv4).render_as_string(hide_password=False)


def _connect_args() -> dict:
    """PyMySQL connect args: generous WAN timeouts, plus a TLS context for managed
    hosts. Railway/cloud MySQL runs with SSL on and drops plaintext handshakes, so
    we enable TLS (no cert verification — we trust the proxy) for *.rlwy.net hosts
    or when DB_SSL is set. Local plaintext is untouched."""
    args: dict = {
        "connect_timeout": settings.db_connect_timeout,
        "read_timeout": settings.db_read_timeout,
        "write_timeout": settings.db_write_timeout,
    }
    host = (make_url(settings.database_url).host or "").lower()
    if _is_tidb(host):
        # TiDB Cloud refuses plaintext AND serves a publicly-trusted certificate,
        # so here — unlike behind Railway's proxy — full verification costs
        # nothing and is the default. certifi rather than the OS store because
        # Render's slim Python images do not reliably ship one.
        import certifi

        args["ssl"] = ssl.create_default_context(cafile=certifi.where())
    elif settings.db_ssl or host.endswith("rlwy.net") or "railway" in host:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        args["ssl"] = ctx
    return args


def _is_tidb(host: str) -> bool:
    """TiDB Cloud gateways: gateway01.<region>.prod.aws.tidbcloud.com and kin."""
    return host.lower().endswith(".tidbcloud.com")


# A single engine for the process. QueuePool keeps `db_pool_size` live
# connections, opening up to `db_max_overflow` extra under load.
# `pool_pre_ping` transparently replaces connections dropped by MySQL while idle;
# `pool_recycle` proactively retires stale ones; `connect_args` carries the WAN
# timeouts and the TLS context for managed cloud DBs.
engine = create_engine(
    _force_ipv4(settings.database_url),
    pool_size=settings.db_pool_size,
    max_overflow=settings.db_max_overflow,
    pool_recycle=settings.db_pool_recycle,
    pool_timeout=settings.db_pool_timeout,
    pool_pre_ping=True,
    connect_args=_connect_args(),
    future=True,
)

SessionLocal = sessionmaker(
    bind=engine, autoflush=False, autocommit=False, expire_on_commit=False, future=True
)


def get_db() -> Generator[Session, None, None]:
    """Yield a session per request; always closed (returned to the pool)."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

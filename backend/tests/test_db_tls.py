"""TLS settings per database host (no DB — only the connect args are built)."""
from __future__ import annotations

import ssl

import pytest

from backend.app import db
from backend.app.config import settings

TIDB = "mysql://u.root:pw@gateway01.eu-central-1.prod.aws.tidbcloud.com:4000/zolt"
RAILWAY = "mysql://root:pw@acela.proxy.rlwy.net:34253/railway"
LOCAL = "mysql://zolt:pw@127.0.0.1:3306/zolt"


@pytest.fixture
def url(monkeypatch):
    def _set(value):
        monkeypatch.setattr(settings, "database_url_override", value)
        monkeypatch.setattr(settings, "db_ssl", False)

    return _set


def test_tidb_gets_fully_verified_tls(url):
    """TiDB refuses plaintext and has a real certificate — so verify it."""
    url(TIDB)
    ctx = db._connect_args()["ssl"]
    assert ctx.verify_mode == ssl.CERT_REQUIRED
    assert ctx.check_hostname is True


def test_tidb_host_is_not_pinned_to_an_ip(url):
    """An IP literal would fail the hostname check the TLS context now enforces."""
    url(TIDB)
    assert "tidbcloud.com" in db._force_ipv4(settings.database_url)


def test_railway_keeps_its_unverified_tls(url):
    """Unchanged: Railway's proxy is why verification was off to begin with."""
    url(RAILWAY)
    ctx = db._connect_args()["ssl"]
    assert ctx.verify_mode == ssl.CERT_NONE


def test_local_mysql_stays_plaintext(url):
    url(LOCAL)
    assert "ssl" not in db._connect_args()

"""What the site is told when the database cannot be reached."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from backend.app.config import settings
from backend.app.db import get_db
from backend.app.main import app

ORIGIN = settings.cors_origins_list[0]
QUOTA = "Due to the usage quota being exhausted, access to the cluster '1' has been restricted."


@pytest.fixture
def answer(monkeypatch):
    def ask(code, message):
        class _Db:
            def __getattr__(self, _name):
                def fail(*_a, **_k):
                    raise OperationalError("SELECT 1", {}, Exception(code, message))
                return fail

        monkeypatch.setitem(app.dependency_overrides, get_db, lambda: _Db())
        client = TestClient(app, raise_server_exceptions=False)
        return client.post("/basket/compare", headers={"Origin": ORIGIN},
                           json={"city": "x", "items": [{"product_id": 987654321, "quantity": 1}]})

    return ask


def test_a_used_up_quota_is_marked_so_the_page_stops_retrying(answer):
    res = answer(1105, QUOTA)
    assert res.status_code == 503
    assert res.json()["code"] == "database_closed"
    assert "cluster" not in res.text, "the hosting details are not for visitors"


def test_a_dropped_connection_can_still_be_retried(answer):
    res = answer(2013, "Lost connection to MySQL server during query")
    assert res.status_code == 503
    assert "code" not in res.json()


def test_the_answer_carries_cors_headers(answer):
    # Without them the browser hides the reply and reports a network failure.
    assert answer(1105, QUOTA).headers["access-control-allow-origin"] == ORIGIN

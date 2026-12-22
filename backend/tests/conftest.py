"""Test configuration: isolated SQLite DB, eager tasks, fake internet."""
from __future__ import annotations

import os
import tempfile

_TMP = tempfile.mkdtemp(prefix="leadbot-test-")
os.environ.update({
    "ENVIRONMENT": "test",
    "DATABASE_URL": f"sqlite:///{_TMP}/test.db",
    "TASK_ALWAYS_EAGER": "true",
    "PER_DOMAIN_DELAY": "0",
    "VERIFY_EMAIL_MX": "false",
    "SECRET_KEY": "test-secret-key-that-is-long-enough-123456",
    "ADMIN_EMAIL": "admin@leadbot-test.com",
    "ADMIN_PASSWORD": "adminpass123",
    "DIGEST_WEBHOOK_URL": "",
    "GOOGLE_PLACES_API_KEY": "",
    "ALLOW_PRIVATE_NETWORKS": "true",  # skip real DNS in tests; SSRF guard has its own test
})

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import cache  # noqa: E402
from app import db as dbmod  # noqa: E402
from app import models  # noqa: E402,F401
from app.services import fetcher  # noqa: E402
from tests.fakeweb import make_transport  # noqa: E402


@pytest.fixture(autouse=True)
def fresh_db():
    # The response cache holds user rows and statistics; drop it with the database.
    cache.invalidate()
    dbmod.Base.metadata.drop_all(dbmod.engine)
    dbmod.Base.metadata.create_all(dbmod.engine)
    yield
    cache.invalidate()


@pytest.fixture
def fake_web(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(fetcher, "TRANSPORT_OVERRIDE", make_transport(calls=calls))
    return calls


@pytest.fixture
def db():
    s = dbmod.SessionLocal()
    yield s
    s.close()


@pytest.fixture
def client(fake_web):
    from app.main import app

    with TestClient(app) as c:
        yield c


def _login(client, email, password) -> dict:
    r = client.post("/api/auth/token", data={"username": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture
def admin(client) -> dict:
    return _login(client, "admin@leadbot-test.com", "adminpass123")


@pytest.fixture
def make_user(client, admin):
    def _make(role: str) -> dict:
        email = f"{role}@leadbot-test.com"
        r = client.post("/api/users", headers=admin, json={"email": email, "password": "password123", "role": role,
                                                           "full_name": role.title()})
        assert r.status_code == 201, r.text
        return _login(client, email, "password123")

    return _make

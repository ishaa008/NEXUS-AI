import os
import tempfile
from pathlib import Path

# Must be set before any nexus import: the engine binds at import time.
_TMP = tempfile.mkdtemp(prefix="nexus-test-")
os.environ["NEXUS_DATABASE_URL"] = f"sqlite:///{Path(_TMP, 'test.db').as_posix()}"
os.environ["NEXUS_LLM_ENABLED"] = "false"
# Hermetic by default: the hash embedder needs no model download. test_embeddings.py runs
# the real BGE model when it is already in the local cache.
os.environ["NEXUS_EMBEDDING_MODEL"] = "hash"
os.environ["NEXUS_JWT_SECRET"] = "test-secret-at-least-32-bytes-long!!"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from nexus.db.session import Base, engine  # noqa: E402
from nexus.main import app  # noqa: E402


@pytest.fixture(autouse=True)
def _fresh_db():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


class Account:
    def __init__(self, client: TestClient, email: str):
        r = client.post(
            "/api/v1/auth/register",
            json={"email": email, "password": "correct-horse", "org_name": email},
        )
        assert r.status_code == 201, r.text
        self.token = r.json()["access_token"]
        me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {self.token}"})
        self.user_id = me.json()["id"]
        self.org_id = me.json()["orgs"][0]["id"]

    @property
    def headers(self) -> dict:
        return {"Authorization": f"Bearer {self.token}", "X-Org-Id": self.org_id}


@pytest.fixture
def alice(client) -> Account:
    return Account(client, "alice@example.com")


@pytest.fixture
def bob(client) -> Account:
    return Account(client, "bob@example.com")


def upload(client: TestClient, acct: Account, name: str, text: str) -> dict:
    r = client.post(
        "/api/v1/documents",
        headers=acct.headers,
        files={"file": (name, text.encode(), "text/plain")},
    )
    assert r.status_code == 202, r.text
    return r.json()

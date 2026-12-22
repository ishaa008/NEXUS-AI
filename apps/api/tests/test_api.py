from conftest import upload

VACATION = """Vacation policy

Full-time employees accrue 25 days of paid vacation per year. Unused vacation days roll over
up to a maximum of 10 days. Requests must be approved by your manager two weeks in advance.
"""

SECURITY = """Security handbook

All laptops must use full-disk encryption. Report lost devices to security@ within one hour.
Passwords must be at least 14 characters and stored in the company password manager.
"""


def test_health(client):
    assert client.get("/healthz").json() == {"status": "ok"}
    ready = client.get("/readyz").json()
    assert ready["status"] == "ready"
    assert ready["embeddings"] == {"configured": "hash", "active": "hash-v1", "degraded": False}
    assert "nexus_http_requests_total" in client.get("/metrics").text


def test_register_login_me(client, alice):
    r = client.post(
        "/api/v1/auth/login", json={"email": "alice@example.com", "password": "correct-horse"}
    )
    assert r.status_code == 200
    bad = client.post(
        "/api/v1/auth/login", json={"email": "alice@example.com", "password": "wrong-password"}
    )
    assert bad.status_code == 401
    dup = client.post(
        "/api/v1/auth/register", json={"email": "ALICE@example.com", "password": "whatever123"}
    )
    assert dup.status_code == 409


def test_requires_auth_and_membership(client, alice, bob):
    assert client.get("/api/v1/documents").status_code == 401
    # Bob's token with Alice's org id
    h = {"Authorization": bob.headers["Authorization"], "X-Org-Id": alice.org_id}
    assert client.get("/api/v1/documents", headers=h).status_code == 403


def test_upload_ingest_search(client, alice):
    doc = upload(client, alice, "vacation.md", VACATION)
    upload(client, alice, "security.md", SECURITY)
    got = client.get(f"/api/v1/documents/{doc['id']}", headers=alice.headers).json()
    assert got["status"] == "ready" and got["chunk_count"] >= 1

    hits = client.get(
        "/api/v1/search", params={"q": "how many vacation days"}, headers=alice.headers
    ).json()
    assert hits[0]["title"] == "vacation.md"

    dup = client.post(
        "/api/v1/documents",
        headers=alice.headers,
        files={"file": ("again.md", VACATION.encode(), "text/plain")},
    )
    assert dup.status_code == 409


def test_tenant_isolation(client, alice, bob):
    doc = upload(client, alice, "vacation.md", VACATION)
    assert client.get(f"/api/v1/documents/{doc['id']}", headers=bob.headers).status_code == 404
    assert client.get("/api/v1/search", params={"q": "vacation"}, headers=bob.headers).json() == []


def test_chat_streams_with_citations(client, alice):
    upload(client, alice, "security.md", SECURITY)
    conv = client.post("/api/v1/chat/conversations", headers=alice.headers).json()
    url = f"/api/v1/chat/conversations/{conv['id']}/messages"
    with client.stream(
        "POST", url, headers=alice.headers, json={"content": "How long must passwords be?"}
    ) as r:
        body = "".join(r.iter_text())
    assert "event: citations" in body and "security.md" in body
    assert "event: done" in body
    msgs = client.get(url, headers=alice.headers).json()
    assert [m["role"] for m in msgs] == ["user", "assistant"]
    assert msgs[1]["citations"][0]["title"] == "security.md"


def test_roles_and_audit(client, alice, bob):
    r = client.post(
        "/api/v1/orgs/current/members",
        headers=alice.headers,
        json={"email": "bob@example.com", "role": "viewer"},
    )
    assert r.status_code == 201
    as_bob = {"Authorization": bob.headers["Authorization"], "X-Org-Id": alice.org_id}
    # viewers can read but not upload, change settings or read the audit log
    assert client.get("/api/v1/documents", headers=as_bob).status_code == 200
    up = client.post(
        "/api/v1/documents", headers=as_bob, files={"file": ("x.txt", b"hello", "text/plain")}
    )
    assert up.status_code == 403
    assert client.get("/api/v1/audit", headers=as_bob).status_code == 403

    s = client.put("/api/v1/settings", headers=alice.headers, json={"retrieval_top_k": 4})
    assert s.status_code == 200 and s.json()["retrieval_top_k"] == 4
    assert (
        client.put("/api/v1/settings", headers=alice.headers, json={"nope": 1}).status_code == 422
    )

    actions = {e["action"] for e in client.get("/api/v1/audit", headers=alice.headers).json()}
    assert {"auth.register", "org.member_add", "settings.update"} <= actions


def test_evaluation_run(client, alice):
    upload(client, alice, "vacation.md", VACATION)
    upload(client, alice, "security.md", SECURITY)
    r = client.post(
        "/api/v1/evaluation/runs",
        headers=alice.headers,
        json={
            "cases": [
                {
                    "id": "1",
                    "question": "vacation rollover limit",
                    "expected_titles": ["vacation.md"],
                },
                {
                    "id": "2",
                    "question": "disk encryption laptops",
                    "expected_titles": ["security.md"],
                },
            ]
        },
    )
    assert r.status_code == 201, r.text
    assert r.json()["metrics"]["hit_rate@5"] == 1.0


def test_agent_unavailable_without_llm(client, alice):
    r = client.post("/api/v1/agents/research", headers=alice.headers, json={"task": "hi"})
    assert r.status_code == 503

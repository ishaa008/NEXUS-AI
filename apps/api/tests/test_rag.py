"""Answer generation: retrieval across documents, grounding, citations and Claude failures.

Tests never call the paid API. Claude is replaced at the HTTP layer (httpx.MockTransport), so
the real Anthropic SDK builds each request and parses each streamed response, and the tests
can check exactly which sources were sent to the model.
"""

import json

import anthropic
import httpx2 as httpx  # the transport package this Anthropic SDK is built on
import pytest
from conftest import upload
from pydantic import SecretStr
from sqlalchemy import inspect, text

from nexus.core.config import get_settings
from nexus.db.session import SessionLocal, engine, init_db
from nexus.rag import answer, llm
from nexus.rag.retriever import retrieve, retrieve_for_question

# Shaped like the real demo PDFs: a handbook with several security sections, and a report
# whose security outcomes sit in one of many sections. With a plain global top-k, the
# handbook's chunks fill every slot and the report's finding is never retrieved.
HANDBOOK = "\n\n".join(
    [
        "Northstar Employee Handbook. Version 2.1, effective 1 January 2026. These policies "
        "apply to every employee and contractor of Northstar Analytics.",
        "Working hours and flexible work. Standard collaboration hours are 10:00 to 16:00 local "
        "time. Employees agree any other schedule with their manager.",
        "Annual leave. Employees receive 25 days of annual leave per year. Up to 5 unused "
        "leave days may be carried into the next year and must be used by 31 March.",
        "Information security and data handling. Multi-factor authentication (MFA) is required "
        "for email, source control, cloud infrastructure and systems containing customer "
        "information. Employees must not upload company data to personal cloud drives.",
        "Security incidents. Report suspected security incidents to the security team within "
        "one hour. Lost or stolen laptops must be reported the same day.",
        "Code of conduct. Retaliation against anyone raising a concern in good faith is "
        "prohibited. Policy questions go to People Operations.",
        "Passwords and accounts. Information security policies require passwords of at least "
        "14 characters managed in the company password manager. Employees must never share "
        "accounts or reuse company passwords on personal services, and must lock screens when "
        "away from their desk.",
        "Devices. Information security policies require full-disk encryption and automatic "
        "updates on every laptop. Employees may use personal phones for email only with the "
        "mobile device management profile installed, and must report lost devices to the "
        "security team the same day.",
        "Data classification. Information is classified as public, internal, confidential or "
        "restricted. Employee handbook rules: confidential and restricted information may only "
        "be shared with approved recipients through approved company systems, never by "
        "personal email.",
        "Security awareness. Every employee completes security awareness and phishing training "
        "when they join and every year after. Suspicious emails must be reported with the "
        "report-phishing button rather than forwarded.",
    ]
)

REPORT = "\n\n".join(
    [
        "Q3 2026 Product and Operations Report for the Atlas platform, prepared by the "
        "operations team for the leadership review.",
        "Customer growth. Active customer workspaces grew from 1,840 to 2,115 during the "
        "quarter. Net revenue retention was 112 percent and gross churn fell to 1.9 percent, "
        "helped by the new onboarding checklist and in-app guides.",
        "Reliability. Platform availability was 99.82 percent against a 99.9 percent target. "
        "One incident delayed background jobs for 47 minutes after a queue backlog; it was "
        "mitigated by adding worker capacity and pausing non-critical refreshes.",
        "Performance. Median dashboard load time improved from 2.8 seconds to 2.2 seconds "
        "after query caching and index tuning. The 95th percentile remains at 6.4 seconds for "
        "the largest workspaces, so pre-aggregated metrics are planned.",
        "Support. Ticket volume rose 9 percent with customer growth. Median first response "
        "time was 3.1 hours and customer satisfaction was 94 percent. Data import problems were "
        "the largest ticket category.",
        "Review outcomes. No data exfiltration was recorded during Q3. Two suspicious login "
        "events were investigated and closed as false positives. MFA enforcement for all "
        "production administrators was completed on 12 September 2026. A quarterly access "
        "review found 7 inactive accounts with access to non-production environments; those "
        "accounts were disabled on 18 September.",
        "Q4 priorities. Queue-aware autoscaling by 30 October, pre-aggregated dashboard metrics "
        "by 20 November, a data import retry experience by 27 November, and the Q4 access "
        "review owned by the security team by 11 December.",
    ]
)

COMPARE = (
    "Compare the information security policies in the Employee Handbook with the security "
    "findings in the Q3 Operations Report."
)


# --- A stand-in for the Claude API at the HTTP layer ----------------------------------------


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


def claude_stream(*deltas: str, stop_reason: str = "end_turn", fail_after: int | None = None):
    """Body of a streamed Messages API response that writes `deltas` as text."""
    events = [
        _sse(
            "message_start",
            {
                "type": "message_start",
                "message": {
                    "id": "msg_test",
                    "type": "message",
                    "role": "assistant",
                    "model": "claude-opus-5-5",
                    "content": [],
                    "stop_reason": None,
                    "stop_sequence": None,
                    "usage": {"input_tokens": 10, "output_tokens": 0},
                },
            },
        ),
        _sse(
            "content_block_start",
            {
                "type": "content_block_start",
                "index": 0,
                "content_block": {"type": "text", "text": ""},
            },
        ),
    ]
    for i, d in enumerate(deltas):
        if fail_after is not None and i == fail_after:
            events.append(
                _sse(
                    "error",
                    {
                        "type": "error",
                        "error": {"type": "overloaded_error", "message": "Overloaded"},
                    },
                )
            )
            return "".join(events)
        events.append(
            _sse(
                "content_block_delta",
                {
                    "type": "content_block_delta",
                    "index": 0,
                    "delta": {"type": "text_delta", "text": d},
                },
            )
        )
    events += [
        _sse("content_block_stop", {"type": "content_block_stop", "index": 0}),
        _sse(
            "message_delta",
            {
                "type": "message_delta",
                "delta": {"stop_reason": stop_reason, "stop_sequence": None},
                "usage": {"output_tokens": 5},
            },
        ),
        _sse("message_stop", {"type": "message_stop"}),
    ]
    return "".join(events)


class FakeClaude:
    """Records each request the SDK sends and answers with a prepared response."""

    def __init__(self, respond):
        self.requests: list[dict] = []
        self.headers: list[httpx.Headers] = []
        self._respond = respond

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(json.loads(request.content))
        self.headers.append(request.headers)
        return self._respond(request)

    @property
    def sources_sent(self) -> str:
        return self.requests[-1]["messages"][-1]["content"]


@pytest.fixture
def claude(monkeypatch):
    """Turn the LLM on and route the SDK to a FakeClaude. Call it with a responder."""
    settings = get_settings()
    monkeypatch.setattr(settings, "llm_enabled", True)

    def install(respond) -> FakeClaude:
        fake = FakeClaude(respond)
        client = anthropic.Anthropic(
            api_key="sk-ant-test-not-a-real-key",
            http_client=httpx.Client(transport=httpx.MockTransport(fake)),
            max_retries=0,
        )
        monkeypatch.setattr(llm, "get_client", lambda: client)
        return fake

    return install


def streamed(*deltas: str, **kw):
    body = claude_stream(*deltas, **kw)
    return lambda _req: httpx.Response(
        200, text=body, headers={"content-type": "text/event-stream"}
    )


def ask(client, acct, question: str) -> dict:
    """Ask in a new conversation; return the parsed SSE events."""
    conv = client.post("/api/v1/chat/conversations", headers=acct.headers).json()
    r = client.post(
        f"/api/v1/chat/conversations/{conv['id']}/messages",
        headers=acct.headers,
        json={"content": question},
    )
    assert r.status_code == 200, r.text
    events: dict[str, list] = {}
    for block in r.text.strip().split("\n\n"):
        name, data = block.split("\n", 1)
        events.setdefault(name.removeprefix("event: "), []).append(
            json.loads(data.removeprefix("data: "))
        )
    events["text"] = "".join(d["text"] for d in events.get("delta", []))
    events["conversation_id"] = conv["id"]
    return events


@pytest.fixture
def corpus(client, alice):
    return {
        "handbook": upload(client, alice, "NEXUS_Demo_Employee_Handbook.md", HANDBOOK)["id"],
        "report": upload(client, alice, "NEXUS_Demo_Q3_Operations_Report.md", REPORT)["id"],
    }


# --- Retrieval ------------------------------------------------------------------------------


def test_comparison_retrieves_both_named_documents(alice, corpus):
    with SessionLocal() as db:
        old = retrieve(db, alice.org_id, COMPARE, top_k=6)
        hits = retrieve_for_question(db, alice.org_id, COMPARE, top_k=6)
    # The bug: a plain global top-k is filled by the handbook and misses the report's finding.
    assert not any("7 inactive accounts" in h.text for h in old)
    docs = [h.document_id for h in hits]
    assert docs[0] == corpus["handbook"] and docs[1] == corpus["report"]  # in the order named
    texts = " ".join(h.text for h in hits)
    assert "Multi-factor authentication" in texts  # the handbook's policy
    assert "7 inactive accounts" in texts  # the report's finding


def test_comparing_whole_documents_by_title_retrieves_both(alice, corpus):
    q = "Compare the Employee Handbook with the Q3 Operations Report"  # no topic words
    with SessionLocal() as db:
        hits = retrieve_for_question(db, alice.org_id, q, top_k=6)
    assert {h.document_id for h in hits} == {corpus["handbook"], corpus["report"]}


def test_comparison_without_titles_still_spans_documents(alice, corpus):
    q = "How does MFA policy compare with what the access review found?"
    with SessionLocal() as db:
        docs = {h.document_id for h in retrieve_for_question(db, alice.org_id, q, top_k=6)}
    assert docs == {corpus["handbook"], corpus["report"]}


def test_single_document_question_is_not_spread_across_documents(alice, corpus):
    q = "How many unused leave days can be carried into the next year?"
    with SessionLocal() as db:
        plain = retrieve(db, alice.org_id, q, top_k=6)
        chosen = retrieve_for_question(db, alice.org_id, q, top_k=6)
    assert [h.chunk_id for h in chosen] == [h.chunk_id for h in plain]
    assert chosen[0].document_id == corpus["handbook"]


# --- Answers from Claude --------------------------------------------------------------------


def test_question_about_one_document(client, alice, corpus, claude):
    fake = claude(streamed("Up to 5 unused leave days ", "may be carried over [1]."))
    ev = ask(client, alice, "How many unused leave days can be carried into the next year?")

    assert ev["text"] == "Up to 5 unused leave days may be carried over [1]."
    assert "done" in ev and "error" not in ev
    first = ev["citations"][0][0]
    assert first["document_id"] == corpus["handbook"]
    assert "carried into the next year" in fake.sources_sent
    req = fake.requests[-1]
    assert req["model"] == get_settings().llm_model
    assert "Use only facts stated in the sources" in req["system"]


def test_question_comparing_two_documents(client, alice, corpus, claude):
    fake = claude(
        streamed("The handbook requires MFA [1]; the report says ", "MFA was enforced [2].")
    )
    ev = ask(client, alice, COMPARE)

    cited_docs = {c["document_id"] for c in ev["citations"][0]}
    assert cited_docs == {corpus["handbook"], corpus["report"]}
    sent = fake.sources_sent
    assert "Multi-factor authentication (MFA) is required" in sent
    assert "MFA enforcement for all production administrators" in sent
    assert ev["text"].endswith("[2].")


def test_missing_evidence_answers_without_calling_claude(client, alice, corpus, claude):
    fake = claude(streamed("should never be used"))
    ev = ask(client, alice, "What is the capital of Mongolia?")

    assert fake.requests == []  # no sources, so no model call
    assert ev["citations"] == [[]]
    assert ev["text"] == answer.NO_EVIDENCE


def test_empty_workspace_reports_missing_evidence(client, alice, claude):
    fake = claude(streamed("should never be used"))
    ev = ask(client, alice, "What is our MFA policy?")
    assert fake.requests == [] and ev["text"] == answer.NO_EVIDENCE


def test_prompt_tells_claude_to_admit_missing_evidence():
    from nexus.rag.prompt import SYSTEM_PROMPT

    assert "say so plainly" in SYSTEM_PROMPT
    assert "evidence is missing for that side" in SYSTEM_PROMPT


# --- Claude unavailable ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("respond", "reason"),
    [
        (
            lambda _r: httpx.Response(
                401,
                json={
                    "type": "error",
                    "error": {"type": "authentication_error", "message": "invalid x-api-key"},
                },
            ),
            "the server's Claude API key was rejected",
        ),
        (
            lambda _r: httpx.Response(
                529,
                json={
                    "type": "error",
                    "error": {"type": "overloaded_error", "message": "Overloaded"},
                },
            ),
            "the Claude API returned an error (HTTP 529)",
        ),
        (
            lambda r: (_ for _ in ()).throw(httpx.ConnectError("connection refused", request=r)),
            "the server could not connect to the Claude API",
        ),
        (
            lambda _r: httpx.Response(
                400,
                json={
                    "type": "error",
                    "error": {
                        "type": "invalid_request_error",
                        "message": "Your credit balance is too low to access the Anthropic API.",
                    },
                },
            ),
            "the Claude account has no API credits left; add credits in the Claude Console",
        ),
    ],
    ids=["bad-key", "overloaded", "no-connection", "no-credits"],
)
def test_api_errors_fall_back_to_labelled_extracts(client, alice, corpus, claude, respond, reason):
    claude(respond)
    ev = ask(client, alice, "How many unused leave days can be carried into the next year?")

    assert ev["text"].startswith(f"AI answer unavailable: {reason}.")
    assert "showing extracts" in ev["text"]
    assert "done" in ev  # the fallback answer is saved
    assert "sk-ant-test" not in json.dumps(ev)


def test_failure_mid_answer_reports_error_instead_of_saving_half(client, alice, corpus, claude):
    claude(streamed("Up to 5 days ", "may be", fail_after=1))
    ev = ask(client, alice, "How many unused leave days can be carried into the next year?")

    assert ev["text"] == "Up to 5 days "
    assert ev["error"][0]["code"] == "service_unavailable"
    assert "done" not in ev
    msgs = client.get(
        f"/api/v1/chat/conversations/{ev['conversation_id']}/messages", headers=alice.headers
    ).json()
    assert [m["role"] for m in msgs] == ["user"]


def test_llm_switched_off_uses_extracts(client, alice, corpus):
    assert get_settings().llm_enabled is False  # the test default
    ev = ask(client, alice, "How many unused leave days can be carried into the next year?")
    assert ev["text"].startswith("Here is what your documents say (LLM disabled")


def test_missing_credentials_maps_to_clear_reason():
    # The SDK raises TypeError when it can resolve no key, token or `ant` profile.
    assert llm._reason(TypeError("Could not resolve authentication method")) == (
        "no Claude credentials are configured on the server"
    )


def test_refusal_is_reported(client, alice, corpus, claude):
    claude(streamed("", stop_reason="refusal"))
    ev = ask(client, alice, "How many unused leave days can be carried into the next year?")
    assert "I can't help with that request." in ev["text"]


# --- Citations ------------------------------------------------------------------------------


def test_citations_match_the_sources_sent_to_claude(client, alice, corpus, claude):
    fake = claude(streamed("See [1] and [2]."))
    ev = ask(client, alice, COMPARE)
    sent = fake.sources_sent
    titles = {
        corpus["handbook"]: "NEXUS_Demo_Employee_Handbook.md",
        corpus["report"]: "NEXUS_Demo_Q3_Operations_Report.md",
    }

    citations = ev["citations"][0]
    assert [c["index"] for c in citations] == list(range(1, len(citations) + 1))
    for c in citations:
        assert c["title"] == titles[c["document_id"]]
        # Source n in the prompt is citation n: same document, same chunk, same text.
        opening = f'<source index="{c["index"]}" title="{c["title"]}" chunk="{c["chunk"]}">'
        assert opening in sent
        body = sent.split(opening, 1)[1].split("</source>", 1)[0]
        assert body.strip().startswith(c["snippet"][:60].strip().replace("&", "&amp;"))
    saved = client.get(
        f"/api/v1/chat/conversations/{ev['conversation_id']}/messages", headers=alice.headers
    ).json()
    assert saved[-1]["citations"] == citations


def test_pdf_citations_carry_page_numbers(client, alice, claude):
    from test_pdf import make_pdf

    pdf = make_pdf("Expense claims are due within 30 days.", "Laptops are refreshed every 3 years.")
    client.post(
        "/api/v1/documents",
        headers=alice.headers,
        files={"file": ("policies.pdf", pdf, "application/pdf")},
    )
    fake = claude(streamed("Every 3 years [1]."))
    ev = ask(client, alice, "How often are laptops refreshed?")
    top = ev["citations"][0][0]
    assert top["page"] == 2 and top["title"] == "policies.pdf"
    assert '<source index="1" title="policies.pdf" page="2"' in fake.sources_sent


def test_sources_never_cross_organizations(client, alice, bob, corpus, claude):
    upload(client, bob, "bob-security.md", "Bob's secret security finding: 99 inactive accounts.")
    fake = claude(streamed("ok [1]."))
    ev = ask(client, alice, "Which security findings mention inactive accounts?")
    assert all(c["document_id"] in corpus.values() for c in ev["citations"][0])
    assert "Bob's secret" not in fake.sources_sent


# --- The API key stays on the server --------------------------------------------------------


def test_api_key_is_backend_only(client, alice, corpus, claude, monkeypatch):
    secret = "sk-ant-api03-SERVER-ONLY-SECRET"
    monkeypatch.setattr(get_settings(), "anthropic_api_key", SecretStr(secret))
    llm.get_client.cache_clear()
    client_ = llm.get_client.__wrapped__()  # build a client the way production does
    assert client_.api_key == secret
    assert secret not in repr(get_settings())

    fake = claude(streamed("ok [1]."))
    ev = ask(client, alice, COMPARE)
    bodies = [json.dumps(ev)]
    for path in ("/api/v1/auth/me", "/api/v1/settings", "/api/v1/documents"):
        bodies.append(client.get(path, headers=alice.headers).text)
    assert all(secret not in b for b in bodies)
    assert all("sk-ant" not in json.dumps(r) for r in fake.requests)  # never in a prompt


# --- Existing databases gain the page column ------------------------------------------------


def test_init_db_adds_page_column_to_existing_chunks_table():
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE chunks DROP COLUMN page"))
    assert "page" not in {c["name"] for c in inspect(engine).get_columns("chunks")}
    init_db()
    assert "page" in {c["name"] for c in inspect(engine).get_columns("chunks")}

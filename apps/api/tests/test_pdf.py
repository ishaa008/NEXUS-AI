from conftest import upload


def make_pdf(text: str) -> bytes:
    """Build a minimal one-page PDF with a text layer (no extra dependencies)."""
    content = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1,
        xref,
    )
    return bytes(out)


def _upload_bytes(client, acct, name, data, mime):
    return client.post(
        "/api/v1/documents", headers=acct.headers, files={"file": (name, data, mime)}
    )


def test_pdf_upload_is_ingested_and_searchable(client, alice):
    pdf = make_pdf("Quarterly revenue grew 18 percent driven by robotics sales.")
    r = _upload_bytes(client, alice, "q3-report.pdf", pdf, "application/pdf")
    assert r.status_code == 202, r.text
    doc = client.get(f"/api/v1/documents/{r.json()['id']}", headers=alice.headers).json()
    assert doc["status"] == "ready", doc["error"]
    hits = client.get(
        "/api/v1/search", params={"q": "revenue growth"}, headers=alice.headers
    ).json()
    assert hits and hits[0]["title"] == "q3-report.pdf"


def test_unreadable_pdf_fails_with_message_and_can_be_retried(client, alice):
    junk = b"%PDF-1.4\nnot really a pdf"
    first = _upload_bytes(client, alice, "broken.pdf", junk, "application/pdf").json()
    doc = client.get(f"/api/v1/documents/{first['id']}", headers=alice.headers).json()
    assert doc["status"] == "failed" and doc["error"]
    # Same bytes again: replaces the failed copy instead of a 409 duplicate error.
    again = _upload_bytes(client, alice, "broken.pdf", junk, "application/pdf")
    assert again.status_code == 202
    titles = [d["title"] for d in client.get("/api/v1/documents", headers=alice.headers).json()]
    assert titles.count("broken.pdf") == 1


def test_duplicate_of_ready_document_still_rejected(client, alice):
    upload(client, alice, "a.md", "Some text about onboarding buddies.")
    dup = _upload_bytes(client, alice, "b.md", b"Some text about onboarding buddies.", "text/plain")
    assert dup.status_code == 409

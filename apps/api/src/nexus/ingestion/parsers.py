import html
import io
import re

from pypdf import PdfReader
from pypdf.errors import PdfReadError

from nexus.core.errors import AppError

SUPPORTED_TYPES = {
    "text/plain",
    "text/markdown",
    "text/html",
    "application/pdf",
}

_EXT_TO_MIME = {
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".markdown": "text/markdown",
    ".html": "text/html",
    ".htm": "text/html",
    ".pdf": "application/pdf",
}


def detect_mime(filename: str, declared: str | None) -> str:
    lower = filename.lower()
    for ext, mime in _EXT_TO_MIME.items():
        if lower.endswith(ext):
            return mime
    if declared in SUPPORTED_TYPES:
        return declared
    raise AppError(
        f"Unsupported file type for {filename!r}", code="unsupported_type", status_code=415
    )


def _html_to_text(raw: str) -> str:
    raw = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", raw)
    raw = re.sub(r"(?i)<br\s*/?>|</p>|</h[1-6]>|</li>|</div>", "\n", raw)
    raw = re.sub(r"<[^>]+>", " ", raw)
    return html.unescape(raw)


def _pdf_pages(data: bytes) -> list[str]:
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise ValueError("PDF is password-protected")
        pages = [page.extract_text() or "" for page in reader.pages]
    except PdfReadError as exc:
        raise ValueError(f"Could not read PDF: {exc}") from exc
    if not any(p.strip() for p in pages):
        raise ValueError("PDF has no extractable text (it may be a scanned image)")
    return pages


def _normalize(text: str) -> str:
    text = text.replace("\r\n", "\n")
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def extract_pages(data: bytes, mime: str) -> list[tuple[int | None, str]]:
    """Return (page_number, text) pairs. PDFs give one entry per non-empty page (1-based);
    other formats give a single entry with page None."""
    if mime == "application/pdf":
        pages = [(i, _normalize(t)) for i, t in enumerate(_pdf_pages(data), start=1)]
        return [(n, t) for n, t in pages if t]
    text = data.decode("utf-8", errors="replace")
    if mime == "text/html":
        text = _html_to_text(text)
    text = _normalize(text)
    return [(None, text)] if text else []


def extract_text(data: bytes, mime: str) -> str:
    return "\n\n".join(t for _, t in extract_pages(data, mime))

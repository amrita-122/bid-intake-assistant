"""Loading bid documents (PDF, .eml, .txt, pasted text) into a common shape."""

from __future__ import annotations

import base64
import email
import email.policy
import io
import os
import re
from dataclasses import dataclass, field

from pypdf import PdfReader

# Per-request limits. The first-party Claude API accepts requests up to 128 MB and 600 PDF pages;
# other platforms (e.g. Azure) can be lower, so the byte cap is configurable. PDFs travel
# base64-encoded (+33%), so raw bytes must stay well under the request limit. A package over
# these is read in batches (batching.py), not rejected.
MAX_PACKAGE_BYTES = int(os.environ.get("BID_INTAKE_MAX_PACKAGE_MB", "90")) * 1024 * 1024
MAX_PDF_PAGES = 600
# Whole-package caps, read in batches. They bound the cost of one upload: at roughly 3-5k
# tokens a page, 1,200 pages is about 5M input tokens.
MAX_TOTAL_BYTES = int(os.environ.get("BID_INTAKE_MAX_TOTAL_MB", "400")) * 1024 * 1024
MAX_TOTAL_PAGES = int(os.environ.get("BID_INTAKE_MAX_TOTAL_PAGES", "1200"))
MAX_PDF_BYTES = MAX_TOTAL_BYTES
# A PDF page with less extracted text than this is treated as scanned (an image of text, or a
# drawing). Claude still reads it visually; only the automatic quote check cannot.
SCANNED_PAGE_CHARS = 30


@dataclass
class SourceDoc:
    title: str
    kind: str  # "pdf" | "text"
    data: bytes = b""  # raw PDF bytes (pdf only)
    text: str = ""  # full text (text docs) or extracted text (pdf)
    pages: list[str] = field(default_factory=list)  # per-page text for PDFs

    @property
    def has_text_layer(self) -> bool:
        return any(p.strip() for p in self.pages) if self.kind == "pdf" else bool(self.text.strip())

    @property
    def scanned_pages(self) -> list[int]:
        """1-based numbers of PDF pages with (almost) no text layer."""
        if self.kind != "pdf":
            return []
        return [i + 1 for i, p in enumerate(self.pages) if len(p.strip()) < SCANNED_PAGE_CHARS]

    def is_scanned(self, page: int | None) -> bool:
        return page is not None and page in self.scanned_pages

    def to_content_block(self, citations: bool = False) -> dict:
        if self.kind == "pdf":
            source = {
                "type": "base64",
                "media_type": "application/pdf",
                "data": base64.standard_b64encode(self.data).decode("ascii"),
            }
        else:
            source = {"type": "text", "media_type": "text/plain", "data": self.text}
        block: dict = {"type": "document", "source": source, "title": self.title}
        if citations:
            block["citations"] = {"enabled": True}
        return block


class DocumentError(ValueError):
    pass


def load_pdf(title: str, data: bytes) -> SourceDoc:
    if len(data) > MAX_PDF_BYTES:
        raise DocumentError(f"{title} is {len(data) / 1e6:.1f} MB; the limit is {MAX_PDF_BYTES / 1e6:.0f} MB.")
    try:
        reader = PdfReader(io.BytesIO(data))
        pages = [(p.extract_text() or "") for p in reader.pages]
    except Exception as exc:  # pypdf raises many error types for damaged files
        raise DocumentError(f"Could not read {title} as a PDF: {exc}") from exc
    if len(pages) > MAX_TOTAL_PAGES:
        raise DocumentError(f"{title} has {len(pages)} pages; the limit is {MAX_TOTAL_PAGES}.")
    return SourceDoc(title=title, kind="pdf", data=data, pages=pages, text="\n".join(pages))


def load_eml(title: str, data: bytes) -> SourceDoc:
    msg = email.message_from_bytes(data, policy=email.policy.default)
    header = "\n".join(f"{h}: {msg[h]}" for h in ("From", "To", "Cc", "Date", "Subject") if msg[h])
    body_part = msg.get_body(preferencelist=("plain", "html"))
    body = body_part.get_content() if body_part else ""
    if body_part is not None and body_part.get_content_type() == "text/html":
        body = re.sub(r"<[^>]+>", " ", body)
    return SourceDoc(title=title, kind="text", text=f"{header}\n\n{body}".strip())


def load_text(title: str, text: str) -> SourceDoc:
    return SourceDoc(title=title, kind="text", text=text.strip())


def check_package(docs: list[SourceDoc]) -> None:
    """Reject a package over the whole-package caps, once, before any API call.

    Each file can be under its own limit while the set of files is not. Packages over the
    per-request limits but under these caps are read in batches.
    """
    total_bytes = sum(len(d.data) if d.kind == "pdf" else len(d.text.encode()) for d in docs)
    total_pages = sum(len(d.pages) for d in docs if d.kind == "pdf")
    if total_bytes > MAX_TOTAL_BYTES:
        raise DocumentError(
            f"The package is {total_bytes / 1e6:.1f} MB; the limit is {MAX_TOTAL_BYTES / 1e6:.0f} MB in total. "
            "Split it (for example, specs first, drawings separately)."
        )
    if total_pages > MAX_TOTAL_PAGES:
        raise DocumentError(f"The package has {total_pages} PDF pages; the limit is {MAX_TOTAL_PAGES} in total.")


def load_upload(filename: str, data: bytes) -> SourceDoc:
    lower = filename.lower()
    if lower.endswith(".pdf"):
        return load_pdf(filename, data)
    if lower.endswith(".eml"):
        return load_eml(filename, data)
    if lower.endswith((".txt", ".md")):
        return load_text(filename, data.decode("utf-8", errors="replace"))
    raise DocumentError(f"Unsupported file type: {filename} (use PDF, EML or TXT).")

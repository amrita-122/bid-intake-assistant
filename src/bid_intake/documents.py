"""Loading bid documents (PDF, .eml, .txt, pasted text) into a common shape."""

from __future__ import annotations

import base64
import email
import email.policy
import io
import re
from dataclasses import dataclass, field

from pypdf import PdfReader

MAX_PDF_BYTES = 30 * 1024 * 1024  # API request limit is 32 MB total
MAX_PDF_PAGES = 600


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
        raise DocumentError(f"{title} is {len(data) / 1e6:.1f} MB; the limit is {MAX_PDF_BYTES / 1e6:.0f} MB per request.")
    try:
        reader = PdfReader(io.BytesIO(data))
        pages = [(p.extract_text() or "") for p in reader.pages]
    except Exception as exc:  # pypdf raises many error types for damaged files
        raise DocumentError(f"Could not read {title} as a PDF: {exc}") from exc
    if len(pages) > MAX_PDF_PAGES:
        raise DocumentError(f"{title} has {len(pages)} pages; the limit is {MAX_PDF_PAGES}.")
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


def load_upload(filename: str, data: bytes) -> SourceDoc:
    lower = filename.lower()
    if lower.endswith(".pdf"):
        return load_pdf(filename, data)
    if lower.endswith(".eml"):
        return load_eml(filename, data)
    if lower.endswith((".txt", ".md")):
        return load_text(filename, data.decode("utf-8", errors="replace"))
    raise DocumentError(f"Unsupported file type: {filename} (use PDF, EML or TXT).")

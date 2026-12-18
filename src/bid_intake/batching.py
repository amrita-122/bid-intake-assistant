"""Packages too big for one request: split them into batches, then merge the summaries.

One request can carry 600 PDF pages, but each page costs roughly 1,500-3,000 text tokens
plus up to about 1,600 image tokens, so a dense package fills the context window long
before that. Batches are therefore capped at BID_INTAKE_BATCH_PAGES pages (150 by default)
and at the per-request byte limit.

How a big package is read:
1. Long PDFs are cut into page ranges ("Spec.pdf [pp. 151-300]"). Emails and other text
   documents are small and often carry the latest changes, so every batch gets all of them.
2. Each batch is extracted on its own.
3. Each source reference is mapped back to the original document and page, so the quote
   check runs against the original files.
4. The batch summaries are merged mechanically (lists joined, duplicates dropped), then one
   text-only call reconciles them into one summary (see extractor.extract_bid).
"""

from __future__ import annotations

import io
import os
import re
from dataclasses import dataclass

from pypdf import PdfReader, PdfWriter

from .documents import MAX_PACKAGE_BYTES, SourceDoc
from .schema import BidFit, BidSummary, SourceRef

BATCH_PAGES = int(os.environ.get("BID_INTAKE_BATCH_PAGES", "150"))


@dataclass
class Part:
    doc: SourceDoc  # what is sent to the model
    original: str  # title of the document it came from
    offset: int = 0  # pages before this part in the original


def _doc_bytes(d: SourceDoc) -> int:
    return len(d.data) if d.kind == "pdf" else len(d.text.encode())


def needs_batching(docs: list[SourceDoc], max_pages: int | None = None, max_bytes: int | None = None) -> bool:
    max_pages, max_bytes = max_pages or BATCH_PAGES, max_bytes or MAX_PACKAGE_BYTES
    pages = sum(len(d.pages) for d in docs if d.kind == "pdf")
    return pages > max_pages or sum(_doc_bytes(d) for d in docs) > max_bytes


def _page_range_pdf(data: bytes, start: int, end: int) -> bytes:
    reader = PdfReader(io.BytesIO(data))
    writer = PdfWriter()
    for i in range(start, end):
        writer.add_page(reader.pages[i])
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def split_doc(doc: SourceDoc, max_pages: int | None = None) -> list[Part]:
    max_pages = max_pages or BATCH_PAGES
    if doc.kind != "pdf" or len(doc.pages) <= max_pages:
        return [Part(doc, doc.title)]
    parts = []
    for start in range(0, len(doc.pages), max_pages):
        end = min(start + max_pages, len(doc.pages))
        title = f"{doc.title} [pp. {start + 1}-{end}]"
        chunk = SourceDoc(title=title, kind="pdf", data=_page_range_pdf(doc.data, start, end),
                          pages=doc.pages[start:end], text="\n".join(doc.pages[start:end]))
        parts.append(Part(chunk, doc.title, start))
    return parts


def plan_batches(
    docs: list[SourceDoc], max_pages: int | None = None, max_bytes: int | None = None
) -> list[list[Part]]:
    """Pack PDF parts into batches under both limits; every batch also gets all text documents."""
    max_pages, max_bytes = max_pages or BATCH_PAGES, max_bytes or MAX_PACKAGE_BYTES
    texts = [Part(d, d.title) for d in docs if d.kind != "pdf"]
    text_bytes = sum(_doc_bytes(p.doc) for p in texts)
    batches: list[list[Part]] = []
    current: list[Part] = []
    pages = size = 0
    for d in docs:
        if d.kind != "pdf":
            continue
        for part in split_doc(d, max_pages):
            n, b = len(part.doc.pages), _doc_bytes(part.doc)
            if current and (pages + n > max_pages or size + b + text_bytes > max_bytes):
                batches.append(current)
                current, pages, size = [], 0, 0
            current.append(part)
            pages, size = pages + n, size + b
    if current or not batches:
        batches.append(current)
    return [b + texts for b in batches]


def _norm(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", text.lower()))


def remap_refs(summary: BidSummary, batch: list[Part]) -> BidSummary:
    """Point every source back at the original document title and page number."""
    by_title = {p.doc.title: p for p in batch}
    by_original = {p.original: p for p in batch}  # one part per original document per batch
    for ref in summary.all_sources():
        part = by_title.get(ref.document) or by_original.get(ref.document)
        if part is None:  # the model shortened or reworded the title
            low = ref.document.lower()
            part = next((p for p in batch if p.original.lower() in low or low in p.original.lower()), None)
        if part is None:
            continue
        ref.document = part.original
        if ref.page is not None and part.doc.kind == "pdf":
            ref.page += part.offset
    return summary


def _ref_key(ref: SourceRef | None) -> tuple:
    return (ref.document, ref.page, _norm(ref.quote)) if ref else ()


def _dedupe(items: list, key) -> list:
    seen, out = set(), []
    for item in items:
        k = key(item)
        if k in seen:
            continue
        seen.add(k)
        out.append(item)
    return out


SCALARS = ("project_number", "owner", "issuer", "location", "project_type", "solicitation_type",
           "submission_method", "bid_validity", "estimated_steel_tonnage")


def merge_summaries(summaries: list[BidSummary]) -> BidSummary:
    """Join batch summaries without a model call: first stated value wins, lists are deduplicated.

    This is the fallback result, and the input to the reconcile call in the extractor.
    """
    first = summaries[0]
    data = first.model_dump()
    for name in SCALARS:
        data[name] = next((getattr(s, name) for s in summaries if getattr(s, name)), None)
    data["project_name"] = next((s.project_name for s in summaries if s.project_name.strip()), first.project_name)
    data["executive_summary"] = " ".join(s.executive_summary for s in summaries if s.executive_summary)

    def joined(field: str) -> list:
        return [item for s in summaries for item in getattr(s, field)]

    data["key_dates"] = _dedupe(joined("key_dates"), lambda x: (x.category, x.date, x.time, _norm(x.label)))
    data["scope_items"] = _dedupe(joined("scope_items"), lambda x: (_norm(x.item), x.status))
    data["requirements"] = _dedupe(joined("requirements"), lambda x: _norm(x.requirement) or _ref_key(x.source))
    data["key_facts"] = _dedupe(joined("key_facts"), lambda x: (x.key, _norm(x.value)))
    data["risks"] = _dedupe(joined("risks"), lambda x: _norm(x.title))
    data["conflicts"] = _dedupe(joined("conflicts"), lambda x: (_norm(x.topic), _norm(x.details)))
    data["evaluation_criteria"] = _dedupe(joined("evaluation_criteria"), lambda x: _norm(x.criterion))
    data["contacts"] = _dedupe(joined("contacts"), lambda x: (x.email or "").lower() or _norm(x.name))
    data["clarification_questions"] = _dedupe(joined("clarification_questions"), lambda x: _norm(x.question))
    for key in ("key_dates", "scope_items", "requirements", "key_facts", "risks", "conflicts",
                "evaluation_criteria", "contacts", "clarification_questions"):
        data[key] = [x.model_dump() for x in data[key]]
    # Conservative: the package is only as good a fit as its weakest part says.
    data["bid_fit"] = BidFit(
        score=min(s.bid_fit.score for s in summaries),
        rationale=" ".join(s.bid_fit.rationale for s in summaries),
        positives=list(dict.fromkeys(p for s in summaries for p in s.bid_fit.positives)),
        concerns=list(dict.fromkeys(c for s in summaries for c in s.bid_fit.concerns)),
    ).model_dump()
    merged = BidSummary.model_validate(data)
    merged.profile = first.profile
    return merged

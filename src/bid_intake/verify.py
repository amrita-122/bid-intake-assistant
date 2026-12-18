"""Grounding check: confirm each quoted source actually appears in the documents.

LLM output can look right and still be wrong. Every SourceRef carries a
verbatim quote; this module searches the extracted document text for it and
marks the reference verified / partial / unverified. If the quote is found on a
different page than the model claimed, `verified_page` records the real one.
"""

from __future__ import annotations

import re

from .documents import SourceDoc
from .schema import BidSummary, SourceRef

_WORD = re.compile(r"[a-z0-9]+")


def _tokens(text: str) -> list[str]:
    return _WORD.findall(text.lower())


def _ngram_overlap(quote: list[str], haystack: list[str], n: int = 3) -> float:
    if len(quote) < n:
        hay = " ".join(haystack)
        return 1.0 if " ".join(quote) in hay else 0.0
    q = {tuple(quote[i : i + n]) for i in range(len(quote) - n + 1)}
    h = {tuple(haystack[i : i + n]) for i in range(len(haystack) - n + 1)}
    return len(q & h) / len(q)


def _match(quote: str, text: str) -> float:
    q, h = _tokens(quote), _tokens(text)
    if not q or not h:
        return 0.0
    if " ".join(q) in " ".join(h):
        return 1.0
    return _ngram_overlap(q, h)


def _find_doc(name: str, docs: list[SourceDoc]) -> SourceDoc | None:
    for d in docs:
        if d.title == name:
            return d
    lowered = name.lower()
    for d in docs:
        if d.title.lower() in lowered or lowered in d.title.lower():
            return d
    return None


def verify_ref(ref: SourceRef, docs: list[SourceDoc]) -> SourceRef:
    doc = _find_doc(ref.document, docs)
    if doc is None:
        ref.verification = "unverified"
        return ref
    if not doc.has_text_layer:  # scanned drawings etc. - the model read them visually
        ref.verification = "not_checkable"
        return ref

    if doc.kind == "pdf":
        # Check the claimed page first, then every page.
        best_score, best_page = 0.0, None
        claimed = ref.page - 1 if ref.page and 0 < ref.page <= len(doc.pages) else None
        order = ([claimed] if claimed is not None else []) + [i for i in range(len(doc.pages)) if i != claimed]
        for i in order:
            score = _match(ref.quote, doc.pages[i])
            if score > best_score:
                best_score, best_page = score, i + 1
            if score == 1.0:
                break
        ref.verified_page = best_page if best_score >= 0.5 else None
    else:
        best_score = _match(ref.quote, doc.text)

    if best_score < 0.5 and doc.is_scanned(ref.page):
        # The quote is from a scanned page of an otherwise text PDF: Claude read the page image,
        # but there is no text here to check it against. That is not the same as "not found".
        ref.verification = "not_checkable"
        return ref
    ref.verification = "verified" if best_score >= 0.9 else "partial" if best_score >= 0.5 else "unverified"
    return ref


def verify_summary(summary: BidSummary, docs: list[SourceDoc]) -> dict[str, int]:
    counts = {"verified": 0, "partial": 0, "unverified": 0, "not_checkable": 0}
    for ref in summary.all_sources():
        verify_ref(ref, docs)
        counts[ref.verification] = counts.get(ref.verification, 0) + 1
    # Pages the quote check cannot read, reported so a person knows what was taken on trust.
    counts["scanned_pages"] = sum(len(d.scanned_pages) for d in docs)
    return counts

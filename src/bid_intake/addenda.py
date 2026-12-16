"""Addenda: recognise follow-up documents for a bid we already have, and report what changed.

Bid packages change after they are issued. A GC or buyer sends "Addendum 2" that moves the
closing date, adds a requirement or answers a question. Treating that as a new bid would split
the history and hide the change, so:

1. `match_bid` links incoming documents to a stored bid by its project/RFP number (exact,
   deterministic), or by its project name when the text also says "addendum".
2. The app re-extracts the whole package (original documents + addendum) so the summary is
   always the current picture, and keeps the previous summary as a version.
3. `diff` compares the previous and new summaries and lists the changes an estimator cares
   about. Each change carries the quote it came from, so it is checked like everything else.

The diff is deliberately conservative. Model wording varies between runs, so free-text items
(requirements, scope, risks) are reported as new only when their quote comes from one of the
addendum's own documents. Dates, key facts and the fit score are compared field by field.
"""

from __future__ import annotations

import re

from .documents import SourceDoc
from .schema import BidSummary, SourceRef

_ADDENDUM = re.compile(r"\baddend(?:um|a)\b\.?\s*(?:no\.?|number|#)?\s*(\d{1,3})?", re.I)


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (text or "").lower())


def addendum_number(text: str) -> int | None:
    """The highest addendum number mentioned ("Addendum 2", "Addendum No. 3"); 0 if unnumbered; None if none."""
    found = [int(m.group(1)) if m.group(1) else 0 for m in _ADDENDUM.finditer(text or "")]
    return max(found) if found else None


def package_text(docs: list[SourceDoc], subject: str = "", pages: int = 3) -> str:
    """Where to look for a project number: the subject, emails, and the first pages of each PDF."""
    parts = [subject]
    for d in docs:
        parts.append(" ".join(d.pages[:pages]) if d.kind == "pdf" else d.text)
    return "\n".join(parts)


def match_bid(text: str, candidates: list[dict]) -> str | None:
    """Return the id of the stored bid these documents belong to, or None for a new bid.

    `candidates` are dicts with id, project_number and project_name, newest first.
    """
    hay = _norm(text)
    if not hay:
        return None
    for c in candidates:
        num = _norm(c.get("project_number") or "")
        if len(num) >= 4 and num in hay:
            return c["id"]
    if addendum_number(text) is None:
        return None
    for c in candidates:
        name = _norm(c.get("project_name") or "")
        if len(name) >= 12 and name in hay:
            return c["id"]
    return None


def new_documents(existing: list[SourceDoc], incoming: list[SourceDoc]) -> list[SourceDoc]:
    """Drop incoming documents we already have (same title and same content)."""
    seen = {(d.title, d.data if d.kind == "pdf" else _norm(d.text)) for d in existing}
    return [d for d in incoming if (d.title, d.data if d.kind == "pdf" else _norm(d.text)) not in seen]


# ---------- diff ----------


def _ref(ref: SourceRef | None) -> dict | None:
    if ref is None:
        return None
    return {"document": ref.document, "page": ref.page, "quote": ref.quote, "verification": ref.verification}


def _when(d) -> str | None:
    if not d or not d.date:
        return None
    return d.date + (f" {d.time}" if d.time else "")


def _date_key(d) -> str:
    # One date per category is the common case (bid_due, site_visit...); "other" needs its label.
    return d.category if d.category != "other" else f"other:{_norm(d.label)}"


def _from_new(ref: SourceRef | None, new_titles: set[str]) -> bool:
    return bool(ref) and ref.document in new_titles


def diff(old: BidSummary, new: BidSummary, new_titles: set[str] | list[str]) -> list[dict]:
    new_titles = set(new_titles)
    changes: list[dict] = []

    def add(section: str, kind: str, item: str, before=None, after=None, source: SourceRef | None = None):
        changes.append({"section": section, "kind": kind, "item": item, "before": before, "after": after,
                        "source": _ref(source)})

    # Dates: compare by category, so "Tender closing" moving from Jan 21 to Jan 28 is one change.
    old_dates = {_date_key(d): d for d in old.key_dates}
    new_dates = {_date_key(d): d for d in new.key_dates}
    for k, nd in new_dates.items():
        od = old_dates.get(k)
        if od is None:
            if nd.date:
                add("key_dates", "added", nd.label, None, _when(nd), nd.source)
        elif _when(od) != _when(nd) and (nd.date or od.date):
            add("key_dates", "changed", nd.label, _when(od), _when(nd), nd.source)
        elif od.mandatory != nd.mandatory:
            add("key_dates", "changed", nd.label, "mandatory" if od.mandatory else "optional",
                "mandatory" if nd.mandatory else "optional", nd.source)
    for k, od in old_dates.items():
        if k not in new_dates and od.date and k != "addenda":
            add("key_dates", "removed", od.label, _when(od), None, od.source)

    # Key facts: compare by key.
    old_facts = {f.key: f for f in old.key_facts}
    for f in new.key_facts:
        of = old_facts.get(f.key)
        if of is None:
            if _from_new(f.source, new_titles):
                add("key_facts", "added", f.label, None, f.value, f.source)
        elif _norm(of.value) != _norm(f.value) and _from_new(f.source, new_titles):
            add("key_facts", "changed", f.label, of.value, f.value, f.source)

    # Free-text items: new only if grounded in an addendum document.
    for r in new.requirements:
        if _from_new(r.source, new_titles):
            add("requirements", "added", r.requirement, None, "mandatory" if r.mandatory else "optional", r.source)
    old_scope = {_norm(x.item): x for x in old.scope_items}
    for x in new.scope_items:
        before = old_scope.get(_norm(x.item))
        if before is not None and before.status != x.status:
            add("scope_items", "changed", x.item, before.status, x.status, x.source)
        elif before is None and _from_new(x.source, new_titles):
            add("scope_items", "added", x.item, None, x.status, x.source)
    for r in new.risks:
        if _from_new(r.source, new_titles):
            add("risks", "added", r.title, None, r.severity, r.source)

    old_topics = {_norm(c.topic) for c in old.conflicts}
    for c in new.conflicts:
        if _norm(c.topic) not in old_topics:
            add("conflicts", "added", c.topic, None, c.likely_current, next(iter(c.sources), None))

    if old.bid_fit.score != new.bid_fit.score:
        add("bid_fit", "changed", "Bid fit score", f"{old.bid_fit.score}/5", f"{new.bid_fit.score}/5")
    return changes


def describe(change: dict) -> str:
    """One line for Teams cards and logs."""
    item, before, after = change["item"], change["before"], change["after"]
    if change["kind"] == "changed":
        return f"{item}: {before} → {after}"
    if change["kind"] == "removed":
        return f"{item} removed (was {before})"
    return f"New: {item}" + (f" ({after})" if after and change["section"] in ("key_dates", "key_facts") else "")

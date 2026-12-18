"""Power Automate integration.

A cloud flow ("When a new email arrives" -> HTTP -> SharePoint / Outlook / Teams) posts the
email and its attachments here. Extraction can take several minutes on a large tender, which
is longer than Power Automate waits for a synchronous HTTP response (~2 minutes). So this
uses the asynchronous request-reply pattern that Power Automate's HTTP action follows
natively:

    POST /api/flow/intake          -> 202 Accepted, Location: /api/flow/jobs/{id}
    GET  /api/flow/jobs/{id}       -> 202 while running, 200 with the result when done

Jobs are keyed by the Outlook message id, so a retried or duplicated flow run returns the
same job instead of paying for a second extraction.

The finished result is shaped for the flow's next actions: an Excel file to save to
SharePoint, calendar events for Outlook, and a Teams Adaptive Card with Bid / No-bid
buttons. The estimator's decision is posted back to /api/flow/bids/{id}/decision.
"""

from __future__ import annotations

import base64
import binascii
import datetime as dt
import hmac
import html
import json
import os
import re
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Callable, Literal

from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator

from . import addenda, profiles, store
from .calendar_export import build_ics
from .documents import DocumentError, SourceDoc, load_text, load_upload
from .excel_export import build_workbook
from .schema import BidSummary

_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="flow")
POLL_SECONDS = 15
SUPPORTED = (".pdf", ".eml", ".txt")


# ---------- request models (field names match the Outlook connector's output) ----------


class FlowAttachment(BaseModel):
    model_config = ConfigDict(extra="ignore")
    name: str
    contentBytes: str = ""
    contentType: str | None = None
    isInline: bool = False


class FlowEmail(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)
    message_id: str | None = Field(default=None, description="Outlook message id; used to de-duplicate runs.")
    subject: str = ""
    sender: str = Field(default="", alias="from")
    received: str | None = None
    body: str = Field(default="", description="Email body, HTML or plain text.")
    attachments: list[FlowAttachment] = Field(default_factory=list)
    profile: str | None = Field(default=None, description="Trade profile, e.g. 'steel' or 'it_rfp'. Set per mailbox/folder in the flow.")

    @field_validator("attachments", mode="before")
    @classmethod
    def _parse_string(cls, v: object) -> object:
        # The flow designer can wrap a dynamic array in quotes, sending it as a JSON string.
        if isinstance(v, str):
            return json.loads(v) if v.strip() else []
        return v


class Decision(BaseModel):
    decision: Literal["bid", "no_bid"]
    decided_by: str = ""
    comments: str = ""


# ---------- auth ----------


def _check_key(key: str | None) -> None:
    expected = os.environ.get("BID_INTAKE_FLOW_KEY")
    if not expected:
        raise HTTPException(503, "Set BID_INTAKE_FLOW_KEY on the server to enable the Power Automate endpoints.")
    # Constant-time comparison, so response timing does not leak how much of a guess was right.
    if not key or not hmac.compare_digest(key.encode(), expected.encode()):
        raise HTTPException(401, "Missing or wrong X-API-Key header.")


def _base_url(request: Request) -> str:
    return (os.environ.get("BID_INTAKE_PUBLIC_URL") or str(request.base_url)).rstrip("/")


# ---------- email -> documents ----------


def html_to_text(body: str) -> str:
    if "<" not in body:
        return body.strip()
    body = re.sub(r"(?is)<(script|style|head)[^>]*>.*?</\1>", " ", body)
    body = re.sub(r"(?i)<br\s*/?>|</(p|div|tr|li|h\d)>", "\n", body)
    body = html.unescape(re.sub(r"<[^>]+>", " ", body))
    lines = (re.sub(r"[ \t\xa0]+", " ", ln).strip() for ln in body.splitlines())
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def email_to_docs(email: FlowEmail) -> tuple[list[SourceDoc], list[dict]]:
    """Turn the flow payload into source documents. Returns (docs, skipped attachments)."""
    docs: list[SourceDoc] = []
    skipped: list[dict] = []
    for a in email.attachments:
        if a.isInline or not a.name.lower().endswith(SUPPORTED):
            skipped.append({"name": a.name, "reason": "inline image" if a.isInline else "unsupported file type"})
            continue
        try:
            data = base64.b64decode(a.contentBytes, validate=True)
            docs.append(load_upload(a.name, data))
        except (binascii.Error, ValueError) as exc:  # DocumentError is a ValueError
            reason = str(exc) if isinstance(exc, DocumentError) else "attachment content is not valid base64"
            skipped.append({"name": a.name, "reason": reason})
    text = html_to_text(email.body)
    if text:
        header = "\n".join(
            f"{k}: {v}" for k, v in (("From", email.sender), ("Date", email.received), ("Subject", email.subject)) if v
        )
        title = f"Email - {email.subject}".strip(" -")[:120] or "Email"
        docs.append(load_text(title, f"{header}\n\n{text}"))
    return docs, skipped


# ---------- result shaping ----------


def _bid_due(s: BidSummary):
    return next((d for d in s.key_dates if d.category == "bid_due" and d.date), None)


def calendar_events(s: BidSummary) -> list[dict]:
    """Events for Outlook 'Create event (V4)'. Times are local to the tender (floating)."""
    events = []
    for d in s.key_dates:
        if not d.date:
            continue
        try:
            day = dt.date.fromisoformat(d.date)
            t = dt.time.fromisoformat(d.time) if d.time else dt.time(9, 0)
        except ValueError:
            continue
        start = dt.datetime.combine(day, t)
        notes = d.notes + ("" if d.time else "\n(No time stated in the documents; placeholder 9:00.)")
        events.append({
            "subject": f"{'[MANDATORY] ' if d.mandatory else ''}{d.label} - {s.project_name}",
            "start": start.isoformat(timespec="seconds"),
            "end": (start + dt.timedelta(minutes=30)).isoformat(timespec="seconds"),
            "category": d.category,
            "reminder_minutes": 2880 if d.category == "bid_due" else 60,
            "body": f"{notes.strip()}\nSource: {d.source.document}" + (f" p.{d.source.page}" if d.source.page else ""),
        })
    return events


def review_reasons(s: BidSummary, verification: dict, flags: list[dict] | None = None) -> list[str]:
    reasons = []
    if flags:
        reasons.append(f"{len(flags)} passage(s) that look like instructions to an AI (possible prompt injection)")
    if verification.get("unverified"):
        reasons.append(f"{verification['unverified']} quote(s) not found in the source")
    if verification.get("not_checkable"):
        scanned = verification.get("scanned_pages")
        reasons.append(f"{verification['not_checkable']} fact(s) from scanned pages"
                       + (f" ({scanned} page(s) read visually, not text-checked)" if scanned else ""))
    if s.conflicts:
        reasons.append(f"{len(s.conflicts)} conflict(s) between documents")
    if not _bid_due(s):
        reasons.append("no bid closing date found")
    return reasons


def adaptive_card(
    s: BidSummary, bid_id: str, verification: dict, base: str, flags: list[dict] | None = None,
    changes: list[dict] | None = None, addendum_label: str | None = None,
) -> dict:
    """Adaptive Card 1.4 for Teams 'Post adaptive card and wait for a response'."""
    due = _bid_due(s)
    days = (dt.date.fromisoformat(due.date) - dt.date.today()).days if due else None
    due_text = f"{due.date}{' ' + due.time if due.time else ''} ({days} days)" if due else "Not stated"
    checked = sum(verification.get(k, 0) for k in ("verified", "partial", "unverified"))
    high = [r for r in s.risks if r.severity == "high"]
    reasons = review_reasons(s, verification, flags)
    prof = profiles.get(s.profile)

    body: list[dict] = [
        {"type": "TextBlock", "text": f"{addendum_label} received" if addendum_label else "New bid request",
         "size": "Small", "weight": "Bolder", "color": "Warning" if addendum_label else "Accent"},
        {"type": "TextBlock", "text": s.project_name, "size": "Large", "weight": "Bolder", "wrap": True},
        {"type": "TextBlock", "text": " · ".join(x for x in (s.issuer, s.location) if x) or " ", "isSubtle": True, "wrap": True, "spacing": "None"},
        {"type": "FactSet", "facts": [
            {"title": "Bid closing", "value": due_text},
            {"title": "Bid fit", "value": f"{s.bid_fit.score}/5"},
            {"title": prof.headline_label, "value": profiles.headline(prof, s) or "Not stated"},
            {"title": "Submit via", "value": s.submission_method or "Not stated"},
            {"title": "Sources checked", "value": f"{verification.get('verified', 0)}/{checked} quotes verified"},
        ]},
    ]
    if addendum_label is not None:
        body.append({"type": "TextBlock", "text": "What changed", "weight": "Bolder", "spacing": "Medium"})
        lines = [addenda.describe(c) for c in (changes or [])] or ["No changes to dates, facts, scope or requirements."]
        body += [{"type": "TextBlock", "text": f"- {ln}", "wrap": True, "size": "Small", "spacing": "None"} for ln in lines[:8]]
        if len(lines) > 8:
            body.append({"type": "TextBlock", "text": f"…and {len(lines) - 8} more in the review page.", "isSubtle": True, "size": "Small"})
    else:
        body.append({"type": "TextBlock", "text": s.executive_summary, "wrap": True})
    if reasons:
        body.append({"type": "TextBlock", "text": "⚠ Needs review: " + "; ".join(reasons), "wrap": True, "color": "Warning", "weight": "Bolder"})
    for c in s.conflicts[:3]:
        body.append({"type": "TextBlock", "text": f"**Conflict - {c.topic}:** {c.likely_current}", "wrap": True, "size": "Small"})
    if high:
        body.append({"type": "TextBlock", "text": "High risks", "weight": "Bolder", "spacing": "Medium"})
        body += [{"type": "TextBlock", "text": f"- {r.title}", "wrap": True, "size": "Small", "spacing": "None"} for r in high[:4]]
    body.append({"type": "Input.Text", "id": "comments", "placeholder": "Comments (optional)", "isMultiline": True, "spacing": "Medium"})

    return {
        "type": "AdaptiveCard",
        "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
        "version": "1.4",
        "body": body,
        "actions": [
            {"type": "Action.Submit", "title": "✔ Bid", "style": "positive", "data": {"decision": "bid", "bid_id": bid_id}},
            {"type": "Action.Submit", "title": "✕ No bid", "style": "destructive", "data": {"decision": "no_bid", "bid_id": bid_id}},
            {"type": "Action.OpenUrl", "title": "Open review", "url": f"{base}/#bid={bid_id}"},
        ],
    }


def _slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "-", text).strip("-")[:60] or "bid"


def build_result(
    bid_id: str, s: BidSummary, verification: dict, skipped: list[dict], base: str,
    flags: list[dict] | None = None, run: dict | None = None, addendum: dict | None = None,
) -> dict:
    addendum = addendum or {}
    is_addendum = bool(addendum.get("is_addendum"))
    changes = addendum.get("changes") or []
    due = _bid_due(s)
    reasons = review_reasons(s, verification, flags)
    slug = _slug(s.project_name)
    return {
        "status": "processed",
        "bid_id": bid_id,
        # Addendum to a bid already in the register: update its SharePoint row (match on BidId)
        # instead of creating one, and post the "what changed" card.
        "is_addendum": is_addendum,
        "duplicate": bool(addendum.get("duplicate")),
        "addendum_label": addendum.get("addendum_label") if is_addendum else None,
        "changes": changes,
        "change_summary": "\n".join(addenda.describe(c) for c in changes),
        "project_name": s.project_name,
        "issuer": s.issuer,
        "location": s.location,
        "bid_due": due.date if due else None,
        "fit_score": s.bid_fit.score,
        "profile": s.profile,
        "tonnage": s.estimated_steel_tonnage,
        "headline": profiles.headline(profiles.get(s.profile), s),
        "executive_summary": s.executive_summary,
        "verification": verification,
        "needs_review": bool(reasons),
        "review_reasons": reasons,
        "conflict_count": len(s.conflicts),
        "high_risks": [r.title for r in s.risks if r.severity == "high"],
        "review_url": f"{base}/#bid={bid_id}",
        "folder_name": f"{due.date if due else 'no-date'} {slug}",
        "files": {
            "excel": {"name": f"{slug}-intake.xlsx", "contentBytes": base64.b64encode(build_workbook(s)).decode()},
            "ics": {"name": f"{slug}-dates.ics", "contentBytes": base64.b64encode(build_ics(s).encode()).decode()},
        },
        "calendar_events": calendar_events(s),
        "adaptive_card": adaptive_card(s, bid_id, verification, base, flags, changes,
                                       (addendum.get("addendum_label") or "Addendum") if is_addendum else None),
        "skipped_attachments": skipped,
        "injection_flags": flags or [],
        "cost_usd": (run or {}).get("cost_usd"),
        "duration_s": (run or {}).get("duration_s"),
    }


# ---------- background job ----------


def _process(
    job_id: str, docs: list[SourceDoc], skipped: list[dict], base: str, run: Callable,
    profile: str | None = None, subject: str = "",
) -> None:
    try:
        out = run(docs, profile, subject)  # app._run: extract + verify + save (or addendum); returns the stored bid
        s = BidSummary.model_validate(out["summary"])
        result = build_result(out["id"], s, out["verification"], skipped, base, out.get("flags"), out.get("run"), out)
        store.finish_job(job_id, "done", result)
    except HTTPException as exc:
        store.finish_job(job_id, "failed", {"status": "failed", "error": str(exc.detail)})
    except Exception as exc:  # report anything else to the flow instead of hanging it
        store.finish_job(job_id, "failed", {"status": "failed", "error": f"{type(exc).__name__}: {exc}"})


def _accepted(job_id: str, base: str, status: str) -> JSONResponse:
    return JSONResponse(
        {"status": status, "job_id": job_id},
        status_code=202,
        headers={"Location": f"{base}/api/flow/jobs/{job_id}", "Retry-After": str(POLL_SECONDS)},
    )


def make_routes(run: Callable[..., dict]) -> APIRouter:
    """Build the router; `run` is the app's extract-verify-save function."""
    router = APIRouter(prefix="/api/flow", tags=["power-automate"])

    @router.post("/intake", status_code=202)
    def intake(email: FlowEmail, request: Request, x_api_key: str | None = Header(default=None)):
        _check_key(x_api_key)
        base = _base_url(request)
        if email.message_id:
            existing = store.job_for_message(email.message_id)
            if existing:
                return job(existing, request, x_api_key)

        docs, skipped = email_to_docs(email)
        attached = len(docs) - (1 if html_to_text(email.body) else 0)  # usable attachments, not the body
        short = attached == 0 and len(html_to_text(email.body)) < 200
        if short and not addenda.match_bid(addenda.package_text(docs, email.subject), store.match_candidates()):
            # Nothing worth extracting (e.g. "see attached" with no usable attachment).
            return JSONResponse({"status": "skipped", "reason": "No PDF attachments and no substantive email text.",
                                 "skipped_attachments": skipped})

        job_id = uuid.uuid4().hex[:12]
        store.create_job(job_id, email.message_id, email.subject)
        _pool.submit(_process, job_id, docs, skipped, base, run, email.profile, email.subject)
        return _accepted(job_id, base, "running")

    @router.get("/jobs/{job_id}")
    def job(job_id: str, request: Request, x_api_key: str | None = Header(default=None)):
        _check_key(x_api_key)
        found = store.get_job(job_id)
        if not found:
            raise HTTPException(404, "Job not found")
        if found["status"] == "running":
            return _accepted(job_id, _base_url(request), "running")
        return JSONResponse(json.loads(found["result_json"]))

    @router.post("/bids/{bid_id}/decision")
    def decision(bid_id: str, d: Decision, x_api_key: str | None = Header(default=None)):
        _check_key(x_api_key)
        if not store.get_bid(bid_id):
            raise HTTPException(404, "Bid not found")
        store.save_decision(bid_id, d.decision, d.decided_by, d.comments)
        return {"ok": True, "bid_id": bid_id, "decision": d.decision}

    return router

"""FastAPI web app: upload a bid package, review the summary, export, ask questions."""

from __future__ import annotations

import base64
import binascii
import hmac
import json
import os
import re
import time
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import addenda, flow, profiles, store
from .calendar_export import build_ics
from .documents import DocumentError, SourceDoc, check_package, load_text, load_upload
from .excel_export import build_workbook
from .extractor import ExtractionError, ExtractionResult, ask_bid, extract_bid
from .guard import scan_docs
from .schema import BidSummary
from .verify import verify_summary

ROOT = Path(__file__).resolve().parents[2]
STATIC = Path(__file__).parent / "static"
SAMPLES = ROOT / "samples"
OFFLINE = os.environ.get("BID_INTAKE_OFFLINE") == "1"
OFFLINE_FIXTURE = ROOT / "tests" / "fixtures" / "sample_summary.json"

app = FastAPI(title="Bid Intake Assistant")
app.mount("/static", StaticFiles(directory=STATIC), name="static")
store.fail_stale_jobs()


@app.middleware("http")
async def ui_password(request: Request, call_next):
    """Optional HTTP Basic auth for the web UI and its API.

    Off when BID_INTAKE_UI_PASSWORD is unset (local use). Turn it on whenever the app is
    reachable from outside, e.g. through a tunnel. /api/flow/* is skipped here because it
    has its own X-API-Key check. In production this is replaced by Entra ID in front of the app.
    """
    password = os.environ.get("BID_INTAKE_UI_PASSWORD")
    # Path inside this app, also when it is mounted under a prefix such as /app (hosted.py).
    path = request.url.path.removeprefix(request.scope.get("root_path", "") or "")
    if not password or path.startswith("/api/flow/"):
        return await call_next(request)
    supplied = ""
    header = request.headers.get("authorization", "")
    if header.lower().startswith("basic "):
        try:
            supplied = base64.b64decode(header[6:], validate=True).decode().partition(":")[2]
        except (binascii.Error, UnicodeDecodeError):
            supplied = ""
    if not hmac.compare_digest(supplied.encode(), password.encode()):
        return JSONResponse({"detail": "Login required"}, 401, headers={"WWW-Authenticate": 'Basic realm="Bid Intake"'})
    return await call_next(request)


# Offline fixtures per profile: (full package incl. addendum, original package only).
FIXTURES = {
    "steel": (OFFLINE_FIXTURE, OFFLINE_FIXTURE.with_name("steel_original_summary.json")),
    "it_rfp": (OFFLINE_FIXTURE.with_name("it_rfp_summary.json"), OFFLINE_FIXTURE.with_name("it_rfp_original_summary.json")),
}


def _offline_extract(docs: list[SourceDoc], prof) -> ExtractionResult:
    """UI development without an API key: hand-written fixtures, clearly flagged.

    A package with an email that mentions an addendum (the samples' addendum) gets the full
    fixture; anything else gets the "original" one, so the addendum flow can be shown offline.
    """
    full, original = FIXTURES.get(prof.key, FIXTURES["steel"])
    has_addendum = any(d.kind != "pdf" and addenda.addendum_number(d.text) is not None for d in docs)
    path = full if has_addendum or not original.exists() else original
    summary = BidSummary.model_validate_json(path.read_text())
    summary.profile = prof.key if prof.key in FIXTURES else "steel"
    return ExtractionResult(summary, verify_summary(summary, docs), "offline-fixture", {})


def _extract(docs: list[SourceDoc], prof) -> tuple[ExtractionResult, float]:
    started = time.perf_counter()
    if OFFLINE:
        result = _offline_extract(docs, prof)
    else:
        try:
            result = extract_bid(docs, profile=prof)
        except ExtractionError as exc:
            raise HTTPException(502, str(exc)) from exc
    return result, round(time.perf_counter() - started, 1)


def _run(docs: list[SourceDoc], profile: str | None = None, subject: str = "", bid_id: str | None = None) -> dict:
    """Extract, verify, scan and save one package. Shared by the web UI and the Power Automate flow.

    If the documents belong to a bid we already have (same project number, or an addendum
    naming the project), or `bid_id` is given, they are treated as an addendum to it.
    """
    try:
        check_package(docs)
    except DocumentError as exc:
        raise HTTPException(413, str(exc)) from exc

    target = bid_id or addenda.match_bid(addenda.package_text(docs, subject), store.match_candidates())
    if target:
        return _run_addendum(target, docs, subject)

    prof = profiles.get(profile)
    flags = scan_docs(docs)  # deterministic, independent of the model
    result, duration = _extract(docs, prof)
    new_id = store.save_bid(result.summary, docs, result.verification, result.model, result.usage, duration, flags)
    return {"id": new_id, "usage": result.usage, "offline": OFFLINE, "is_addendum": False, **store.get_bid(new_id)}


def _run_addendum(bid_id: str, docs: list[SourceDoc], subject: str) -> dict:
    prev = store.get_bid(bid_id)
    if not prev:
        raise HTTPException(404, "Bid not found")
    old_docs = store.load_docs(bid_id)
    fresh = addenda.new_documents(old_docs, docs)
    if not fresh:  # the same documents again (re-sent email, double upload): nothing to do
        return {**prev, "usage": {}, "offline": OFFLINE, "is_addendum": True, "changes": [], "duplicate": True}
    package = old_docs + fresh
    try:
        check_package(package)
    except DocumentError as exc:
        raise HTTPException(413, str(exc)) from exc

    prof = profiles.get(prev["profile"])
    flags = scan_docs(package)
    result, duration = _extract(package, prof)
    old = BidSummary.model_validate(prev["summary"])
    changes = addenda.diff(old, result.summary, {d.title for d in fresh})
    n = addenda.addendum_number(addenda.package_text(fresh, subject))
    label = f"Addendum {n}" if n else "Addendum" if n == 0 else "Update"
    store.add_version(bid_id, label, fresh, result.summary, result.verification, changes,
                      result.model, result.usage, duration, flags)
    return {"usage": result.usage, "offline": OFFLINE, "is_addendum": True, "changes": changes,
            "addendum_label": label, **store.get_bid(bid_id)}


app.include_router(flow.make_routes(_run))


def _slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "-", text).strip("-")[:60] or "bid"


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC / "index.html")


@app.get("/api/status")
def status() -> dict:
    from .extractor import MODEL

    return {
        "offline": OFFLINE, "model": MODEL, "has_samples": SAMPLES.exists(), "storage": "postgres" if store.PG else "sqlite",
        "profiles": [p.public() for p in profiles.PROFILES.values()], "default_profile": profiles.get(None).key,
    }


async def _uploaded(files: list[UploadFile], email_text: str) -> list[SourceDoc]:
    docs: list[SourceDoc] = []
    try:
        for f in files:
            if f.filename:
                docs.append(load_upload(f.filename, await f.read()))
    except DocumentError as exc:
        raise HTTPException(400, str(exc)) from exc
    if email_text.strip():
        docs.append(load_text("Email (pasted)", email_text))
    if not docs:
        raise HTTPException(400, "Add at least one PDF or paste the email text.")
    return docs


@app.post("/api/extract")
async def extract(
    files: list[UploadFile] = File(default=[]), email_text: str = Form(default=""), profile: str = Form(default="")
) -> dict:
    docs = await _uploaded(files, email_text)
    from starlette.concurrency import run_in_threadpool

    return await run_in_threadpool(_run, docs, profile or None)


# Fictional sample packages, one per profile (generated by samples/make_*.py).
SAMPLE_DIRS = {"steel": SAMPLES, "it_rfp": SAMPLES / "it_rfp"}


@app.post("/api/extract-sample")
def extract_sample(profile: str = "steel") -> dict:
    prof = profiles.get(profile)
    folder = SAMPLE_DIRS.get(prof.key, SAMPLES)
    paths = sorted(p for p in folder.glob("*") if p.suffix.lower() in {".pdf", ".eml", ".txt"})
    if not paths:
        raise HTTPException(404, "No sample files. Run: uv run python samples/make_sample.py (and make_it_sample.py)")
    return _run([load_upload(p.name, p.read_bytes()) for p in paths], prof.key)


@app.post("/api/bids/{bid_id}/addendum")
async def add_addendum(bid_id: str, files: list[UploadFile] = File(default=[]), email_text: str = Form(default="")) -> dict:
    """Add documents to an existing bid (the web UI's "Add addendum" button)."""
    if not store.get_bid(bid_id):
        raise HTTPException(404, "Bid not found")
    docs = await _uploaded(files, email_text)
    from starlette.concurrency import run_in_threadpool

    return await run_in_threadpool(_run, docs, None, "", bid_id)


@app.get("/api/bids")
def bids() -> list[dict]:
    return store.list_bids()


@app.get("/api/bids/{bid_id}")
def bid(bid_id: str) -> dict:
    found = store.get_bid(bid_id)
    if not found:
        raise HTTPException(404, "Bid not found")
    return found


@app.delete("/api/bids/{bid_id}")
def delete(bid_id: str) -> dict:
    store.delete_bid(bid_id)
    return {"ok": True}


@app.get("/api/bids/{bid_id}/excel")
def excel(bid_id: str) -> Response:
    summary = store.get_summary(bid_id)
    if not summary:
        raise HTTPException(404, "Bid not found")
    return Response(
        build_workbook(summary),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{_slug(summary.project_name)}-intake.xlsx"'},
    )


@app.get("/api/bids/{bid_id}/ics")
def ics(bid_id: str) -> Response:
    summary = store.get_summary(bid_id)
    if not summary:
        raise HTTPException(404, "Bid not found")
    return Response(
        build_ics(summary),
        media_type="text/calendar",
        headers={"Content-Disposition": f'attachment; filename="{_slug(summary.project_name)}-dates.ics"'},
    )


@app.get("/api/bids/{bid_id}/json")
def raw_json(bid_id: str) -> Response:
    summary = store.get_summary(bid_id)
    if not summary:
        raise HTTPException(404, "Bid not found")
    return Response(
        json.dumps(summary.model_dump(), indent=2),
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{_slug(summary.project_name)}.json"'},
    )


class Question(BaseModel):
    question: str


@app.post("/api/bids/{bid_id}/ask")
def ask(bid_id: str, q: Question) -> dict:
    if OFFLINE:
        raise HTTPException(503, "Q&A needs an API key (offline mode is on).")
    docs = store.load_docs(bid_id)
    if not docs:
        raise HTTPException(404, "Bid not found")
    try:
        return ask_bid(docs, q.question, profile=(store.get_bid(bid_id) or {}).get("profile"))
    except ExtractionError as exc:
        raise HTTPException(502, str(exc)) from exc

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

from . import flow, store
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
    if not password or request.url.path.startswith("/api/flow/"):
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


def _run(docs: list[SourceDoc]) -> dict:
    """Extract, verify, scan and save one package. Shared by the web UI and the Power Automate flow."""
    try:
        check_package(docs)
    except DocumentError as exc:
        raise HTTPException(413, str(exc)) from exc
    flags = scan_docs(docs)  # deterministic, independent of the model
    started = time.perf_counter()
    if OFFLINE:
        # UI development without an API key: a hand-written fixture, clearly flagged.
        summary = BidSummary.model_validate_json(OFFLINE_FIXTURE.read_text())
        result = ExtractionResult(summary, verify_summary(summary, docs), "offline-fixture", {})
    else:
        try:
            result = extract_bid(docs)
        except ExtractionError as exc:
            raise HTTPException(502, str(exc)) from exc
    duration = round(time.perf_counter() - started, 1)
    bid_id = store.save_bid(result.summary, docs, result.verification, result.model, result.usage, duration, flags)
    return {"id": bid_id, "usage": result.usage, "offline": OFFLINE, **store.get_bid(bid_id)}


app.include_router(flow.make_routes(_run))


def _slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "-", text).strip("-")[:60] or "bid"


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC / "index.html")


@app.get("/api/status")
def status() -> dict:
    from .extractor import MODEL

    return {"offline": OFFLINE, "model": MODEL, "has_samples": SAMPLES.exists()}


@app.post("/api/extract")
async def extract(files: list[UploadFile] = File(default=[]), email_text: str = Form(default="")) -> dict:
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
    from starlette.concurrency import run_in_threadpool

    return await run_in_threadpool(_run, docs)


@app.post("/api/extract-sample")
def extract_sample() -> dict:
    paths = sorted(p for p in SAMPLES.glob("*") if p.suffix.lower() in {".pdf", ".eml", ".txt"})
    if not paths:
        raise HTTPException(404, "No sample files. Run: uv run python samples/make_sample.py")
    return _run([load_upload(p.name, p.read_bytes()) for p in paths])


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
        return ask_bid(docs, q.question)
    except ExtractionError as exc:
        raise HTTPException(502, str(exc)) from exc

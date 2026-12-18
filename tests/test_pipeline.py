"""Offline tests: documents, grounding check, exports, storage, and the web API (no Claude calls)."""

from __future__ import annotations

import io
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "samples"
FIXTURE = Path(__file__).parent / "fixtures" / "sample_summary.json"


@pytest.fixture(scope="session", autouse=True)
def sample_files():
    if not (SAMPLES / "ITT-Harbourview-Transit-Facility.pdf").exists():
        import runpy

        runpy.run_path(str(SAMPLES / "make_sample.py"), run_name="__main__")


@pytest.fixture
def docs():
    from bid_intake.documents import load_upload

    return [load_upload(p.name, p.read_bytes()) for p in sorted(SAMPLES.glob("*")) if p.suffix in {".pdf", ".eml"}]


@pytest.fixture
def summary():
    from bid_intake.schema import BidSummary

    return BidSummary.model_validate_json(FIXTURE.read_text())


def test_documents_load(docs):
    pdf = next(d for d in docs if d.kind == "pdf")
    eml = next(d for d in docs if d.kind == "text")
    assert len(pdf.pages) == 5
    assert "Section 05 12 00" in pdf.text
    assert eml.text.startswith("From: Dana Whitfield")
    assert "January 28, 2027" in eml.text
    block = pdf.to_content_block(citations=True)
    assert block["source"]["media_type"] == "application/pdf" and block["citations"] == {"enabled": True}


def test_rejects_unknown_type():
    from bid_intake.documents import DocumentError, load_upload

    with pytest.raises(DocumentError):
        load_upload("drawing.dwg", b"x")


def test_verification_marks_real_quotes_verified(summary, docs):
    from bid_intake.verify import verify_summary

    counts = verify_summary(summary, docs)
    assert counts["unverified"] == 0
    assert counts["verified"] >= 10


def test_verification_catches_fabricated_quote(summary, docs):
    from bid_intake.verify import verify_ref

    ref = summary.requirements[0].source.model_copy()
    ref.quote = "A 25% performance bond is required from a Quebec surety"
    assert verify_ref(ref, docs).verification == "unverified"


def test_verification_corrects_wrong_page(summary, docs):
    from bid_intake.verify import verify_ref

    ref = summary.risks[0].source.model_copy()  # really on page 2
    ref.page = 5
    out = verify_ref(ref, docs)
    assert out.verification == "verified" and out.verified_page == 2


def test_scanned_pdf_is_not_checkable(summary):
    from bid_intake.documents import SourceDoc
    from bid_intake.verify import verify_ref

    scanned = SourceDoc(title="ITT-Harbourview-Transit-Facility.pdf", kind="pdf", pages=["", ""])
    assert verify_ref(summary.risks[0].source.model_copy(), [scanned]).verification == "not_checkable"


def test_model_schema_hides_internal_fields():
    from bid_intake.schema import BidSummary

    text = json.dumps(BidSummary.model_json_schema())
    assert "verification" not in text and "verified_page" not in text


def test_excel_workbook(summary, docs):
    from bid_intake.excel_export import build_workbook
    from bid_intake.verify import verify_summary

    verify_summary(summary, docs)
    wb = load_workbook(io.BytesIO(build_workbook(summary)))
    assert wb.sheetnames == ["Summary", "Key Dates", "Key Facts", "Scope", "Requirements", "Risks", "RFIs & Conflicts"]
    assert wb["Key Facts"]["E2"].value == "verified"
    dates = wb["Key Dates"]
    assert dates["A2"].value == "2027-01-05"  # sorted by date
    assert dates["I2"].value == "verified"
    req = wb["Requirements"]
    assert len(req.data_validations.dataValidation) == 2  # "We comply?" and status dropdowns
    assert req["H1"].value == "We comply?" and req["H2"].value == "Unknown"
    rfi_types = [c.value for c in wb["RFIs & Conflicts"]["B"][1:]]
    assert rfi_types == ["RFI", "Conflict"]


def test_ics(summary):
    from bid_intake.calendar_export import build_ics

    ics = build_ics(summary)
    assert ics.count("BEGIN:VEVENT") == 4
    assert "DTSTART:20270128T140000" in ics
    assert "TRIGGER:-P2D" in ics  # reminder on bid due


def _fake_client(replies, captured):
    """Stub client whose stream() returns the given reply texts in order."""

    def make_msg(text, stop="end_turn"):
        block = SimpleNamespace(type="text", text=text, model_dump=lambda **k: {"type": "text", "text": text})
        return SimpleNamespace(
            stop_reason=stop, content=[block], model="claude-opus-5-5",
            usage=SimpleNamespace(input_tokens=1000, output_tokens=500),
        )

    queue = list(replies)

    class FakeStream:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get_final_message(self):
            r = queue.pop(0)
            return make_msg(*r) if isinstance(r, tuple) else make_msg(r)

    def stream(**kwargs):
        captured.append(kwargs)
        return FakeStream()

    return SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(stream=stream)))


def test_extract_bid_with_fake_client(docs):
    from bid_intake import extractor

    captured = []
    reply = "```json\n" + FIXTURE.read_text() + "\n```"  # tolerate code fences
    result = extractor.extract_bid(docs, client=_fake_client([reply], captured))

    req = captured[0]
    assert req["model"] == "claude-opus-5-5"
    assert req["fallbacks"] == "default"
    assert "output_format" not in req  # no grammar-compiled structured output (schema too large)
    assert '"BidSummary"' in req["system"] or "project_name" in req["system"]
    content = req["messages"][0]["content"]
    assert [b["type"] for b in content] == ["document", "document", "text"]
    assert content[1]["cache_control"] == {"type": "ephemeral"}
    assert result.verification["unverified"] == 0
    assert result.usage["input_tokens"] == 1000


def test_extract_bid_repairs_invalid_json(docs):
    from bid_intake import extractor

    captured = []
    replies = ['{"project_name": "X"}', FIXTURE.read_text()]  # first is missing required fields
    result = extractor.extract_bid(docs, client=_fake_client(replies, captured))
    assert len(captured) == 2
    retry_msgs = captured[1]["messages"]
    assert [m["role"] for m in retry_msgs] == ["user", "assistant", "user"]
    assert "failed validation" in retry_msgs[2]["content"]
    assert result.summary.project_number == "HTMF-2027-014"
    assert result.usage["input_tokens"] == 2000


def test_extract_bid_gives_up_after_one_repair(docs):
    from bid_intake import extractor

    with pytest.raises(extractor.ExtractionError):
        extractor.extract_bid(docs, client=_fake_client(["not json", "still not json"], []))


def test_refusal_raises(docs):
    from bid_intake import extractor

    with pytest.raises(extractor.ExtractionError):
        extractor.extract_bid(docs, client=_fake_client([("", "refusal")], []))


def test_lenient_choices():
    from bid_intake.schema import BidSummary

    data = json.loads(FIXTURE.read_text())
    data["scope_items"][0]["status"] = "By Others"
    data["scope_items"][1]["category"] = "something new"
    data["risks"][0]["severity"] = "HIGH"
    s = BidSummary.model_validate(data)
    assert s.scope_items[0].status == "by_others"
    assert s.scope_items[1].category == "other"
    assert s.risks[0].severity == "high"


def test_web_api_offline(tmp_path, monkeypatch):
    monkeypatch.setenv("BID_INTAKE_OFFLINE", "1")
    monkeypatch.setenv("BID_INTAKE_DATA", str(tmp_path))
    import importlib

    from bid_intake import app as app_mod
    from bid_intake import store

    importlib.reload(store)
    importlib.reload(app_mod)
    from fastapi.testclient import TestClient

    c = TestClient(app_mod.app)
    assert c.get("/").status_code == 200
    r = c.post("/api/extract-sample")
    assert r.status_code == 200, r.text
    bid_id = r.json()["id"]
    assert r.json()["verification"]["unverified"] == 0
    assert c.get("/api/bids").json()[0]["bid_due"] == "2027-01-28"
    assert c.get(f"/api/bids/{bid_id}/excel").headers["content-type"].startswith("application/vnd.openxml")
    assert "BEGIN:VCALENDAR" in c.get(f"/api/bids/{bid_id}/ics").text
    assert c.post("/api/extract", data={"email_text": ""}).status_code == 400
    assert len(store.load_docs(bid_id)) == 2


def test_power_automate_flow_offline(tmp_path, monkeypatch):
    """The flow contract: 202 + Location polling, dedupe by message id, card, events, decision."""
    import base64
    import importlib
    import time

    monkeypatch.setenv("BID_INTAKE_OFFLINE", "1")
    monkeypatch.setenv("BID_INTAKE_DATA", str(tmp_path))
    monkeypatch.setenv("BID_INTAKE_FLOW_KEY", "secret")
    monkeypatch.setenv("BID_INTAKE_PUBLIC_URL", "https://bids.example.com")
    from bid_intake import app as app_mod
    from bid_intake import store

    importlib.reload(store)
    importlib.reload(app_mod)
    from fastapi.testclient import TestClient

    c = TestClient(app_mod.app)
    key = {"X-API-Key": "secret"}
    pdf = SAMPLES / "ITT-Harbourview-Transit-Facility.pdf"
    payload = {
        "message_id": "AAMkAD-123",
        "subject": "ITT - Harbourview Transit Facility",
        "from": "dana.whitfield@example.com",
        "body": "<html><body><p>Please find the tender attached.</p><p>Addendum 1: closing moved to January 28, 2027.</p></body></html>",
        "attachments": [
            {"name": pdf.name, "contentBytes": base64.b64encode(pdf.read_bytes()).decode()},
            {"name": "logo.png", "contentBytes": "", "isInline": True},
            {"name": "drawings.dwg", "contentBytes": "eA=="},
        ],
    }

    assert c.post("/api/flow/intake", json=payload).status_code == 401
    r = c.post("/api/flow/intake", json=payload, headers=key)
    assert r.status_code == 202
    loc = r.headers["Location"]
    assert loc.startswith("https://bids.example.com/api/flow/jobs/") and r.headers["Retry-After"]
    job_path = loc.removeprefix("https://bids.example.com")

    for _ in range(100):
        r = c.get(job_path, headers=key)
        if r.status_code == 200:
            break
        time.sleep(0.05)
    res = r.json()
    assert res["status"] == "processed", res
    assert res["bid_due"] == "2027-01-28"
    assert res["review_url"] == f"https://bids.example.com/#bid={res['bid_id']}"
    assert {s["name"] for s in res["skipped_attachments"]} == {"logo.png", "drawings.dwg"}
    assert load_workbook(io.BytesIO(base64.b64decode(res["files"]["excel"]["contentBytes"]))).sheetnames[0] == "Summary"
    due = next(e for e in res["calendar_events"] if e["category"] == "bid_due")
    assert due["start"] == "2027-01-28T14:00:00" and due["reminder_minutes"] == 2880
    card = res["adaptive_card"]
    assert card["type"] == "AdaptiveCard" and card["version"] == "1.4"
    assert [a.get("data", {}).get("decision") for a in card["actions"][:2]] == ["bid", "no_bid"]

    # Same Outlook message again (flow retry) -> same job, no second extraction.
    again = c.post("/api/flow/intake", json=payload, headers=key)
    assert again.status_code == 200 and again.json()["bid_id"] == res["bid_id"]
    assert len(store.list_bids()) == 1

    # Email with nothing to extract is skipped, not processed.
    r = c.post("/api/flow/intake", json={"subject": "Hi", "body": "See attached", "attachments": []}, headers=key)
    assert r.status_code == 200 and r.json()["status"] == "skipped"

    d = c.post(f"/api/flow/bids/{res['bid_id']}/decision", headers=key,
               json={"decision": "no_bid", "decided_by": "Estimator", "comments": "Too much galvanizing"})
    assert d.status_code == 200
    assert c.get(f"/api/bids/{res['bid_id']}").json()["decision"]["decision"] == "no_bid"
    assert c.get("/api/bids").json()[0]["decision"]["comments"] == "Too much galvanizing"
    assert c.post("/api/flow/bids/nope/decision", headers=key, json={"decision": "bid"}).status_code == 404


def test_html_email_to_text():
    from bid_intake.flow import html_to_text

    text = html_to_text("<style>p{}</style><p>Closing&nbsp;date:<br>Jan 28</p><div>Thanks</div>")
    assert text == "Closing date:\nJan 28\nThanks"


def test_flow_accepts_attachments_as_json_string():
    from bid_intake.flow import FlowEmail

    e = FlowEmail.model_validate({"from": "a@b.c", "attachments": '[{"name": "x.pdf", "contentBytes": "eA=="}]'})
    assert e.sender == "a@b.c" and e.attachments[0].name == "x.pdf"


def _mixed_pdf() -> bytes:
    """Page 1 has a text layer; page 2 has none, like a scanned drawing sheet."""
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.drawString(72, 720, "Section 05 12 00 Structural Steel. Fabricator shall be certified to CSA W47.1 Division 2.")
    c.showPage()
    c.rect(72, 72, 400, 600)  # lines only, no text
    c.showPage()
    c.save()
    return buf.getvalue()


def test_mixed_pdf_scanned_page_is_not_checkable():
    from bid_intake.documents import load_pdf
    from bid_intake.schema import SourceRef
    from bid_intake.verify import verify_ref

    doc = load_pdf("Spec.pdf", _mixed_pdf())
    assert doc.has_text_layer and doc.scanned_pages == [2] and doc.is_scanned(2)

    text = SourceRef(document="Spec.pdf", page=1, quote="certified to CSA W47.1 Division 2")
    drawing = SourceRef(document="Spec.pdf", page=2, quote="Grid line C beam W310x39")
    invented = SourceRef(document="Spec.pdf", page=1, quote="Grid line C beam W310x39")
    assert verify_ref(text, [doc]).verification == "verified"
    assert verify_ref(drawing, [doc]).verification == "not_checkable"
    # A missing quote attributed to a text page is still a failure, not a free pass.
    assert verify_ref(invented, [doc]).verification == "unverified"


def test_verification_counts_scanned_pages(summary):
    from bid_intake.documents import load_pdf
    from bid_intake.flow import review_reasons
    from bid_intake.verify import verify_summary

    counts = verify_summary(summary.model_copy(deep=True), [load_pdf("Spec.pdf", _mixed_pdf())])
    assert counts["scanned_pages"] == 1
    counts["not_checkable"] = 2
    assert any("1 page(s) read visually" in r for r in review_reasons(summary, counts))

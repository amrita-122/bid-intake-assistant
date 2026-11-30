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
    assert wb.sheetnames == ["Summary", "Key Dates", "Scope", "Requirements", "Risks", "RFIs & Conflicts"]
    dates = wb["Key Dates"]
    assert dates["A2"].value == "2027-01-05"  # sorted by date
    assert dates["I2"].value == "verified"
    assert wb["Requirements"].data_validations.dataValidation  # status dropdown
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

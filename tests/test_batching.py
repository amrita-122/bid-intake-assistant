"""Large packages: split into batches, map sources back to the original pages, merge."""

from __future__ import annotations

import io
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

FIXTURE = Path(__file__).parent / "fixtures" / "sample_summary.json"


def _pdf(pages: int, prefix: str = "Page") -> bytes:
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    for i in range(1, pages + 1):
        c.drawString(72, 720, f"{prefix} {i} of the specification. Unique clause number {i * 7} applies here.")
        c.showPage()
    c.save()
    return buf.getvalue()


@pytest.fixture
def big_package():
    from bid_intake.documents import load_pdf, load_text

    return [load_pdf("Spec.pdf", _pdf(25)), load_pdf("Drawings.pdf", _pdf(4, "Sheet")),
            load_text("Email", "Addendum 1: closing moved to 2027-02-04.")]


def test_split_and_pack(big_package):
    from bid_intake import batching

    assert batching.needs_batching(big_package, max_pages=10)
    assert not batching.needs_batching(big_package, max_pages=100)
    batches = batching.plan_batches(big_package, max_pages=10)
    titles = [[p.doc.title for p in b] for b in batches]
    assert titles == [
        ["Spec.pdf [pp. 1-10]", "Email"],
        ["Spec.pdf [pp. 11-20]", "Email"],
        ["Spec.pdf [pp. 21-25]", "Drawings.pdf", "Email"],  # small docs share a batch
    ]
    part = batches[1][0]
    assert part.offset == 10 and len(part.doc.pages) == 10
    assert "Page 11 of" in part.doc.pages[0]
    from pypdf import PdfReader

    assert len(PdfReader(io.BytesIO(part.doc.data)).pages) == 10  # the bytes really are the range


def test_byte_limit_starts_a_new_batch(big_package):
    from bid_intake import batching

    size = len(big_package[0].data)
    batches = batching.plan_batches(big_package, max_pages=1000, max_bytes=size + 100)
    assert len(batches) == 2 and batches[1][0].doc.title == "Drawings.pdf"


def test_remap_refs_points_at_original_pages(big_package):
    from bid_intake import batching
    from bid_intake.schema import BidSummary
    from bid_intake.verify import verify_summary

    batch = batching.plan_batches(big_package, max_pages=10)[1]
    s = BidSummary.model_validate_json(FIXTURE.read_text())
    s.requirements = s.requirements[:2]
    s.requirements[0].source.document, s.requirements[0].source.page = "Spec.pdf [pp. 11-20]", 3
    s.requirements[0].source.quote = "Unique clause number 91 applies here"
    s.requirements[1].source.document, s.requirements[1].source.page = "Spec.pdf", 1  # model dropped the range
    s.requirements[1].source.quote = "Unique clause number 77 applies here"
    batching.remap_refs(s, batch)
    assert [(r.source.document, r.source.page) for r in s.requirements] == [("Spec.pdf", 13), ("Spec.pdf", 11)]

    s.key_dates = s.scope_items = s.key_facts = s.risks = s.conflicts = s.evaluation_criteria = []
    counts = verify_summary(s, big_package)  # checked against the ORIGINAL files
    assert counts["verified"] == 2
    assert [r.source.verified_page for r in s.requirements] == [13, 11]


def test_merge_dedupes_and_is_conservative():
    from bid_intake.batching import merge_summaries
    from bid_intake.schema import BidSummary

    a = BidSummary.model_validate_json(FIXTURE.read_text())
    b = a.model_copy(deep=True)
    b.project_number = None
    b.bid_fit.score = 2
    b.requirements[0].requirement = b.requirements[0].requirement.upper()  # same item, new wording case
    merged = merge_summaries([a, b])
    assert len(merged.requirements) == len(a.requirements)
    assert len(merged.key_dates) == len(a.key_dates)
    assert merged.project_number == a.project_number
    assert merged.bid_fit.score == 2


def _fake_client(replies, captured):
    queue = list(replies)

    class Stream:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get_final_message(self):
            text = queue.pop(0)
            return SimpleNamespace(stop_reason="end_turn", model="claude-opus-5-5",
                                   content=[SimpleNamespace(type="text", text=text)],
                                   usage=SimpleNamespace(input_tokens=100, output_tokens=10))

    def stream(**kw):
        captured.append(kw)
        return Stream()

    return SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(stream=stream)))


def _part_reply(page: int, clause: int, doc: str) -> str:
    s = json.loads(FIXTURE.read_text())
    s["requirements"] = [{"requirement": f"Clause {clause}", "category": "other", "mandatory": True,
                          "source": {"document": doc, "page": page, "quote": f"Unique clause number {clause} applies here"}}]
    for k in ("key_dates", "scope_items", "key_facts", "risks", "conflicts", "evaluation_criteria"):
        s[k] = []
    return json.dumps(s)


def test_extract_bid_batches_then_reconciles(big_package, monkeypatch):
    from bid_intake import batching, extractor

    monkeypatch.setattr(batching, "BATCH_PAGES", 10)
    captured: list = []
    replies = [_part_reply(1, 7, "Spec.pdf [pp. 1-10]"), _part_reply(2, 84, "Spec.pdf [pp. 11-20]"),
               _part_reply(5, 175, "Spec.pdf [pp. 21-25]")]
    replies.append("not json")  # the reconcile call fails: fall back to the mechanical merge
    result = extractor.extract_bid(big_package, client=_fake_client(replies, captured))

    assert len(captured) == 4
    assert "part 2 of 3" in captured[1]["messages"][0]["content"][-1]["text"]
    reconcile = captured[3]["messages"][0]["content"]
    assert [b["type"] for b in reconcile] == ["document", "text"]  # text docs only, no PDFs
    pages = sorted(r.source.page for r in result.summary.requirements)
    assert pages == [1, 12, 25]
    assert result.verification["verified"] == 3
    assert result.usage["input_tokens"] == 400  # every call is counted


def test_ask_refuses_a_package_too_big_for_one_request(big_package, monkeypatch):
    from bid_intake import batching, extractor

    monkeypatch.setattr(batching, "BATCH_PAGES", 10)
    with pytest.raises(extractor.ExtractionError, match="read in parts"):
        extractor.ask_bid(big_package, "When does it close?", client=object())

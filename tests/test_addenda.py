"""Addenda: follow-up documents update the existing bid and report what changed."""

from __future__ import annotations

import base64
import importlib
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "samples"
FIX = Path(__file__).parent / "fixtures"
PDF = SAMPLES / "ITT-Harbourview-Transit-Facility.pdf"
EML = SAMPLES / "GC-email-addendum-1.eml"
IT_PDF = SAMPLES / "it_rfp" / "RFP-LRTA-Fleet-Maintenance-System.pdf"
IT_EML = SAMPLES / "it_rfp" / "Procurement-email-addendum-1.eml"


@pytest.fixture(scope="module", autouse=True)
def samples():
    import runpy

    if not PDF.exists():
        runpy.run_path(str(SAMPLES / "make_sample.py"), run_name="__main__")
    if not IT_PDF.exists():
        runpy.run_path(str(SAMPLES / "make_it_sample.py"), run_name="__main__")


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("BID_INTAKE_OFFLINE", "1")
    monkeypatch.setenv("BID_INTAKE_DATA", str(tmp_path))
    monkeypatch.setenv("BID_INTAKE_FLOW_KEY", "secret")
    from bid_intake import app as app_mod
    from bid_intake import store

    importlib.reload(store)
    importlib.reload(app_mod)
    from fastapi.testclient import TestClient

    return TestClient(app_mod.app), store


def _upload(c, path, **data):
    mime = "application/pdf" if path.suffix == ".pdf" else "message/rfc822"
    return c.post("/api/extract", files=[("files", (path.name, path.read_bytes(), mime))], data=data)


# ---------- unit ----------


def test_addendum_number():
    from bid_intake.addenda import addendum_number

    assert addendum_number("HTMF-2027-014 Harbourview - Steel tender, Addendum 1") == 1
    assert addendum_number("Addendum No. 3 supersedes Addendum 2") == 3
    assert addendum_number("Please see the attached addenda") == 0
    assert addendum_number("Invitation to tender") is None


def test_match_by_number_then_name():
    from bid_intake.addenda import match_bid

    bids = [{"id": "b2", "project_number": "LRTA-IT-2027-003", "project_name": "Fleet Maintenance Work Order System"},
            {"id": "b1", "project_number": "HTMF-2027-014", "project_name": "Harbourview Transit Maintenance Facility"}]
    assert match_bid("Re: htmf 2027 014 closing extended", bids) == "b1"  # spacing/case ignored
    assert match_bid("Addendum 2 - Fleet Maintenance Work Order System", bids) == "b2"
    assert match_bid("Fleet Maintenance Work Order System - new RFP", bids) is None  # name alone is not enough
    assert match_bid("ITT - Riverside Arena steel package", bids) is None
    assert match_bid("", bids) is None


def test_new_documents_skips_resent_files():
    from bid_intake.addenda import new_documents
    from bid_intake.documents import load_text, load_upload

    old = [load_upload(PDF.name, PDF.read_bytes()), load_text("Email", "Closing is Jan 21.")]
    again = [load_upload(PDF.name, PDF.read_bytes()), load_text("Email", "Closing is  Jan 21."), load_upload(EML.name, EML.read_bytes())]
    assert [d.title for d in new_documents(old, again)] == [EML.name]


def test_diff_steel_addendum():
    from bid_intake.addenda import describe, diff
    from bid_intake.schema import BidSummary

    old = BidSummary.model_validate_json((FIX / "steel_original_summary.json").read_text())
    new = BidSummary.model_validate_json((FIX / "sample_summary.json").read_text())
    changes = diff(old, new, {EML.name})
    kinds = {(c["section"], c["kind"]) for c in changes}
    assert kinds == {("key_dates", "changed"), ("scope_items", "added"), ("risks", "added"), ("conflicts", "added")}
    closing = next(c for c in changes if c["section"] == "key_dates")
    assert (closing["before"], closing["after"]) == ("2027-01-21 14:00", "2027-01-28 14:00")
    assert closing["source"]["document"] == EML.name
    assert "2027-01-21 14:00 → 2027-01-28 14:00" in describe(closing)
    assert diff(new, new, {EML.name})[0]["section"] != "key_dates"  # same summary: no date noise


# ---------- end to end ----------


def test_web_addendum_updates_same_bid(client):
    c, store = client
    first = _upload(c, PDF).json()
    assert first["is_addendum"] is False and first["summary"]["key_dates"][0]["date"] == "2027-01-21"

    second = _upload(c, EML)
    assert second.status_code == 200, second.text
    add = second.json()
    assert add["is_addendum"] is True and add["id"] == first["id"] and add["addendum_label"] == "Addendum 1"
    assert any(ch["item"].startswith("Tender closing") and ch["after"] == "2027-01-28 14:00" for ch in add["changes"])
    assert [v["label"] for v in add["versions"]] == ["Original package", "Addendum 1"]
    assert add["versions"][1]["documents"] == [EML.name]
    assert len(store.list_bids()) == 1 and store.list_bids()[0]["bid_due"] == "2027-01-28"
    assert len(store.load_docs(first["id"])) == 2

    again = _upload(c, EML).json()  # same addendum uploaded twice
    assert again["duplicate"] is True and len(again["versions"]) == 2


def test_explicit_addendum_endpoint(client):
    c, store = client
    bid = _upload(c, IT_PDF, profile="it_rfp").json()
    r = c.post(f"/api/bids/{bid['id']}/addendum",
               files=[("files", (IT_EML.name, IT_EML.read_bytes(), "message/rfc822"))])
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["profile"] == "it_rfp" and out["is_addendum"] is True
    assert ("2027-02-11 14:00", "2027-02-18 14:00") in {(ch["before"], ch["after"]) for ch in out["changes"]}
    assert c.post("/api/bids/nope/addendum", data={"email_text": "x"}).status_code == 404


def test_flow_addendum_card(client):
    c, store = client
    key = {"X-API-Key": "secret"}

    def send(mid, subject, path):
        payload = {"message_id": mid, "subject": subject, "body": "See attached.",
                   "attachments": [{"name": path.name, "contentBytes": base64.b64encode(path.read_bytes()).decode()}]}
        r = c.post("/api/flow/intake", json=payload, headers=key)
        assert r.status_code == 202, r.text
        job = f"/api/flow/jobs/{r.json()['job_id']}"
        for _ in range(100):
            r = c.get(job, headers=key)
            if r.status_code == 200:
                return r.json()
            time.sleep(0.05)
        raise AssertionError("job did not finish")

    first = send("m1", "ITT Harbourview steel", PDF)
    assert first["is_addendum"] is False
    second = send("m2", "HTMF-2027-014 Addendum 1", EML)
    assert second["is_addendum"] is True and second["bid_id"] == first["bid_id"]
    assert second["bid_due"] == "2027-01-28" and "Tender closing" in second["change_summary"]
    texts = [b.get("text", "") for b in second["adaptive_card"]["body"]]
    assert texts[0] == "Addendum 1 received" and "What changed" in texts
    assert any("2027-01-21 14:00 → 2027-01-28 14:00" in t for t in texts)
    assert len(store.list_bids()) == 1


def test_bid_saved_before_versions_is_backfilled(client):
    c, store = client
    bid = _upload(c, PDF).json()
    with store.connect() as conn:  # simulate a database from before versions existed
        conn.execute("DELETE FROM bid_versions")
    out = _upload(c, EML).json()
    assert [v["version"] for v in out["versions"]] == [1, 2]
    assert out["versions"][0]["documents"] == [PDF.name]

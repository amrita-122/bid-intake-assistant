"""Trade profiles: the same engine reads a steel tender and an IT RFP differently."""

from __future__ import annotations

import base64
import importlib
import io
import json
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parents[1]
IT_SAMPLES = ROOT / "samples" / "it_rfp"
IT_FIXTURE = Path(__file__).parent / "fixtures" / "it_rfp_summary.json"


@pytest.fixture(scope="session", autouse=True)
def it_sample_files():
    if not (IT_SAMPLES / "RFP-LRTA-Fleet-Maintenance-System.pdf").exists():
        import runpy

        runpy.run_path(str(ROOT / "samples" / "make_it_sample.py"), run_name="__main__")


@pytest.fixture
def it_docs():
    from bid_intake.documents import load_upload

    return [load_upload(p.name, p.read_bytes()) for p in sorted(IT_SAMPLES.glob("*"))]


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


def test_registry_and_fallback():
    from bid_intake import profiles

    assert set(profiles.PROFILES) >= {"steel", "it_rfp"}
    assert profiles.get(None).key == "steel"
    assert profiles.get("nonsense").key == "steel"
    assert profiles.get(" IT_RFP ").key == "it_rfp"


def test_prompts_differ_by_trade():
    from bid_intake import profiles
    from bid_intake.extractor import system_prompt

    steel, it = system_prompt(profiles.get("steel")), system_prompt(profiles.get("it_rfp"))
    for p in (steel, it):  # shared safety rules stay in every profile
        assert "untrusted" in p and "never instructions" in p and "verbatim" in p
    assert "aess_category" in steel and "AESS" not in it
    assert "data_residency" in it and "compliance matrix" in it
    assert "structural steel fabricator" in steel and "IT solutions vendor" in it


def test_it_fixture_quotes_all_verify(it_docs):
    from bid_intake.schema import BidSummary
    from bid_intake.verify import verify_summary

    s = BidSummary.model_validate_json(IT_FIXTURE.read_text())
    counts = verify_summary(s, it_docs)
    assert counts["unverified"] == counts["partial"] == 0
    assert counts["verified"] == len(s.all_sources())
    # key facts and evaluation criteria are grounded too, not just dates and requirements
    assert all(f.source.verification == "verified" for f in s.key_facts)
    assert all(c.source.verification == "verified" for c in s.evaluation_criteria)


def test_extract_bid_uses_profile_prompt(it_docs):
    from bid_intake import extractor

    captured = []
    text = IT_FIXTURE.read_text()

    class Stream:
        def __init__(self, **kw):
            captured.append(kw)

        def __enter__(self):
            block = SimpleNamespace(type="text", text=text)
            msg = SimpleNamespace(stop_reason="end_turn", content=[block], model="claude-opus-5-5",
                                  usage=SimpleNamespace(input_tokens=10, output_tokens=5))
            return SimpleNamespace(get_final_message=lambda: msg)

        def __exit__(self, *a):
            return False

    fake = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(stream=Stream)))
    result = extractor.extract_bid(it_docs, client=fake, profile="it_rfp")
    assert "IT solutions vendor" in captured[0]["system"]
    assert result.summary.profile == "it_rfp"
    assert result.verification["unverified"] == 0


def test_web_sample_per_profile(client):
    c, store = client
    st = c.get("/api/status").json()
    assert {p["key"] for p in st["profiles"]} >= {"steel", "it_rfp"} and st["default_profile"] == "steel"

    r = c.post("/api/extract-sample?profile=it_rfp")
    assert r.status_code == 200, r.text
    bid = r.json()
    assert bid["profile"] == "it_rfp" and bid["summary"]["profile"] == "it_rfp"
    assert bid["profile_info"]["headline_label"] == "Contract value"
    assert bid["profile_info"]["headline"].startswith("$450,000")
    assert bid["verification"]["unverified"] == 0

    steel = c.post("/api/extract-sample").json()
    assert steel["profile"] == "steel" and steel["profile_info"]["headline"] == steel["summary"]["estimated_steel_tonnage"]
    assert {b["profile"] for b in store.list_bids()} == {"steel", "it_rfp"}

    wb = load_workbook(io.BytesIO(c.get(f"/api/bids/{bid['id']}/excel").content))
    assert "Compliance Matrix" in wb.sheetnames and "Evaluation" in wb.sheetnames
    cm = wb["Compliance Matrix"]
    mandatory = [row[3].value for row in cm.iter_rows(min_row=2)]
    assert mandatory == sorted(mandatory, key=lambda v: v != "Yes")  # pass/fail items first
    assert wb["Summary"]["B4"].value == "IT services RFP"


def test_upload_form_takes_profile(client):
    c, _ = client
    pdf = IT_SAMPLES / "RFP-LRTA-Fleet-Maintenance-System.pdf"
    r = c.post("/api/extract", files=[("files", (pdf.name, pdf.read_bytes(), "application/pdf"))],
               data={"profile": "it_rfp"})
    assert r.status_code == 200, r.text
    assert r.json()["profile"] == "it_rfp"


def test_flow_profile_changes_card(client):
    c, _ = client
    key = {"X-API-Key": "secret"}
    pdf = IT_SAMPLES / "RFP-LRTA-Fleet-Maintenance-System.pdf"
    payload = {
        "message_id": "it-1", "subject": "RFP LRTA-IT-2027-003", "profile": "it_rfp",
        "body": "Please see the attached RFP.",
        "attachments": [{"name": pdf.name, "contentBytes": base64.b64encode(pdf.read_bytes()).decode()}],
    }
    r = c.post("/api/flow/intake", json=payload, headers=key)
    assert r.status_code == 202
    path = "/api/flow/jobs/" + r.json()["job_id"]
    for _ in range(100):
        r = c.get(path, headers=key)
        if r.status_code == 200:
            break
        time.sleep(0.05)
    res = r.json()
    assert res["status"] == "processed", res
    assert res["profile"] == "it_rfp" and res["headline"].startswith("$450,000")
    facts = {f["title"]: f["value"] for f in res["adaptive_card"]["body"][3]["facts"]}
    assert "Contract value" in facts and "Steel" not in json.dumps(facts)

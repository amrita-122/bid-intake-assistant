"""Play the part of the Power Automate flow against a running server.

Sends the same JSON the flow's HTTP action sends (Outlook trigger fields + base64
attachments), follows the 202/Location polling pattern, saves the Adaptive Card for
previewing at https://adaptivecards.io/designer, and posts a Bid decision back.

    BID_INTAKE_FLOW_KEY=dev uv run bid-intake serve
    BID_INTAKE_FLOW_KEY=dev uv run python scripts/simulate_flow.py [http://127.0.0.1:8000]
"""

from __future__ import annotations

import base64
import email
import email.policy
import json
import os
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
base = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000").rstrip("/")
headers = {"X-API-Key": os.environ.get("BID_INTAKE_FLOW_KEY", "dev")}

msg = email.message_from_bytes((ROOT / "samples/GC-email-addendum-1.eml").read_bytes(), policy=email.policy.default)
pdf = ROOT / "samples/ITT-Harbourview-Transit-Facility.pdf"
payload = {
    "message_id": "sim-" + str(msg["Message-ID"] or msg["Subject"]),
    "subject": str(msg["Subject"]),
    "from": str(msg["From"]),
    "received": str(msg["Date"]),
    "body": msg.get_body(preferencelist=("html", "plain")).get_content(),
    "attachments": [
        {"name": pdf.name, "contentType": "application/pdf", "isInline": False,
         "contentBytes": base64.b64encode(pdf.read_bytes()).decode()},
        {"name": "image001.png", "contentType": "image/png", "isInline": True, "contentBytes": ""},
    ],
}

with httpx.Client(timeout=60) as c:
    r = c.post(f"{base}/api/flow/intake", json=payload, headers=headers)
    print("POST /api/flow/intake ->", r.status_code)
    while r.status_code == 202:
        wait = int(r.headers.get("Retry-After", "5"))
        print(f"  running, polling {r.headers['Location']} in {wait}s")
        time.sleep(wait)
        r = c.get(r.headers["Location"], headers=headers)
    r.raise_for_status()
    result = r.json()
    if result["status"] != "processed":
        sys.exit(json.dumps(result, indent=2))

    out = ROOT / "out"
    out.mkdir(exist_ok=True)
    (out / "adaptive-card.json").write_text(json.dumps(result["adaptive_card"], indent=2))
    (out / result["files"]["excel"]["name"]).write_bytes(base64.b64decode(result["files"]["excel"]["contentBytes"]))
    print(f"\n{result['project_name']}  |  due {result['bid_due']}  |  fit {result['fit_score']}/5")
    print("needs review:", result["review_reasons"] or "no")
    print("calendar events:", *[f"  {e['start']}  {e['subject']}" for e in result["calendar_events"]], sep="\n")
    print("skipped attachments:", result["skipped_attachments"])
    print(f"card -> {out / 'adaptive-card.json'} (paste into https://adaptivecards.io/designer)")

    d = c.post(f"{base}/api/flow/bids/{result['bid_id']}/decision", headers=headers,
               json={"decision": "bid", "decided_by": "Simulated estimator", "comments": "Good fit, check crane runway spec"})
    print("decision ->", d.json(), "\nreview:", result["review_url"])

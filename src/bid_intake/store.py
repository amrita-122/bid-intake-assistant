"""SQLite bid log: every processed package is saved so past bids can be searched and compared."""

from __future__ import annotations

import datetime as dt
import json
import os
import sqlite3
import uuid
from pathlib import Path

from .documents import SourceDoc, load_pdf, load_text
from .schema import BidSummary

DATA_DIR = Path(os.environ.get("BID_INTAKE_DATA", Path.cwd() / "data"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS bids (
    id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    project_name TEXT NOT NULL,
    issuer TEXT,
    location TEXT,
    bid_due TEXT,
    fit_score INTEGER,
    tonnage TEXT,
    summary_json TEXT NOT NULL,
    verification_json TEXT NOT NULL,
    model TEXT
);
CREATE TABLE IF NOT EXISTS documents (
    bid_id TEXT NOT NULL REFERENCES bids(id),
    title TEXT NOT NULL,
    kind TEXT NOT NULL,
    path TEXT NOT NULL
);
"""


def connect() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DATA_DIR / "bids.db")
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def save_bid(summary: BidSummary, docs: list[SourceDoc], verification: dict, model: str) -> str:
    bid_id = uuid.uuid4().hex[:12]
    folder = DATA_DIR / "files" / bid_id
    folder.mkdir(parents=True, exist_ok=True)
    bid_due = next((d.date for d in summary.key_dates if d.category == "bid_due" and d.date), None)
    with connect() as conn:
        conn.execute(
            "INSERT INTO bids VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (
                bid_id,
                dt.datetime.now().isoformat(timespec="seconds"),
                summary.project_name,
                summary.issuer,
                summary.location,
                bid_due,
                summary.bid_fit.score,
                summary.estimated_steel_tonnage,
                summary.model_dump_json(),
                json.dumps(verification),
                model,
            ),
        )
        for i, d in enumerate(docs):
            path = folder / f"{i:02d}.{'pdf' if d.kind == 'pdf' else 'txt'}"
            path.write_bytes(d.data) if d.kind == "pdf" else path.write_text(d.text)
            conn.execute("INSERT INTO documents VALUES (?,?,?,?)", (bid_id, d.title, d.kind, str(path)))
    return bid_id


def list_bids() -> list[dict]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT id, created_at, project_name, issuer, location, bid_due, fit_score, tonnage "
            "FROM bids ORDER BY created_at DESC"
        ).fetchall()
    return [dict(r) for r in rows]


def get_bid(bid_id: str) -> dict | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM bids WHERE id = ?", (bid_id,)).fetchone()
    if row is None:
        return None
    return {
        "id": row["id"],
        "created_at": row["created_at"],
        "model": row["model"],
        "summary": json.loads(row["summary_json"]),
        "verification": json.loads(row["verification_json"]),
    }


def get_summary(bid_id: str) -> BidSummary | None:
    bid = get_bid(bid_id)
    return BidSummary.model_validate(bid["summary"]) if bid else None


def load_docs(bid_id: str) -> list[SourceDoc]:
    with connect() as conn:
        rows = conn.execute("SELECT title, kind, path FROM documents WHERE bid_id = ?", (bid_id,)).fetchall()
    docs = []
    for r in rows:
        p = Path(r["path"])
        docs.append(load_pdf(r["title"], p.read_bytes()) if r["kind"] == "pdf" else load_text(r["title"], p.read_text()))
    return docs


def delete_bid(bid_id: str) -> None:
    with connect() as conn:
        conn.execute("DELETE FROM documents WHERE bid_id = ?", (bid_id,))
        conn.execute("DELETE FROM bids WHERE id = ?", (bid_id,))


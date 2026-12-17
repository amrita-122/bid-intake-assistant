"""Bid log: every processed package is saved so past bids can be searched and compared.

SQLite (a file under BID_INTAKE_DATA) by default, so it runs with no server. Set
BID_INTAKE_DB_URL (or DATABASE_URL, as Vercel's Postgres integration does) to a postgres://
URL to use Postgres instead, e.g. Neon on Vercel or RDS on AWS. The SQL is written once with
`?` placeholders; the few dialect differences (JSON functions, row order, blobs) are below.
With Postgres the source documents are stored in the database, since a serverless function
has no lasting disk; with SQLite they are files under data/files/.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import sqlite3
import uuid
from pathlib import Path

from .documents import SourceDoc, load_pdf, load_text
from . import profiles
from .pricing import cost_usd
from .schema import BidSummary

DATA_DIR = Path(os.environ.get("BID_INTAKE_DATA", Path.cwd() / "data"))
_url = os.environ.get("BID_INTAKE_DB_URL") or os.environ.get("DATABASE_URL") or ""
DB_URL = _url if _url.startswith(("postgres://", "postgresql://")) else ""
PG = bool(DB_URL)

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
    model TEXT,
    usage_json TEXT,
    duration_s REAL,
    flags_json TEXT,
    profile TEXT NOT NULL DEFAULT 'steel'
);
CREATE TABLE IF NOT EXISTS documents (
    bid_id TEXT NOT NULL REFERENCES bids(id),
    title TEXT NOT NULL,
    kind TEXT NOT NULL,
    path TEXT NOT NULL,
    content BLOB
);
CREATE TABLE IF NOT EXISTS decisions (
    bid_id TEXT NOT NULL REFERENCES bids(id),
    decision TEXT NOT NULL,
    decided_by TEXT,
    comments TEXT,
    decided_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS bid_versions (
    bid_id TEXT NOT NULL REFERENCES bids(id),
    version INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    label TEXT NOT NULL,
    documents_json TEXT NOT NULL,
    summary_json TEXT NOT NULL,
    verification_json TEXT NOT NULL,
    changes_json TEXT NOT NULL,
    model TEXT,
    usage_json TEXT,
    PRIMARY KEY (bid_id, version)
);
CREATE TABLE IF NOT EXISTS flow_jobs (
    id TEXT PRIMARY KEY,
    message_id TEXT UNIQUE,
    subject TEXT,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    finished_at TEXT,
    result_json TEXT
);
"""

def _json_get(column: str, key: str) -> str:
    return f"({column}::json ->> '{key}')" if PG else f"json_extract({column}, '$.{key}')"


# Latest decision per bid as a JSON string. SQLite breaks timestamp ties by insert order (rowid).
LATEST_DECISION = (
    "(SELECT json_build_object('decision', decision, 'decided_by', decided_by, 'comments', comments, "
    "'decided_at', decided_at)::text FROM decisions WHERE bid_id = bids.id ORDER BY decided_at DESC LIMIT 1)"
    if PG else
    "(SELECT json_object('decision', decision, 'decided_by', decided_by, 'comments', comments, "
    "'decided_at', decided_at) FROM decisions WHERE bid_id = bids.id ORDER BY decided_at DESC, rowid DESC LIMIT 1)"
)
NEWEST_FIRST = "created_at DESC" if PG else "created_at DESC, rowid DESC"


# Columns added after the first version. CREATE TABLE IF NOT EXISTS does not change an
# existing table, so older databases get them with ALTER TABLE on connect.
ADDED_COLUMNS = {
    "usage_json": "TEXT", "duration_s": "REAL", "flags_json": "TEXT", "profile": "TEXT NOT NULL DEFAULT 'steel'",
}


ADDED_DOC_COLUMNS = {"content": "BLOB"}


def _migrate(conn) -> None:
    for table, added in (("bids", ADDED_COLUMNS), ("documents", ADDED_DOC_COLUMNS)):
        if PG:
            for name, kind in added.items():
                conn.execute(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {name} {kind.replace('BLOB', 'BYTEA')}")
            continue
        have = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
        for name, kind in added.items():
            if name not in have:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")


class _PgConn:
    """psycopg connection that accepts the module's `?` placeholders; commits and closes on exit."""

    def __init__(self, conn):
        self._conn = conn

    def execute(self, sql: str, params: tuple | list = ()):
        return self._conn.execute(sql.replace("?", "%s"), params)

    def __enter__(self):
        self._conn.__enter__()
        return self

    def __exit__(self, *exc):
        return self._conn.__exit__(*exc)


_pg_ready = False


def connect():
    global _pg_ready
    if PG:
        import psycopg
        from psycopg.rows import dict_row

        conn = _PgConn(psycopg.connect(DB_URL, row_factory=dict_row, connect_timeout=10))
        if not _pg_ready:  # create tables once per process, not on every request
            with psycopg.connect(DB_URL) as setup:
                for stmt in filter(str.strip, SCHEMA.replace("BLOB", "BYTEA").split(";")):
                    setup.execute(stmt)
                _migrate(_PgConn(setup))
            _pg_ready = True
        return conn
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DATA_DIR / "bids.db")
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    _migrate(conn)
    return conn


def save_bid(
    summary: BidSummary,
    docs: list[SourceDoc],
    verification: dict,
    model: str,
    usage: dict | None = None,
    duration_s: float | None = None,
    flags: list[dict] | None = None,
) -> str:
    bid_id = uuid.uuid4().hex[:12]
    bid_due = _bid_due(summary)
    with connect() as conn:
        conn.execute(
            "INSERT INTO bids (id, created_at, project_name, issuer, location, bid_due, fit_score, tonnage, "
            "summary_json, verification_json, model, usage_json, duration_s, flags_json, profile) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                bid_id,
                dt.datetime.now().isoformat(timespec="seconds"),
                summary.project_name,
                summary.issuer,
                summary.location,
                bid_due,
                summary.bid_fit.score,
                profiles.headline(profiles.get(summary.profile), summary),
                summary.model_dump_json(),
                json.dumps(verification),
                model,
                json.dumps(usage or {}),
                duration_s,
                json.dumps(flags or []),
                summary.profile,
            ),
        )
        _store_docs(conn, bid_id, docs, start=0)
        _insert_version(conn, bid_id, 1, "Original package", docs, summary, verification, [], model, usage)
    return bid_id


def _bid_due(summary: BidSummary) -> str | None:
    return next((d.date for d in summary.key_dates if d.category == "bid_due" and d.date), None)


def _store_docs(conn, bid_id: str, docs: list[SourceDoc], start: int) -> None:
    sql = "INSERT INTO documents (bid_id, title, kind, path, content) VALUES (?,?,?,?,?)"
    if PG:  # no lasting disk on serverless hosts: keep the bytes in the database
        for d in docs:
            conn.execute(sql, (bid_id, d.title, d.kind, "", d.data if d.kind == "pdf" else d.text.encode()))
        return
    folder = DATA_DIR / "files" / bid_id
    folder.mkdir(parents=True, exist_ok=True)
    for i, d in enumerate(docs, start=start):
        path = folder / f"{i:02d}.{'pdf' if d.kind == 'pdf' else 'txt'}"
        path.write_bytes(d.data) if d.kind == "pdf" else path.write_text(d.text)
        conn.execute(sql, (bid_id, d.title, d.kind, str(path), None))


def _insert_version(conn, bid_id, version, label, docs, summary, verification, changes, model, usage) -> None:
    conn.execute(
        "INSERT INTO bid_versions VALUES (?,?,?,?,?,?,?,?,?,?)",
        (bid_id, version, _now(), label, json.dumps([d.title for d in docs]), summary.model_dump_json(),
         json.dumps(verification), json.dumps(changes), model, json.dumps(usage or {})),
    )


def add_version(
    bid_id: str,
    label: str,
    new_docs: list[SourceDoc],
    summary: BidSummary,
    verification: dict,
    changes: list[dict],
    model: str,
    usage: dict | None = None,
    duration_s: float | None = None,
    flags: list[dict] | None = None,
) -> int:
    """Record an addendum: store its documents, make the new summary current, keep the old one as a version."""
    with connect() as conn:
        n_docs = conn.execute("SELECT COUNT(*) AS n FROM documents WHERE bid_id = ?", (bid_id,)).fetchone()["n"]
        version = conn.execute(
            "SELECT COALESCE(MAX(version), 0) + 1 AS v FROM bid_versions WHERE bid_id = ?", (bid_id,)
        ).fetchone()["v"]
        if version == 1:  # bid saved before versions existed: keep its original summary as version 1
            row = conn.execute("SELECT * FROM bids WHERE id = ?", (bid_id,)).fetchone()
            titles = [r["title"] for r in conn.execute("SELECT title FROM documents WHERE bid_id = ?", (bid_id,))]
            conn.execute(
                "INSERT INTO bid_versions VALUES (?,?,?,?,?,?,?,?,?,?)",
                (bid_id, 1, row["created_at"], "Original package", json.dumps(titles), row["summary_json"],
                 row["verification_json"], "[]", row["model"], row["usage_json"] or "{}"),
            )
            version = 2
        _store_docs(conn, bid_id, new_docs, start=n_docs)
        conn.execute(
            "UPDATE bids SET project_name = ?, issuer = ?, location = ?, bid_due = ?, fit_score = ?, tonnage = ?, "
            "summary_json = ?, verification_json = ?, model = ?, usage_json = ?, duration_s = ?, flags_json = ? "
            "WHERE id = ?",
            (
                summary.project_name, summary.issuer, summary.location, _bid_due(summary), summary.bid_fit.score,
                profiles.headline(profiles.get(summary.profile), summary), summary.model_dump_json(),
                json.dumps(verification), model, json.dumps(usage or {}), duration_s, json.dumps(flags or []), bid_id,
            ),
        )
        _insert_version(conn, bid_id, version, label, new_docs, summary, verification, changes, model, usage)
    return version


def match_candidates() -> list[dict]:
    """Stored bids with the identifiers addenda are matched on, newest first."""
    with connect() as conn:
        rows = conn.execute(
            f"SELECT id, project_name, profile, {_json_get('summary_json', 'project_number')} AS project_number "
            f"FROM bids ORDER BY {NEWEST_FIRST}"
        ).fetchall()
    return [dict(r) for r in rows]


def versions(bid_id: str) -> list[dict]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT version, created_at, label, documents_json, changes_json FROM bid_versions "
            "WHERE bid_id = ? ORDER BY version", (bid_id,)
        ).fetchall()
    return [
        {"version": r["version"], "created_at": r["created_at"], "label": r["label"],
         "documents": json.loads(r["documents_json"]), "changes": json.loads(r["changes_json"])}
        for r in rows
    ]


def list_bids() -> list[dict]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT id, created_at, project_name, issuer, location, bid_due, fit_score, tonnage, profile, "
            f"{LATEST_DECISION} AS decision FROM bids ORDER BY created_at DESC"
        ).fetchall()
    return [{**dict(r), "decision": json.loads(r["decision"]) if r["decision"] else None} for r in rows]


def get_bid(bid_id: str) -> dict | None:
    with connect() as conn:
        row = conn.execute(f"SELECT *, {LATEST_DECISION} AS decision FROM bids WHERE id = ?", (bid_id,)).fetchone()
    if row is None:
        return None
    usage = json.loads(row["usage_json"]) if row["usage_json"] else {}
    prof = profiles.get(row["profile"])
    summary = json.loads(row["summary_json"])
    return {
        "id": row["id"],
        "created_at": row["created_at"],
        "model": row["model"],
        "profile": row["profile"],
        "summary": summary,
        "profile_info": {**prof.public(), "headline": profiles.headline(prof, BidSummary.model_validate(summary))},
        "verification": json.loads(row["verification_json"]),
        "decision": json.loads(row["decision"]) if row["decision"] else None,
        "flags": json.loads(row["flags_json"]) if row["flags_json"] else [],
        "versions": versions(bid_id),
        "run": {"usage": usage, "duration_s": row["duration_s"], "cost_usd": cost_usd(row["model"] or "", usage)},
    }


def get_summary(bid_id: str) -> BidSummary | None:
    bid = get_bid(bid_id)
    return BidSummary.model_validate(bid["summary"]) if bid else None


def load_docs(bid_id: str) -> list[SourceDoc]:
    with connect() as conn:
        rows = conn.execute("SELECT title, kind, path, content FROM documents WHERE bid_id = ?", (bid_id,)).fetchall()
    docs = []
    for r in rows:
        data = bytes(r["content"]) if r["content"] is not None else Path(r["path"]).read_bytes()
        docs.append(load_pdf(r["title"], data) if r["kind"] == "pdf" else load_text(r["title"], data.decode()))
    return docs


def delete_bid(bid_id: str) -> None:
    """Delete a bid everywhere: rows, the flow job that produced it, and the stored source files."""
    with connect() as conn:
        conn.execute("DELETE FROM documents WHERE bid_id = ?", (bid_id,))
        conn.execute("DELETE FROM decisions WHERE bid_id = ?", (bid_id,))
        conn.execute("DELETE FROM bid_versions WHERE bid_id = ?", (bid_id,))
        conn.execute(f"DELETE FROM flow_jobs WHERE {_json_get('result_json', 'bid_id')} = ?", (bid_id,))
        conn.execute("DELETE FROM bids WHERE id = ?", (bid_id,))
    folder = DATA_DIR / "files" / bid_id
    if bid_id and folder.resolve().parent == (DATA_DIR / "files").resolve():  # never outside files/
        shutil.rmtree(folder, ignore_errors=True)


def _now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def save_decision(bid_id: str, decision: str, decided_by: str, comments: str) -> None:
    with connect() as conn:
        conn.execute("INSERT INTO decisions VALUES (?,?,?,?,?)", (bid_id, decision, decided_by, comments, _now()))


# ---------- Power Automate jobs ----------


def create_job(job_id: str, message_id: str | None, subject: str) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO flow_jobs (id, message_id, subject, status, created_at) VALUES (?,?,?,?,?)",
            (job_id, message_id, subject, "running", _now()),
        )


def finish_job(job_id: str, status: str, result: dict) -> None:
    with connect() as conn:
        conn.execute(
            "UPDATE flow_jobs SET status = ?, finished_at = ?, result_json = ? WHERE id = ?",
            (status, _now(), json.dumps(result), job_id),
        )


def get_job(job_id: str) -> dict | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM flow_jobs WHERE id = ?", (job_id,)).fetchone()
    return dict(row) if row else None


def job_for_message(message_id: str) -> str | None:
    with connect() as conn:
        row = conn.execute("SELECT id FROM flow_jobs WHERE message_id = ?", (message_id,)).fetchone()
    return row["id"] if row else None


def fail_stale_jobs() -> None:
    """Jobs left 'running' by a server restart will never finish; fail them so the flow stops polling."""
    with connect() as conn:
        conn.execute(
            "UPDATE flow_jobs SET status = 'failed', finished_at = ?, result_json = ? WHERE status = 'running'",
            (_now(), json.dumps({"status": "failed", "error": "Server restarted while processing; resend the email."})),
        )

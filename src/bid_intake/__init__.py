"""Bid Intake Assistant: turn a bid package into a verified summary, Excel tracker and calendar."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(prog="bid-intake", description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    serve = sub.add_parser("serve", help="Run the web app")
    serve.add_argument("--port", type=int, default=8000)
    serve.add_argument("--host", default="127.0.0.1")

    ext = sub.add_parser("extract", help="Process files from the command line")
    ext.add_argument("files", nargs="+", type=Path, help="PDF, EML or TXT files")
    ext.add_argument("--out", type=Path, default=Path("out"), help="Output folder")

    args = parser.parse_args()

    if args.cmd == "serve":
        import uvicorn

        uvicorn.run("bid_intake.app:app", host=args.host, port=args.port)
        return

    from .calendar_export import build_ics
    from .documents import DocumentError, load_upload
    from .excel_export import build_workbook
    from .extractor import ExtractionError, extract_bid

    try:
        docs = [load_upload(p.name, p.read_bytes()) for p in args.files]
        print(f"Reading {len(docs)} document(s)…", file=sys.stderr)
        result = extract_bid(docs)
    except (DocumentError, ExtractionError, OSError) as exc:
        sys.exit(f"error: {exc}")

    args.out.mkdir(parents=True, exist_ok=True)
    s = result.summary
    (args.out / "summary.json").write_text(s.model_dump_json(indent=2))
    (args.out / "intake.xlsx").write_bytes(build_workbook(s))
    (args.out / "dates.ics").write_text(build_ics(s))
    print(f"\n{s.project_name}\n{s.executive_summary}\n")
    print(f"Bid fit: {s.bid_fit.score}/5  |  quotes checked: {result.verification}")
    print(f"Tokens: {result.usage}")
    print(f"Wrote {args.out}/summary.json, intake.xlsx, dates.ics")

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

    ev = sub.add_parser("eval", help="Score a stored extraction against hand-written labels (no API calls)")
    ev.add_argument("--labels", type=Path, default=Path("evals/harbourview_labels.json"))
    ev.add_argument("--bid", help="Bid id (default: newest stored bid whose name matches the labels' package)")
    ev.add_argument("--fixture", action="store_true", help="Score the offline test fixture instead of a stored bid")

    args = parser.parse_args()

    if args.cmd == "eval":
        _eval(args)
        return

    if args.cmd == "serve":
        import uvicorn

        uvicorn.run("bid_intake.app:app", host=args.host, port=args.port)
        return

    from .calendar_export import build_ics
    from .documents import DocumentError, check_package, load_upload
    from .excel_export import build_workbook
    from .extractor import ExtractionError, extract_bid
    from .guard import scan_docs
    from .pricing import cost_usd

    try:
        docs = [load_upload(p.name, p.read_bytes()) for p in args.files]
        check_package(docs)
        for f in scan_docs(docs):
            print(f"warning: possible prompt injection in {f['document']} p.{f['page']}: {f['snippet']}", file=sys.stderr)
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
    cost = cost_usd(result.model, result.usage)
    print(f"Tokens: {result.usage}" + (f"  (≈ ${cost:.2f})" if cost is not None else ""))
    print(f"Wrote {args.out}/summary.json, intake.xlsx, dates.ics")


def _eval(args: argparse.Namespace) -> None:
    import json

    from . import store
    from .evaluate import format_report, score
    from .schema import BidSummary

    labels = json.loads(args.labels.read_text())
    if args.fixture:
        fixture = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "sample_summary.json"
        print(format_report("offline fixture (hand-written, not model output)",
                            score(BidSummary.model_validate_json(fixture.read_text()), labels)))
        return
    bid_id = args.bid
    if not bid_id:
        key = labels["package"].split(" - ")[0].split("(")[0].strip().lower()
        match = next((b for b in store.list_bids() if key in b["project_name"].lower()), None)
        if not match:
            sys.exit(f"No stored bid matches '{key}'. Run the sample package first, or pass --bid.")
        bid_id = match["id"]
    bid = store.get_bid(bid_id)
    if not bid:
        sys.exit(f"Bid {bid_id} not found.")
    result = score(BidSummary.model_validate(bid["summary"]), labels, bid["verification"])
    print(format_report(f"bid {bid_id} ({bid['model']}, {bid['created_at']})", result))

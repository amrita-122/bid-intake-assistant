"""Excel workbook an estimator can work from: summary plus trackable checklists."""

from __future__ import annotations

import io

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.worksheet import Worksheet

from . import profiles
from .schema import BidSummary, SourceRef

HEADER_FILL = PatternFill("solid", fgColor="1F3A5F")
HEADER_FONT = Font(bold=True, color="FFFFFF")
WRAP = Alignment(wrap_text=True, vertical="top")
STATUS_FILLS = {
    "verified": PatternFill("solid", fgColor="D9F2E3"),
    "partial": PatternFill("solid", fgColor="FFF2CC"),
    "unverified": PatternFill("solid", fgColor="F8D7DA"),
}
SEVERITY_FILLS = {
    "high": PatternFill("solid", fgColor="F8D7DA"),
    "medium": PatternFill("solid", fgColor="FFF2CC"),
    "low": PatternFill("solid", fgColor="E8EEF5"),
}


def _src(ref: SourceRef | None) -> tuple[str, str, str]:
    if ref is None:
        return "", "", ""
    page = ref.verified_page or ref.page
    where = f"{ref.document}" + (f" p.{page}" if page else "")
    return where, ref.quote, ref.verification


def _table(ws: Worksheet, headers: list[str], rows: list[list], widths: list[int]) -> None:
    ws.append(headers)
    for cell in ws[1]:
        cell.fill, cell.font, cell.alignment = HEADER_FILL, HEADER_FONT, WRAP
    for row in rows:
        ws.append(row)
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = WRAP
    ws.freeze_panes = "A2"
    if rows:
        ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{len(rows) + 1}"
    # Colour the verification column if present.
    if "Check" in headers:
        col = headers.index("Check") + 1
        for r in range(2, len(rows) + 2):
            cell = ws.cell(row=r, column=col)
            if cell.value in STATUS_FILLS:
                cell.fill = STATUS_FILLS[cell.value]


def _dropdown(ws: Worksheet, col_letter: str, n_rows: int, options: list[str]) -> None:
    if n_rows == 0:
        return
    dv = DataValidation(type="list", formula1='"' + ",".join(options) + '"', allow_blank=True)
    ws.add_data_validation(dv)
    dv.add(f"{col_letter}2:{col_letter}{n_rows + 1}")


def build_workbook(s: BidSummary) -> bytes:
    wb = Workbook()
    prof = profiles.get(s.profile)

    ws = wb.active
    ws.title = "Summary"
    fields = [
        ("Project", s.project_name),
        ("Bid type", prof.name),
        ("Project #", s.project_number),
        ("Owner", s.owner),
        ("Issued by", s.issuer),
        ("Location", s.location),
        ("Project type", s.project_type),
        ("Solicitation", s.solicitation_type),
        ("Submission method", s.submission_method),
        ("Bid validity", s.bid_validity),
        (prof.headline_label, profiles.headline(prof, s)),
        ("Bid fit (1-5)", s.bid_fit.score),
        ("Fit rationale", s.bid_fit.rationale),
        ("Positives", "\n".join(f"• {p}" for p in s.bid_fit.positives)),
        ("Concerns", "\n".join(f"• {c}" for c in s.bid_fit.concerns)),
        ("Summary", s.executive_summary),
    ]
    ws["A1"] = s.project_name
    ws["A1"].font = Font(bold=True, size=14, color="1F3A5F")
    for i, (k, v) in enumerate(fields, start=3):
        ws.cell(row=i, column=1, value=k).font = Font(bold=True)
        ws.cell(row=i, column=2, value=v).alignment = WRAP
    ws.column_dimensions["A"].width = 20
    ws.column_dimensions["B"].width = 100
    row = len(fields) + 4
    if s.contacts:
        ws.cell(row=row, column=1, value="Contacts").font = Font(bold=True, size=12)
        for c in s.contacts:
            row += 1
            line = " | ".join(x for x in (c.name, c.role, c.organization, c.email, c.phone) if x)
            ws.cell(row=row, column=2, value=line)

    _table(
        wb.create_sheet("Key Dates"),
        ["Date", "Time", "Event", "Category", "Mandatory", "Notes", "Source", "Quote", "Check"],
        [
            [d.date, d.time, d.label, d.category, "Yes" if d.mandatory else "No", d.notes, *_src(d.source)]
            for d in sorted(s.key_dates, key=lambda d: (d.date or "9999", d.time or ""))
        ],
        [12, 8, 30, 18, 10, 40, 28, 50, 12],
    )

    if s.key_facts:
        _table(
            wb.create_sheet("Key Facts"),
            ["Topic", "What the documents say", "Source", "Quote", "Check"],
            [[f.label, f.value, *_src(f.source)] for f in s.key_facts],
            [28, 60, 28, 50, 12],
        )

    scope = wb.create_sheet("Scope")
    _table(
        scope,
        ["Item", "Category", "Status", "Spec section", "Quantity", "Notes", "Source", "Quote", "Check", "Estimator notes"],
        [
            [x.item, x.category, x.status, x.spec_section, x.quantity, x.notes, *_src(x.source), ""]
            for x in s.scope_items
        ],
        [36, 18, 12, 12, 14, 40, 28, 50, 12, 30],
    )

    # Doubles as a compliance matrix: one row per requirement, with where it came from,
    # whether we comply, and where our response shows it.
    req = wb.create_sheet(prof.compliance_sheet)
    reqs = sorted(s.requirements, key=lambda r: not r.mandatory)  # mandatory (pass/fail) first
    _table(
        req,
        ["#", "Requirement", "Category", "Mandatory", "Source", "Quote", "Check",
         "We comply?", "Evidence / response section", "Owner", "Status"],
        [
            [i, r.requirement, r.category, "Yes" if r.mandatory else "No", *_src(r.source), "Unknown", "", "", "Not started"]
            for i, r in enumerate(reqs, 1)
        ],
        [5, 50, 16, 10, 28, 50, 12, 12, 34, 16, 14],
    )
    _dropdown(req, "H", len(reqs), ["Meets", "Partial", "Gap", "Unknown", "N/A"])
    _dropdown(req, "K", len(reqs), ["Not started", "In progress", "Done", "N/A"])

    if s.evaluation_criteria:
        _table(
            wb.create_sheet("Evaluation"),
            ["Criterion", "Weight / points", "Source", "Quote", "Check"],
            [[c.criterion, c.weight, *_src(c.source)] for c in s.evaluation_criteria],
            [50, 16, 28, 50, 12],
        )

    risks = wb.create_sheet("Risks")
    _table(
        risks,
        ["Severity", "Risk", "Description", "Recommendation", "Source", "Quote", "Check"],
        [[r.severity, r.title, r.description, r.recommendation, *_src(r.source)] for r in s.risks],
        [10, 30, 50, 45, 28, 45, 12],
    )
    for r in range(2, len(s.risks) + 2):
        cell = risks.cell(row=r, column=1)
        if cell.value in SEVERITY_FILLS:
            cell.fill = SEVERITY_FILLS[cell.value]

    rfi = wb.create_sheet("RFIs & Conflicts")
    _table(
        rfi,
        ["#", "Type", "Question / Conflict", "Why it matters", "Status", "Response"],
        [[i, "RFI", q.question, q.reason, "Draft", ""] for i, q in enumerate(s.clarification_questions, 1)]
        + [
            [len(s.clarification_questions) + i, "Conflict", f"{c.topic}: {c.details}", c.likely_current, "Draft", ""]
            for i, c in enumerate(s.conflicts, 1)
        ],
        [5, 10, 60, 50, 10, 40],
    )
    _dropdown(rfi, "E", len(s.clarification_questions) + len(s.conflicts), ["Draft", "Sent", "Answered", "Closed"])

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()

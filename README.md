# Bid Intake Assistant

Turns a bid package (tender PDFs, spec sections, addenda and the GC's email) into a
**verified** intake summary for a structural steel estimating team, plus an Excel tracker
and calendar entries. You can then ask follow-up questions and get answers with page
citations.

Built as a prototype for the *AI & Automation Developer* role (Estimating & Sales backlog).

![Overview of a real public tender: City of Winnipeg Tender 329-2025](docs/overview.png)

## Tested on a real tender

The screenshots come from a public **City of Winnipeg tender (No. 329-2025, Midtown Bridge
Maintenance Repairs)**, an 86-page bid package with structural steel supply, erection and
coatings sections. The output was checked by hand against the PDF:

- **73/73 source quotes verified** against the document text.
- **Steel quantity read from an image.** The 12,428.98 kg bill of material on page 54 is a
  table image with no text layer. The app read it and broke it down correctly (≈8.5 t bracing,
  3.6 t cover plates, 0.3 t bearing plates).
- **Errors in the tender itself were caught.** Lead content ppm values are swapped
  (0.085% wt is 850 ppm, not 3,300), and the field-welding clause points to clause E10.13.2,
  which doesn't exist.
- **Sensible bid-fit judgment.** It scored the job 2/5 for a steel fabricator: only about 12 t of
  steel inside a prime contract with jacking, river platforms, lead abatement and traffic control.

Hovering a ✓ shows the exact quote the fact was taken from, so an estimator can check it in
seconds instead of searching 86 pages:

![Hovering a source shows the verified quote](docs/quote-check.png)

![Conflicts and inconsistencies flagged in the tender](docs/conflicts.png)

On the fictional sample package, the app compares the tender with the GC's follow-up email
and flags that Addendum 1 moved the closing date:

![Addendum email moves the closing date](docs/sample-addendum-conflict.png)

The Excel export gives estimators a tracker they can keep working in. It has a summary sheet,
and a requirements checklist with source pages, the verification result and a status column:

![Excel tracker summary sheet](docs/excel-summary.png)

![Excel requirements checklist with verification and status](docs/excel-requirements.png)

> The ✓ check confirms that each quote really appears in the source. It does not prove that the
> conclusion drawn from the quote is correct, so a person still reviews the output before it is
> used for pricing.

## What it does

| Step | What happens |
|---|---|
| **Read** | Upload PDFs (specs, ITTs, drawings), `.eml` emails, or paste email text. Claude reads the PDFs natively, including scanned pages and drawings. |
| **Extract** | Claude returns JSON that is validated against a Pydantic schema (`schema.py`): key dates, scope inclusions and exclusions by Div 05 section, requirements (bonding, CWB/CSA W47.1, insurance), risks, conflicts between documents, RFI-ready questions, and a 1–5 bid-fit score. |
| **Verify** | Each extracted fact includes a verbatim quote and a page number. `verify.py` searches the PDF text for every quote and marks it ✓ verified, ≈ partial or ✕ not found. If the quote is on a different page, it records the correct page. Scanned pages are flagged as not checkable. |
| **Detect conflicts** | Disagreements between documents are flagged, for example when an addendum email moves the closing date. |
| **Export** | Excel workbook with 6 sheets. Requirements have status/owner dropdowns, RFIs have a status column and verification cells are colour-coded. An `.ics` file puts deadlines in Outlook, with a 2-day reminder before bid closing. JSON export is also available. |
| **Bid log** | Every package is saved to SQLite with its source files, so past bids can be reopened and compared. |
| **Ask** | Q&A over the stored package using Claude's native citations, with answers that link to pages. The documents are prompt-cached, so follow-up questions cost less. |

## Run it

```bash
uv sync
export ANTHROPIC_API_KEY=sk-ant-...
uv run python samples/make_sample.py      # creates a fictional sample package
uv run bid-intake serve                   # http://127.0.0.1:8000
```

Click **Try the sample package**, or drop in your own documents.

Command line:

```bash
uv run bid-intake extract samples/*.pdf samples/*.eml --out out/
# -> out/summary.json, out/intake.xlsx, out/dates.ics
```

To work on the UI without an API key, run `BID_INTAKE_OFFLINE=1 uv run bid-intake serve`. It uses a hand-written fixture and shows a clear banner saying so.

Tests (offline, no API calls): `uv run pytest`

## Configuration

| Variable | Default | |
|---|---|---|
| `ANTHROPIC_API_KEY` | none | Required for real extraction |
| `BID_INTAKE_MODEL` | `claude-opus-5-5` | |
| `BID_INTAKE_EFFORT` | `high` | `medium` is faster and cheaper |
| `BID_INTAKE_DATA` | `./data` | SQLite DB and stored files |

## Design decisions

- **Validated JSON instead of free text.** Claude returns JSON that is checked against a Pydantic schema. If it fails validation, the error goes back to Claude once for a corrected version. Category fields accept close variations ("By Others" becomes `by_others`). The API's grammar-constrained structured outputs were tried first, but this schema is too large for them.
- **Trust but verify.** LLM output can look right and still be wrong. Every fact carries a quote, and the app checks each quote against the source mechanically. Estimators review only what is flagged.
- **Conflicts are first-class.** Addenda change things. Showing the conflict and the likely current value is safer than silently picking one.
- **Excel as the hand-off.** Estimators already work in Excel, so the output is a tracker they can keep using.
- **Reliability.** Streaming avoids timeouts on large packages. Server-side refusal fallbacks are enabled. The code handles refusal and `max_tokens` stop reasons and maps API errors to clear messages.
- **No build step.** FastAPI serves a plain HTML/JS front end, which keeps the app easy for others to support.

## Project layout

```
src/bid_intake/
  schema.py           Pydantic schema (what gets extracted)
  documents.py        PDF / EML / text loading
  extractor.py        Claude calls: extraction + cited Q&A
  verify.py           quote grounding check
  excel_export.py     Excel tracker
  calendar_export.py  .ics deadlines
  store.py            SQLite bid log
  app.py              FastAPI app
  static/             UI
samples/make_sample.py  fictional sample package generator
tests/                  offline tests
```

## Limitations and next steps

- Packages are limited to 32 MB / 600 pages per request. Full drawing sets would need splitting, or a first pass that classifies documents and then extracts per document.
- Next integrations: run it from a shared Outlook mailbox using Power Automate, write the summary to SharePoint or the estimating system, and post a Teams card when a new ITT arrives.
- Historical search: embed past bid summaries so estimators can ask "what did we bid on similar transit facilities?"
- Evaluation: build a small labelled set from real past bids to measure extraction accuracy before rollout.

The sample documents are fictional. Real public tenders are available on Bids&Tenders, MERX and Biddingo.

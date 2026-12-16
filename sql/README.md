# SQL Server / Azure SQL

The prototype keeps its bid log in SQLite so it runs with no server. These scripts are the same
data model for SQL Server or Azure SQL, so it can sit next to existing company data and feed
Power BI, Excel or SSRS.

| File | What it does |
|---|---|
| `sqlserver/001_schema.sql` | Tables `bid.Bids`, `bid.Documents`, `bid.Decisions`, `bid.FlowJobs`, with check constraints, an index on due date, and a filtered unique index that de-duplicates Power Automate runs by Outlook message id |
| `sqlserver/002_reporting_views.sql` | `vBidPipeline` (what's due, fit, decision, review counts), `vNeedsReview` (the estimator's check queue), `vFitVsDecision` (does the 1–5 score agree with what people decide?), `vKeyDates` (every date as a row, via `OPENJSON`), `vMonthlyVolume` (packages and API cost per month) |

**Design.** The full extraction stays as JSON (`SummaryJson`, checked with `ISJSON`), so the table
doesn't change each time the extraction schema gains a field. Fields people filter on are real
columns, and repeating parts are exposed as rows with `OPENJSON`. Decisions are append-only, and
`vLatestDecision` uses `ROW_NUMBER()` to show the newest one.

**Tested** on SQL Server 2022 (Docker) with the two stored extractions loaded. Two bugs were found
and fixed by running it: the filtered index needs `QUOTED_IDENTIFIER ON` (sqlcmd doesn't set it by
default), and a real tonnage string was longer than the first column size.

```bash
sqlcmd -S <server> -d <db> -i sql/sqlserver/001_schema.sql
sqlcmd -S <server> -d <db> -i sql/sqlserver/002_reporting_views.sql
```

Not built yet: making the app write to SQL Server directly (a store backend using `pyodbc`).

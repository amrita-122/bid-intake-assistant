/*
  Reporting views for the bid log (T-SQL). Built to be read directly by Power BI, Excel
  (Get Data > SQL Server) or SSRS.
*/

-- Required for the filtered index and for views over JSON; sqlcmd does not set them by default.
SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
GO

-- Latest decision per bid. ROW_NUMBER keeps the history in bid.Decisions but shows one row.
CREATE OR ALTER VIEW bid.vLatestDecision AS
SELECT BidId, Decision, DecidedBy, Comments, DecidedAt
FROM (
    SELECT d.*, ROW_NUMBER() OVER (PARTITION BY d.BidId ORDER BY d.DecidedAt DESC, d.DecisionId DESC) AS rn
    FROM bid.Decisions AS d
) AS x
WHERE rn = 1;
GO

-- 1. Bid pipeline: what is due, how good a fit, decided or not, and does it need review.
CREATE OR ALTER VIEW bid.vBidPipeline AS
SELECT
    b.BidId,
    b.ProjectName,
    b.Issuer,
    b.Location,
    b.BidDue,
    DATEDIFF(day, CAST(SYSDATETIME() AS date), b.BidDue)          AS DaysLeft,
    b.FitScore,
    b.Tonnage,
    COALESCE(ld.Decision, 'pending')                               AS Decision,
    ld.DecidedBy,
    CAST(JSON_VALUE(b.VerificationJson, '$.verified')   AS int)    AS QuotesVerified,
    CAST(JSON_VALUE(b.VerificationJson, '$.unverified') AS int)    AS QuotesUnverified,
    (SELECT COUNT(*) FROM OPENJSON(b.SummaryJson, '$.conflicts'))  AS Conflicts,
    (SELECT COUNT(*) FROM OPENJSON(b.FlagsJson))                   AS InjectionFlags,
    b.CostUsd,
    b.CreatedAt
FROM bid.Bids AS b
LEFT JOIN bid.vLatestDecision AS ld ON ld.BidId = b.BidId;
GO

-- 2. Review queue: bids an estimator must check by hand before trusting the summary.
CREATE OR ALTER VIEW bid.vNeedsReview AS
SELECT BidId, ProjectName, BidDue, DaysLeft, QuotesUnverified, Conflicts, InjectionFlags
FROM bid.vBidPipeline
WHERE Decision = 'pending'
  AND (QuotesUnverified > 0 OR Conflicts > 0 OR InjectionFlags > 0 OR BidDue IS NULL);
GO

-- 3. Fit score vs. the estimator's decision: does the 1-5 score agree with what people decide?
--    If 4-5 scores are often "no bid", the scoring prompt is missing something the team weighs.
CREATE OR ALTER VIEW bid.vFitVsDecision AS
SELECT
    b.FitScore,
    COUNT(*)                                                       AS Bids,
    SUM(CASE WHEN ld.Decision = 'bid'    THEN 1 ELSE 0 END)        AS DecidedBid,
    SUM(CASE WHEN ld.Decision = 'no_bid' THEN 1 ELSE 0 END)        AS DecidedNoBid,
    SUM(CASE WHEN ld.Decision IS NULL    THEN 1 ELSE 0 END)        AS Pending,
    CAST(100.0 * SUM(CASE WHEN ld.Decision = 'bid' THEN 1 ELSE 0 END)
         / NULLIF(SUM(CASE WHEN ld.Decision IS NOT NULL THEN 1 ELSE 0 END), 0) AS decimal(5,1)) AS PctBid
FROM bid.Bids AS b
LEFT JOIN bid.vLatestDecision AS ld ON ld.BidId = b.BidId
GROUP BY b.FitScore;
GO

-- 4. Every key date of every bid as rows (for a calendar or Gantt visual in Power BI).
CREATE OR ALTER VIEW bid.vKeyDates AS
SELECT
    b.BidId,
    b.ProjectName,
    kd.Label,
    kd.Category,
    TRY_CAST(kd.[Date] AS date) AS EventDate,
    kd.[Time]                   AS EventTime,
    kd.Mandatory,
    kd.Verification
FROM bid.Bids AS b
CROSS APPLY OPENJSON(b.SummaryJson, '$.key_dates')
WITH (
    Label        nvarchar(300) '$.label',
    Category     varchar(40)   '$.category',
    [Date]       varchar(10)   '$.date',
    [Time]       varchar(5)    '$.time',
    Mandatory    bit           '$.mandatory',
    Verification varchar(20)   '$.source.verification'
) AS kd;
GO

-- 5. Monthly volume and API cost: how many packages came in and what the extraction cost.
CREATE OR ALTER VIEW bid.vMonthlyVolume AS
SELECT
    DATEFROMPARTS(YEAR(CreatedAt), MONTH(CreatedAt), 1) AS [Month],
    COUNT(*)                                            AS Packages,
    SUM(CostUsd)                                        AS ApiCostUsd,
    AVG(DurationSeconds)                                AS AvgSeconds,
    AVG(CAST(FitScore AS decimal(3,1)))                 AS AvgFit
FROM bid.Bids
GROUP BY DATEFROMPARTS(YEAR(CreatedAt), MONTH(CreatedAt), 1);
GO

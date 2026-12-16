/*
  Bid Intake Assistant - SQL Server / Azure SQL schema (T-SQL).

  The prototype stores its bid log in SQLite (src/bid_intake/store.py) so it runs with no
  server. This script is the same data model for SQL Server, the path for running it at a
  company that already reports from SQL Server:

  - The whole extraction stays as JSON (summary_json) so the schema doesn't change every
    time the extraction schema gains a field. The fields people filter and report on are
    real columns (bid_due, fit_score, issuer, ...), and the repeating parts (key dates,
    requirements) are exposed as views with OPENJSON (see 002_reporting_views.sql).
  - ISJSON check constraints reject malformed JSON at write time.
  - Decisions are append-only (history is kept); the latest one wins in the views.

  Requires SQL Server 2016+ or Azure SQL (OPENJSON / ISJSON / JSON_VALUE).
*/

-- Required for the filtered index and for views over JSON; sqlcmd does not set them by default.
SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
GO

IF SCHEMA_ID('bid') IS NULL EXEC('CREATE SCHEMA bid');
GO

CREATE TABLE bid.Bids (
    BidId            char(12)       NOT NULL CONSTRAINT PK_Bids PRIMARY KEY,
    CreatedAt        datetime2(0)   NOT NULL CONSTRAINT DF_Bids_CreatedAt DEFAULT SYSUTCDATETIME(),
    ProjectName      nvarchar(300)  NOT NULL,
    Issuer           nvarchar(200)  NULL,
    Location         nvarchar(200)  NULL,
    BidDue           date           NULL,
    FitScore         tinyint        NULL CONSTRAINT CK_Bids_FitScore CHECK (FitScore BETWEEN 1 AND 5),
    Tonnage          nvarchar(1000) NULL,   -- free text as written, e.g. "Approx. 12.4 t (12,428.98 kg in Table E10.1 ...)"
    Model            varchar(60)    NULL,
    DurationSeconds  decimal(8,1)   NULL,
    CostUsd          decimal(10,4)  NULL,
    SummaryJson      nvarchar(max)  NOT NULL CONSTRAINT CK_Bids_SummaryJson CHECK (ISJSON(SummaryJson) = 1),
    VerificationJson nvarchar(max)  NOT NULL CONSTRAINT CK_Bids_VerificationJson CHECK (ISJSON(VerificationJson) = 1),
    UsageJson        nvarchar(max)  NULL     CONSTRAINT CK_Bids_UsageJson CHECK (UsageJson IS NULL OR ISJSON(UsageJson) = 1),
    FlagsJson        nvarchar(max)  NULL     CONSTRAINT CK_Bids_FlagsJson CHECK (FlagsJson IS NULL OR ISJSON(FlagsJson) = 1),
    Profile          varchar(30)    NOT NULL CONSTRAINT DF_Bids_Profile DEFAULT 'steel'   -- trade profile: steel, it_rfp, ...
);
GO

-- The estimating pipeline is read by due date far more than by anything else.
CREATE INDEX IX_Bids_BidDue ON bid.Bids (BidDue) INCLUDE (ProjectName, Issuer, FitScore);
GO

CREATE TABLE bid.Documents (
    DocumentId  int IDENTITY(1,1) NOT NULL CONSTRAINT PK_Documents PRIMARY KEY,
    BidId       char(12)      NOT NULL CONSTRAINT FK_Documents_Bids REFERENCES bid.Bids (BidId) ON DELETE CASCADE,
    Title       nvarchar(300) NOT NULL,
    Kind        varchar(10)   NOT NULL CONSTRAINT CK_Documents_Kind CHECK (Kind IN ('pdf', 'text')),
    StoragePath nvarchar(500) NOT NULL   -- e.g. SharePoint/Blob URL; files are not stored in the database
);
GO

CREATE INDEX IX_Documents_BidId ON bid.Documents (BidId);
GO

-- Every extraction of a bid: version 1 is the original package, later ones are addenda.
-- Bids holds the current summary; this keeps the history and what each addendum changed.
CREATE TABLE bid.BidVersions (
    BidId            char(12)      NOT NULL CONSTRAINT FK_BidVersions_Bids REFERENCES bid.Bids (BidId) ON DELETE CASCADE,
    Version          int           NOT NULL,
    CreatedAt        datetime2(0)  NOT NULL CONSTRAINT DF_BidVersions_CreatedAt DEFAULT SYSUTCDATETIME(),
    Label            nvarchar(60)  NOT NULL,   -- "Original package", "Addendum 2"
    DocumentsJson    nvarchar(max) NOT NULL CONSTRAINT CK_BidVersions_DocumentsJson CHECK (ISJSON(DocumentsJson) = 1),
    SummaryJson      nvarchar(max) NOT NULL CONSTRAINT CK_BidVersions_SummaryJson CHECK (ISJSON(SummaryJson) = 1),
    VerificationJson nvarchar(max) NOT NULL CONSTRAINT CK_BidVersions_VerificationJson CHECK (ISJSON(VerificationJson) = 1),
    ChangesJson      nvarchar(max) NOT NULL CONSTRAINT CK_BidVersions_ChangesJson CHECK (ISJSON(ChangesJson) = 1),
    Model            varchar(60)   NULL,
    UsageJson        nvarchar(max) NULL,
    CONSTRAINT PK_BidVersions PRIMARY KEY (BidId, Version)
);
GO

CREATE TABLE bid.Decisions (
    DecisionId int IDENTITY(1,1) NOT NULL CONSTRAINT PK_Decisions PRIMARY KEY,
    BidId      char(12)       NOT NULL CONSTRAINT FK_Decisions_Bids REFERENCES bid.Bids (BidId) ON DELETE CASCADE,
    Decision   varchar(10)    NOT NULL CONSTRAINT CK_Decisions_Decision CHECK (Decision IN ('bid', 'no_bid')),
    DecidedBy  nvarchar(200)  NULL,
    Comments   nvarchar(2000) NULL,
    DecidedAt  datetime2(0)   NOT NULL CONSTRAINT DF_Decisions_DecidedAt DEFAULT SYSUTCDATETIME()
);
GO

CREATE INDEX IX_Decisions_BidId_DecidedAt ON bid.Decisions (BidId, DecidedAt DESC);
GO

CREATE TABLE bid.FlowJobs (
    JobId      char(12)      NOT NULL CONSTRAINT PK_FlowJobs PRIMARY KEY,
    MessageId  nvarchar(400) NULL,
    Subject    nvarchar(400) NULL,
    Status     varchar(10)   NOT NULL CONSTRAINT CK_FlowJobs_Status CHECK (Status IN ('running', 'done', 'failed')),
    CreatedAt  datetime2(0)  NOT NULL CONSTRAINT DF_FlowJobs_CreatedAt DEFAULT SYSUTCDATETIME(),
    FinishedAt datetime2(0)  NULL,
    ResultJson nvarchar(max) NULL CONSTRAINT CK_FlowJobs_ResultJson CHECK (ResultJson IS NULL OR ISJSON(ResultJson) = 1)
);
GO

-- One job per Outlook message: a retried flow run finds the existing job instead of paying
-- for a second extraction. Filtered so emails without an id are still allowed.
CREATE UNIQUE INDEX UX_FlowJobs_MessageId ON bid.FlowJobs (MessageId) WHERE MessageId IS NOT NULL;
GO

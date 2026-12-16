"""Schema for a bid package summary.

Every extracted fact carries a SourceRef (document, page, verbatim quote) so an
estimator can check it against the original document. The verification step in
`verify.py` fills in `verification` after the model responds; the model never
sets it.

The model returns JSON matching this schema (shown to it in the prompt) and we
validate it here. Enum-like fields are lenient: "By Others" becomes
"by_others", and an unknown value falls back to a safe default instead of
failing the whole extraction.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, Field
from pydantic.json_schema import SkipJsonSchema


def _choice(*values: str, default: str):
    allowed = set(values)

    def coerce(v: object) -> str:
        if isinstance(v, str):
            key = v.strip().lower().replace(" ", "_").replace("-", "_")
            if key in allowed:
                return key
        return default

    return Annotated[Literal[values], BeforeValidator(coerce)]  # type: ignore[valid-type]


DateCategory = _choice(
    "bid_due", "site_visit", "questions_deadline", "addenda", "award",
    "construction_start", "steel_delivery", "completion", "contract_start", "demo", "other", default="other",
)
ScopeCategory = _choice(
    "structural_steel", "misc_metals", "joists_deck", "connection_design", "shop_drawings",
    "coatings", "erection", "testing_inspection",
    # IT services RFPs
    "software", "implementation", "integration", "data_migration", "hosting", "support_maintenance",
    "training", "professional_services", "other", default="other",
)
ScopeStatus = _choice("included", "excluded", "by_others", "alternate", "unclear", default="unclear")
RequirementCategory = _choice(
    "certification", "bonding", "insurance", "submission", "codes_standards", "safety",
    "schedule", "commercial", "quality", "security_privacy", "technical", "experience", "other", default="other",
)
Severity = _choice("high", "medium", "low", default="medium")


class SourceRef(BaseModel):
    document: str = Field(description="Exact title of the source document as given in the request.")
    page: int | None = Field(default=None, description="1-based page number for PDFs; null for email/text sources.")
    quote: str = Field(description="Short verbatim quote (max ~25 words) copied exactly from the source.")
    # Filled in by verify.py, not by the model.
    verification: SkipJsonSchema[Literal["verified", "partial", "unverified", "not_checkable", "pending"]] = "pending"
    verified_page: SkipJsonSchema[int | None] = None


class Contact(BaseModel):
    name: str
    role: str | None = None
    organization: str | None = None
    email: str | None = None
    phone: str | None = None


class KeyDate(BaseModel):
    label: str = Field(description="Human-readable name, e.g. 'Tender closing'.")
    category: DateCategory
    date: str | None = Field(default=None, description="ISO date YYYY-MM-DD, or null if not stated.")
    time: str | None = Field(default=None, description="24h time HH:MM, or null if not stated.")
    timezone: str | None = None
    mandatory: bool = False
    notes: str = ""
    source: SourceRef


class ScopeItem(BaseModel):
    item: str
    category: ScopeCategory
    status: ScopeStatus
    spec_section: str | None = Field(default=None, description="e.g. '05 12 00', or null.")
    quantity: str | None = Field(default=None, description="Quantity/tonnage as written, or null.")
    notes: str = ""
    source: SourceRef


class Requirement(BaseModel):
    requirement: str
    category: RequirementCategory
    mandatory: bool = True
    source: SourceRef


class Risk(BaseModel):
    title: str
    description: str
    severity: Severity
    recommendation: str = ""
    source: SourceRef | None = None


class KeyFact(BaseModel):
    key: str = Field(description="One of the key_facts keys listed in the instructions.")
    label: str
    value: str = Field(description="The value as the documents state it, briefly.")
    source: SourceRef


class EvaluationCriterion(BaseModel):
    criterion: str
    weight: str | None = Field(default=None, description="Weight or points as written, e.g. '30%' or '20 points'.")
    source: SourceRef | None = None


class Conflict(BaseModel):
    topic: str = Field(description="What the sources disagree on, e.g. 'Tender closing date'.")
    details: str
    sources: list[SourceRef] = Field(default_factory=list)
    likely_current: str = Field(description="Which value is most likely current and why (e.g. later addendum).")


class ClarificationQuestion(BaseModel):
    question: str = Field(description="An RFI-ready question to send to the issuer.")
    reason: str = ""


class BidFit(BaseModel):
    score: int = Field(description="1 (poor fit) to 5 (strong fit) for the company described in the instructions.")
    rationale: str
    positives: list[str] = Field(default_factory=list)
    concerns: list[str] = Field(default_factory=list)


class BidSummary(BaseModel):
    project_name: str
    project_number: str | None = None
    owner: str | None = None
    issuer: str | None = Field(default=None, description="Who issued the bid request (GC, owner, consultant).")
    location: str | None = None
    project_type: str | None = None
    solicitation_type: str | None = Field(default=None, description="e.g. Invitation to Tender, RFP, RFQ, budget pricing.")
    executive_summary: str = Field(description="3-5 sentence summary an estimating manager can read in 20 seconds.")
    submission_method: str | None = None
    bid_validity: str | None = None
    estimated_steel_tonnage: str | None = None
    key_facts: list[KeyFact] = Field(default_factory=list)
    evaluation_criteria: list[EvaluationCriterion] = Field(default_factory=list)
    contacts: list[Contact] = Field(default_factory=list)
    key_dates: list[KeyDate] = Field(default_factory=list)
    scope_items: list[ScopeItem] = Field(default_factory=list)
    requirements: list[Requirement] = Field(default_factory=list)
    risks: list[Risk] = Field(default_factory=list)
    conflicts: list[Conflict] = Field(default_factory=list)
    clarification_questions: list[ClarificationQuestion] = Field(default_factory=list)
    bid_fit: BidFit
    # Set by the app from the chosen trade profile, not by the model.
    profile: SkipJsonSchema[str] = "steel"

    def all_sources(self) -> list[SourceRef]:
        refs: list[SourceRef] = []
        for group in (self.key_dates, self.scope_items, self.requirements, self.key_facts):
            refs.extend(x.source for x in group)
        refs.extend(r.source for r in self.risks if r.source)
        refs.extend(c.source for c in self.evaluation_criteria if c.source)
        for c in self.conflicts:
            refs.extend(c.sources)
        return refs

"""Trade profiles: what one kind of bidder cares about in a bid package.

The extraction engine (schema, quote verification, addenda, exports, Power Automate) is the
same for every trade. A profile only changes what the model is told to look for:

- who "we" are (the company the summary is written for),
- which scope, risk and requirement topics matter,
- the key facts to pull out, each with a verbatim quote, and
- what makes a good or bad fit.

Adding a trade means adding a module here with a `PROFILE` and listing it in `_MODULES`.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from importlib import import_module


@dataclass(frozen=True)
class Fact:
    key: str
    label: str
    hint: str


@dataclass(frozen=True)
class Profile:
    key: str
    name: str  # shown in the UI picker, e.g. "Structural steel"
    company: str  # "a Canadian structural steel fabricator and erector (...)"
    documents: str  # what packages usually contain
    scope_guidance: str
    risk_guidance: str
    fit_guidance: str
    facts: tuple[Fact, ...]
    headline_label: str  # tile/card label for the headline number, e.g. "Steel tonnage"
    headline_fact: str | None = None  # key fact used for the headline; None = estimated_steel_tonnage
    compliance_sheet: str = "Requirements"  # Excel sheet name for the requirements checklist
    extra_rules: tuple[str, ...] = field(default_factory=tuple)

    def prompt_section(self) -> str:
        facts = "\n".join(f"  - {f.key}: {f.label}. {f.hint}" for f in self.facts)
        rules = "".join(f"\n- {r}" for r in self.extra_rules)
        return (
            f"You work for {self.company}. Bid packages usually contain {self.documents}.\n\n"
            "Trade-specific guidance:\n"
            f"- Scope: {self.scope_guidance}\n"
            f"- Risks: {self.risk_guidance}\n"
            f"- Bid fit: {self.fit_guidance}\n"
            "- key_facts: report each of these that the documents state, using exactly this key, a short "
            "label, the value as written and a verbatim source quote. Skip keys the documents do not "
            f"mention; never guess:\n{facts}"
            f"{rules}"
        )

    def public(self) -> dict:
        return {"key": self.key, "name": self.name, "headline_label": self.headline_label}


_MODULES = ("steel", "it_rfp")
PROFILES: dict[str, Profile] = {}
for _m in _MODULES:
    _p: Profile = import_module(f"{__name__}.{_m}").PROFILE
    PROFILES[_p.key] = _p

DEFAULT = os.environ.get("BID_INTAKE_PROFILE", "steel")


def get(key: str | None) -> Profile:
    """Look up a profile; unknown or empty keys fall back to the default (steel)."""
    return PROFILES.get((key or "").strip().lower()) or PROFILES.get(DEFAULT) or PROFILES["steel"]


def headline(profile: Profile, summary) -> str | None:
    """The one number shown on tiles and Teams cards (steel tonnage, contract value, ...)."""
    if profile.headline_fact:
        return next((f.value for f in summary.key_facts if f.key == profile.headline_fact), None)
    return summary.estimated_steel_tonnage

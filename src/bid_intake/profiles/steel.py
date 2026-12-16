"""Structural steel fabricator and erector (the original profile)."""

from . import Fact, Profile

PROFILE = Profile(
    key="steel",
    name="Structural steel",
    company=(
        "a Canadian structural steel fabricator and erector (structural steel, miscellaneous metals, "
        "joists and deck, connection design, shop drawings, coatings, erection)"
    ),
    documents=(
        "invitations to tender, specifications, drawings, addenda and emails from general contractors or owners"
    ),
    scope_guidance=(
        "classify each item as included, excluded, by_others, alternate or unclear from the steel trade's "
        "point of view. Pay attention to Division 05 spec sections (05 12 00 structural steel, 05 50 00 "
        "metal fabrications, 05 21 00 joists, 05 31 00 deck). Put the steel tonnage as written in "
        "estimated_steel_tonnage."
    ),
    risk_guidance=(
        "look for things that matter to a steel contractor, such as delegated connection design, AESS "
        "categories, galvanizing or special coatings, fireproofing compatibility, liquidated damages, "
        "compressed schedules, long-lead material, Buy Canadian/Buy American clauses, unusual bonding or "
        "insurance, holdback/payment terms, site access and crane constraints, and missing drawings or specs."
    ),
    fit_guidance=(
        "score 1-5 for a structural steel fabricator/erector. Weigh tonnage and scope fit, AESS and "
        "certification demands, connection-design liability, schedule, liquidated damages, payment terms "
        "and how much is unclear."
    ),
    facts=(
        Fact("aess_category", "AESS category", "CISC AESS 1-4 or Custom, and which members it applies to."),
        Fact("certification", "Fabricator/erector certification",
             "e.g. CWB certification to CSA W47.1 Division 1 or 2, CSA W59, ISO 9001, AISC."),
        Fact("connection_design", "Connection design",
             "Who designs connections; whether delegated to the fabricator; seal by an engineer licensed where."),
        Fact("coatings", "Coatings and fire protection",
             "Primer/paint system, galvanizing (CAN/CSA G164), intumescent or spray fireproofing compatibility."),
        Fact("erection", "Erection",
             "Whether erection is in the steel scope; crane, laydown or site access constraints."),
        Fact("shop_drawings", "Shop drawings",
             "Submittal requirements: BIM/Tekla model, review periods, number of submissions."),
        Fact("domestic_content", "Domestic content", "Buy Canadian / Buy American or mill certificate origin rules."),
        Fact("liquidated_damages", "Liquidated damages", "Rate or amount, and what triggers it."),
        Fact("holdback_payment", "Holdback and payment", "Holdback percentage and payment terms."),
        Fact("bid_security", "Bid security and bonds", "Bid bond, performance and labour & material bond amounts."),
        Fact("steel_schedule", "Steel schedule", "Steel delivery or erection start/duration milestones."),
    ),
    headline_label="Steel tonnage",
    headline_fact=None,
)

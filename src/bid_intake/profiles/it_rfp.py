"""IT vendor answering an RFP (software, cloud, managed services, systems integration)."""

from . import Fact, Profile

PROFILE = Profile(
    key="it_rfp",
    name="IT services RFP",
    company=(
        "a Canadian IT solutions vendor (software, cloud hosting, managed services, systems integration and "
        "professional services) that responds to public- and private-sector RFPs"
    ),
    documents=(
        "a request for proposal (RFP/RFQ/RFSQ), statement of work, requirements appendices, security "
        "questionnaires, pricing forms, draft contracts, addenda and emails from the procurement contact"
    ),
    scope_guidance=(
        "list the services and deliverables requested (software licences, implementation, integration, "
        "data migration, hosting, support and maintenance, training, professional services) and classify "
        "each as included, excluded, by_others, alternate (optional/priced separately) or unclear. Put "
        "the system or integration named in spec_section if there is one. Leave estimated_steel_tonnage null."
    ),
    risk_guidance=(
        "look for things that disqualify or hurt an IT vendor: pass/fail mandatory requirements, short "
        "response windows, unlimited liability or uncapped indemnities, IP ownership of deliverables, data "
        "residency and privacy obligations, security certifications the vendor may not hold, aggressive "
        "SLAs and service credits, fixed price on vague scope, heavy reference or experience thresholds, "
        "incumbent advantage, and missing requirements or pricing forms."
    ),
    fit_guidance=(
        "score 1-5 for an IT solutions vendor. Weigh whether every mandatory requirement can be met, "
        "required certifications, contract value against effort to respond, evaluation weighting (price "
        "vs technical), contract risk and how much is unclear."
    ),
    facts=(
        Fact("contract_value", "Budget or contract value", "Budget, estimated value, ceiling price or 'not disclosed'."),
        Fact("contract_term", "Contract term", "Initial term and renewal options."),
        Fact("evaluation_method", "Evaluation method",
             "How proposals are scored, e.g. 70% technical / 30% price, pass/fail mandatories, minimum score, demos."),
        Fact("security_certifications", "Security certifications",
             "e.g. SOC 2 Type II, ISO 27001, PCI DSS, security clearance for staff."),
        Fact("data_residency", "Data residency and privacy",
             "Where data must be stored or processed (e.g. in Canada) and privacy laws named (PIPEDA, FIPPA, PHIPA)."),
        Fact("sla", "Service levels", "Availability, response and resolution times, service credits."),
        Fact("insurance", "Insurance", "Required coverage, e.g. CGL, professional/E&O, cyber, and amounts."),
        Fact("references", "References and experience", "Number and type of references or past projects required."),
        Fact("pricing_format", "Pricing format", "Pricing form, currency, fixed price vs rates, what must be included."),
        Fact("submission_format", "Submission format", "Portal or address, page limits, file format, copies, language."),
        Fact("accessibility", "Accessibility", "WCAG level, AODA or other accessibility standards."),
        Fact("integrations", "Systems and integrations", "Systems to integrate with or replace; incumbent vendor."),
    ),
    headline_label="Contract value",
    headline_fact="contract_value",
    compliance_sheet="Compliance Matrix",
    extra_rules=(
        "Requirements: list every mandatory requirement (shall/must/mandatory/pass-fail) as its own item so "
        "the result can be used as a compliance matrix; mark desirable/rated items mandatory=false.",
        "evaluation_criteria: list each scored criterion with its weight or points as written.",
        "Key dates: the proposal submission deadline is category bid_due; the last day for vendor questions "
        "is questions_deadline; vendor demos or presentations use demo; contract start uses contract_start.",
    ),
)

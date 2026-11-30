"""Generate a FICTIONAL sample bid package for demos and tests.

Creates:
  samples/ITT-Harbourview-Transit-Facility.pdf  (5-page invitation to tender + Div 05 spec excerpt)
  samples/GC-email-addendum-1.eml               (GC email that moves the closing date - a deliberate conflict)

All names, companies, numbers and dates are invented.
Run:  uv run python samples/make_sample.py
"""

from __future__ import annotations

from email.message import EmailMessage
from pathlib import Path

from reportlab.lib.pagesizes import LETTER
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

HERE = Path(__file__).parent
FOOTER = "FICTIONAL SAMPLE DOCUMENT - generated for software testing - not a real tender"

PAGES = [
    (
        "INVITATION TO TENDER - STRUCTURAL STEEL &amp; MISCELLANEOUS METALS",
        [
            "<b>Project:</b> Harbourview Transit Maintenance Facility - Phase 2 Expansion",
            "<b>Project No.:</b> HTMF-2027-014",
            "<b>Owner:</b> Lakeshore Regional Transit Authority",
            "<b>General Contractor:</b> Brightline Constructors Inc.",
            "<b>Location:</b> 1200 Harbour Road, Port Dalhousie, Ontario",
            "Brightline Constructors Inc. invites qualified trade contractors to submit stipulated "
            "price tenders for Section 05 12 00 Structural Steel Framing, Section 05 21 00 Steel Joist "
            "Framing, Section 05 31 00 Steel Decking and Section 05 50 00 Metal Fabrications for the "
            "Phase 2 bus maintenance bay and administration addition.",
            "The work comprises a single-storey pre-engineered-style maintenance bay of approximately "
            "4,800 m2 with 9.1 m clear height, a two-storey administration addition, and a 20-tonne "
            "top-running bridge crane runway. Estimated structural steel quantity is approximately "
            "640 tonnes, provided for information only.",
            "<b>Tender Closing:</b> Tenders must be received no later than 2:00 PM local time on "
            "Thursday, January 21, 2027 through the Bids&amp;Tenders portal. Late tenders will not be accepted.",
            "<b>Mandatory Site Meeting:</b> A mandatory site meeting will be held on Tuesday, "
            "January 5, 2027 at 10:00 AM at the site trailer. Tenders from bidders who did not "
            "attend will be rejected.",
            "<b>Questions:</b> All questions must be submitted in writing to the GC estimator no "
            "later than January 12, 2027 at 4:00 PM. No responses will be issued after that date.",
        ],
    ),
    (
        "INSTRUCTIONS TO BIDDERS",
        [
            "<b>1. Bid Security.</b> Each tender shall be accompanied by a bid bond in the amount of "
            "10% of the tender price, and an agreement to bond for a 50% Performance Bond and a 50% "
            "Labour and Material Payment Bond issued by a surety licensed in Ontario.",
            "<b>2. Tender Validity.</b> Tenders shall remain open for acceptance for a period of 60 "
            "days after tender closing.",
            "<b>3. Insurance.</b> The trade contractor shall carry Commercial General Liability "
            "insurance of not less than $5,000,000 per occurrence, naming the Owner and General "
            "Contractor as additional insureds.",
            "<b>4. Qualifications.</b> The fabricator shall be certified by the Canadian Welding "
            "Bureau to CSA W47.1 Division 1 or Division 2. The erector shall be certified to CSA "
            "W47.1 Division 1, 2 or 3. Bidders shall provide a list of three projects of similar "
            "size completed in the last five years.",
            "<b>5. Health and Safety.</b> Bidders shall hold a valid COR certification and a WSIB "
            "clearance certificate in good standing.",
            "<b>6. Schedule.</b> Steel erection shall commence no later than May 3, 2027. Structural "
            "steel for the maintenance bay shall be erected and plumbed by July 16, 2027. Substantial "
            "Performance of the Work is required by November 30, 2027.",
            "<b>7. Liquidated Damages.</b> Liquidated damages of $3,500 per calendar day will be "
            "assessed for failure to meet the steel erection completion milestone, flowed down from "
            "the Owner contract.",
            "<b>8. Payment.</b> Payment shall be made in accordance with the Construction Act "
            "(Ontario), with a 10% holdback retained.",
            "<b>9. Domestic Content.</b> Structural steel shapes shall be produced in Canada or the "
            "United States. Mill certificates shall be submitted with shop drawings.",
        ],
    ),
    (
        "SECTION 05 12 00 - STRUCTURAL STEEL FRAMING (EXCERPT)",
        [
            "<b>1.3 Design Requirements.</b> Design all connections to CSA S16 for the forces shown "
            "on the drawings. Connection design shall be performed by a Professional Engineer "
            "licensed in the Province of Ontario retained by the steel fabricator. Submit "
            "connection design calculations sealed by the connection design engineer.",
            "<b>1.4 Shop Drawings.</b> Submit erection and shop details for review. Allow 10 working "
            "days for consultant review of each submission.",
            "<b>1.6 Quality Assurance.</b> Fabricator to be a CISC member or equivalent. Independent "
            "inspection and testing will be carried out by an agency appointed and paid by the Owner.",
            "<b>2.1 Materials.</b> W-shapes to CSA G40.21 350W. HSS to CSA G40.21 350W Class C. "
            "Anchor rods to ASTM F1554 Grade 55.",
            "<b>2.4 Architecturally Exposed Structural Steel.</b> Steel at the administration "
            "addition entrance canopy and lobby shall be AESS Category 3 in accordance with the "
            "CISC Code of Standard Practice.",
            "<b>2.5 Coatings.</b> All exterior steel, including the entrance canopy and the wash "
            "bay framing, shall be hot-dip galvanized to ASTM A123. Interior steel shall receive one "
            "coat of shop primer compatible with the specified spray-applied fireproofing.",
            "<b>3.2 Crane Runway.</b> Supply and install crane runway beams, rails, rail clips and "
            "end stops for the 20-tonne bridge crane. The bridge crane itself is supplied and "
            "installed by others under Section 41 22 13.",
        ],
    ),
    (
        "SCOPE OF WORK - INCLUSIONS AND EXCLUSIONS",
        [
            "<b>Included in this trade package:</b>",
            "• Structural steel framing, bracing, and crane runway steel as described in Section 05 12 00.",
            "• Open web steel joists and joist girders (Section 05 21 00), including delegated joist design.",
            "• 38 mm roof deck and 76 mm composite floor deck (Section 05 31 00), with shear studs.",
            "• Metal fabrications (Section 05 50 00): stairs, guardrails, ladders, bollards and lintels.",
            "• Supply of anchor rods and embedded plates to the concrete trade for installation.",
            "<b>Excluded from this trade package:</b>",
            "• Installation of anchor rods and embedded plates (by concrete trade).",
            "• Spray-applied fireproofing (Section 07 81 00).",
            "• Field painting and finish coatings (Section 09 91 00).",
            "• Grouting of base plates (by concrete trade).",
            "<b>Site conditions.</b> The existing maintenance facility remains in operation throughout "
            "construction. Crane laydown is limited to the north yard and deliveries are restricted "
            "to 7:00 AM to 3:00 PM on weekdays.",
        ],
    ),
    (
        "TENDER FORM AND LIST OF DOCUMENTS",
        [
            "Bidders shall submit the Tender Form, a breakdown of separate prices for (a) structural "
            "steel, (b) joists and deck and (c) miscellaneous metals, unit prices for additional "
            "structural steel per tonne, and the bid bond.",
            "<b>Alternate Price No. 1:</b> Provide a deduct price to substitute shop-primed steel in "
            "lieu of hot-dip galvanizing at the wash bay framing.",
            "<b>Tender documents:</b> Architectural drawings A-001 to A-420; Structural drawings S-001 "
            "to S-310; Specifications Divisions 01 to 14. Structural drawings S-301 to S-310 (crane "
            "runway details) will be issued by addendum.",
            "<b>GC Estimator:</b> Dana Whitfield, Senior Estimator, Brightline Constructors Inc., "
            "dana.whitfield@example.com, 905-555-0142.",
        ],
    ),
]


def make_pdf(path: Path) -> None:
    styles = getSampleStyleSheet()
    body = styles["BodyText"]
    body.spaceAfter = 8

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 7)
        canvas.drawString(inch, 0.5 * inch, FOOTER)
        canvas.drawRightString(LETTER[0] - inch, 0.5 * inch, f"Page {doc.page}")
        canvas.restoreState()

    story = []
    for i, (heading, paras) in enumerate(PAGES):
        if i == 0:
            t = Table([["BRIGHTLINE CONSTRUCTORS INC.", "HTMF-2027-014"]], colWidths=[4.5 * inch, 2 * inch])
            t.setStyle(TableStyle([("FONT", (0, 0), (-1, -1), "Helvetica-Bold", 9), ("ALIGN", (1, 0), (1, 0), "RIGHT")]))
            story += [t, Spacer(1, 12)]
        story.append(Paragraph(heading, styles["Heading2"]))
        story += [Paragraph(p, body) for p in paras]
        if i < len(PAGES) - 1:
            story.append(PageBreak())
    SimpleDocTemplate(str(path), pagesize=LETTER, title="ITT Harbourview Transit Facility (fictional)").build(
        story, onFirstPage=footer, onLaterPages=footer
    )


def make_eml(path: Path) -> None:
    msg = EmailMessage()
    msg["From"] = "Dana Whitfield <dana.whitfield@example.com>"
    msg["To"] = "estimating@steel-fabricator.example.com"
    msg["Date"] = "Mon, 28 Dec 2026 09:42:00 -0500"
    msg["Subject"] = "HTMF-2027-014 Harbourview Transit - Steel tender, Addendum 1"
    msg.set_content(
        """Hi team,

Thanks for confirming you'll be bidding the steel package on Harbourview Transit Phase 2.

Addendum 1 is now posted on Bids&Tenders. Key changes:

1. Tender closing is extended to Thursday, January 28, 2027 at 2:00 PM. All other dates stay as per the ITT.
2. Crane runway drawings S-301 to S-310 are included in Addendum 1.
3. The Owner has asked for a separate price to add a 6 m x 18 m steel-framed bus wash canopy at the east side. Please carry it as Separate Price No. 2.

Also a heads-up: the Owner's schedule is tight and they will not move the July 16 steel milestone, so please confirm your shop capacity and mill lead times for the W-shapes in your submission.

Reminder that the site meeting on January 5 is mandatory.

Thanks,
Dana Whitfield
Senior Estimator, Brightline Constructors Inc.
905-555-0142

[FICTIONAL SAMPLE EMAIL - generated for software testing]
"""
    )
    path.write_bytes(bytes(msg))


if __name__ == "__main__":
    pdf = HERE / "ITT-Harbourview-Transit-Facility.pdf"
    eml = HERE / "GC-email-addendum-1.eml"
    make_pdf(pdf)
    make_eml(eml)
    print(f"Wrote {pdf}\nWrote {eml}")

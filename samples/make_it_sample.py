"""Generate a FICTIONAL sample IT RFP package for demos and tests of the `it_rfp` profile.

Creates:
  samples/it_rfp/RFP-LRTA-Fleet-Maintenance-System.pdf  (5-page RFP for a fleet work-order system)
  samples/it_rfp/Procurement-email-addendum-1.eml       (moves the closing date, answers a question)

The RFP contradicts itself on purpose: the SLA section asks for 99.9% availability but the
pricing schedule prices 99.5%. All names, organizations, numbers and dates are invented.
Run:  uv run python samples/make_it_sample.py
"""

from __future__ import annotations

from email.message import EmailMessage
from pathlib import Path

from reportlab.lib.pagesizes import LETTER
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

OUT = Path(__file__).parent / "it_rfp"
FOOTER = "FICTIONAL SAMPLE DOCUMENT - generated for software testing - not a real RFP"

PAGES = [
    (
        "REQUEST FOR PROPOSAL - FLEET MAINTENANCE WORK ORDER SYSTEM",
        [
            "<b>RFP No.:</b> LRTA-IT-2027-003",
            "<b>Issued by:</b> Lakeshore Regional Transit Authority, Procurement Services",
            "<b>Location:</b> 1200 Harbour Road, Port Dalhousie, Ontario",
            "The Lakeshore Regional Transit Authority (the Authority) invites proposals from qualified "
            "vendors to supply, implement and support a cloud-hosted fleet maintenance work order system "
            "for 180 buses and 40 non-revenue vehicles across two garages.",
            "The solution shall replace the Authority's in-house Access database and integrate with the "
            "existing Microsoft Dynamics GP finance system for parts purchasing and invoice matching.",
            "<b>Budget:</b> The Authority has an approved budget of $450,000 (excluding HST) for "
            "implementation and the first three years of subscription and support.",
            "<b>Contract Term:</b> The initial term is three (3) years with two optional one-year renewals "
            "at the Authority's sole discretion.",
            "<b>Proposal Deadline:</b> Proposals must be submitted through the Bids&amp;Tenders portal no "
            "later than 2:00 PM local time on Thursday, February 11, 2027.",
            "<b>Questions:</b> Vendors shall submit questions through the portal no later than "
            "January 28, 2027. Answers will be issued by addendum.",
            "<b>Vendor Demonstrations:</b> Up to three shortlisted vendors will be invited to a scripted "
            "demonstration during the week of March 1, 2027.",
        ],
    ),
    (
        "PART A - MANDATORY REQUIREMENTS (PASS/FAIL)",
        [
            "Proposals that do not meet every mandatory requirement will be rejected without further evaluation.",
            "<b>M1. Data Residency.</b> All Authority data, including backups, shall be stored and processed "
            "in data centres located in Canada.",
            "<b>M2. Security Attestation.</b> The vendor shall hold a current SOC 2 Type II report covering the "
            "proposed hosting environment, and shall provide it under NDA on request.",
            "<b>M3. References.</b> The vendor shall provide three references from public transit or municipal "
            "fleet clients with at least 100 vehicles, implemented within the last five years.",
            "<b>M4. Single Sign-On.</b> The solution shall support single sign-on with Microsoft Entra ID "
            "using SAML 2.0 or OpenID Connect.",
            "<b>M5. Insurance.</b> The vendor shall carry Commercial General Liability of $5,000,000 per "
            "occurrence and Cyber Liability insurance of not less than $2,000,000.",
            "<b>M6. Privacy.</b> The vendor shall comply with the Municipal Freedom of Information and "
            "Protection of Privacy Act (MFIPPA) for all personal information handled under the contract.",
        ],
    ),
    (
        "PART B - DESIRABLE REQUIREMENTS AND SERVICE LEVELS",
        [
            "<b>D1. Mobile Work Orders.</b> Technicians should be able to open, update and close work orders on "
            "tablets in the garage, including when offline.",
            "<b>D2. Dynamics GP Integration.</b> The solution should exchange parts purchase orders and vendor "
            "invoices with Microsoft Dynamics GP without manual re-entry.",
            "<b>D3. Telematics.</b> The solution should import odometer and fault codes from the Authority's "
            "existing telematics provider to trigger preventive maintenance.",
            "<b>D4. Reporting.</b> The solution should provide fleet availability and cost-per-kilometre reports, "
            "and allow export to Power BI.",
            "<b>D5. Accessibility.</b> All user interfaces should conform to WCAG 2.1 Level AA as required by "
            "the Accessibility for Ontarians with Disabilities Act.",
            "<b>Service Levels.</b> The hosted service shall be available 99.9% of the time each month, "
            "excluding scheduled maintenance. Priority 1 incidents shall receive a response within one hour, "
            "24 hours a day. Service credits of 5% of the monthly fee apply for each 0.1% below target.",
            "<b>Data Migration.</b> The vendor shall migrate eight years of work order history from the "
            "existing Access database.",
        ],
    ),
    (
        "PART C - EVALUATION AND PRICING",
        [
            "Proposals meeting all mandatory requirements will be scored as follows:",
            "<b>Functional fit to desirable requirements:</b> 35 points",
            "<b>Implementation approach, schedule and team:</b> 20 points",
            "<b>Vendor experience and references:</b> 10 points",
            "<b>Scripted demonstration (shortlisted vendors only):</b> 10 points",
            "<b>Price (five-year total cost of ownership):</b> 25 points",
            "Vendors must achieve at least 45 of the 65 points for the written technical evaluation to "
            "proceed to price evaluation.",
            "<b>Pricing Schedule.</b> Vendors shall complete Form P-1, quoting fixed prices in Canadian dollars "
            "for implementation, data migration and training, and annual subscription and support fees for "
            "years one to five, based on a 99.5% monthly availability commitment.",
            "<b>Submission Format.</b> Technical proposals shall not exceed 40 pages, excluding appendices, and "
            "shall be submitted as a single searchable PDF. Pricing shall be submitted as a separate file.",
        ],
    ),
    (
        "PART D - CONTRACT TERMS AND CONTACT",
        [
            "<b>Limitation of Liability.</b> The vendor's liability for breaches of privacy or data security "
            "shall be unlimited. All other liability is capped at two times the total contract value.",
            "<b>Ownership.</b> All configurations, reports and integration code developed specifically for the "
            "Authority shall become the property of the Authority.",
            "<b>Exit.</b> On termination, the vendor shall return all Authority data in CSV format within 30 "
            "days and then certify its destruction.",
            "<b>Contract Start.</b> The Authority expects to award the contract by April 15, 2027 with "
            "implementation starting May 3, 2027 and go-live no later than November 1, 2027.",
            "<b>Procurement Contact:</b> Priya Raman, Senior Buyer, Procurement Services, "
            "priya.raman@example.com, 905-555-0188.",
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
            t = Table([["LAKESHORE REGIONAL TRANSIT AUTHORITY", "LRTA-IT-2027-003"]], colWidths=[4.5 * inch, 2 * inch])
            t.setStyle(TableStyle([("FONT", (0, 0), (-1, -1), "Helvetica-Bold", 9), ("ALIGN", (1, 0), (1, 0), "RIGHT")]))
            story += [t, Spacer(1, 12)]
        story.append(Paragraph(heading, styles["Heading2"]))
        story += [Paragraph(p, body) for p in paras]
        if i < len(PAGES) - 1:
            story.append(PageBreak())
    SimpleDocTemplate(str(path), pagesize=LETTER, title="RFP LRTA Fleet Maintenance System (fictional)").build(
        story, onFirstPage=footer, onLaterPages=footer
    )


def make_eml(path: Path) -> None:
    msg = EmailMessage()
    msg["From"] = "Priya Raman <priya.raman@example.com>"
    msg["To"] = "bids@it-vendor.example.com"
    msg["Date"] = "Fri, 29 Jan 2027 15:10:00 -0500"
    msg["Subject"] = "LRTA-IT-2027-003 Fleet Maintenance Work Order System - Addendum 1"
    msg.set_content(
        """Hello,

Addendum 1 for RFP LRTA-IT-2027-003 has been posted to Bids&Tenders. Summary:

1. The proposal deadline is extended to Thursday, February 18, 2027 at 2:00 PM. All other dates are unchanged.
2. Q: Is on-premises hosting acceptable? A: No. The solution must be vendor-hosted in Canada (see M1).
3. Q: Can references come from non-transit fleets? A: Yes, municipal fleets of 100+ vehicles qualify for M3.

Regards,
Priya Raman
Senior Buyer, Procurement Services
Lakeshore Regional Transit Authority

[FICTIONAL SAMPLE EMAIL - generated for software testing]
"""
    )
    path.write_bytes(bytes(msg))


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    pdf = OUT / "RFP-LRTA-Fleet-Maintenance-System.pdf"
    eml = OUT / "Procurement-email-addendum-1.eml"
    make_pdf(pdf)
    make_eml(eml)
    print(f"Wrote {pdf}\nWrote {eml}")

"""iCalendar (.ics) export of bid deadlines so they land in Outlook."""

from __future__ import annotations

import datetime as dt
import hashlib

from .schema import BidSummary


def _esc(text: str) -> str:
    return text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def build_ics(s: BidSummary) -> str:
    stamp = dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//bid-intake//EN", "CALSCALE:GREGORIAN"]
    for d in s.key_dates:
        if not d.date:
            continue
        try:
            day = dt.date.fromisoformat(d.date)
        except ValueError:
            continue
        uid = hashlib.sha1(f"{s.project_name}|{d.label}|{d.date}".encode()).hexdigest()
        lines += ["BEGIN:VEVENT", f"UID:{uid}@bid-intake", f"DTSTAMP:{stamp}"]
        if d.time:
            try:
                t = dt.time.fromisoformat(d.time)
                start = dt.datetime.combine(day, t)
                lines.append(f"DTSTART:{start:%Y%m%dT%H%M%S}")  # floating local time
                lines.append(f"DTEND:{start + dt.timedelta(minutes=30):%Y%m%dT%H%M%S}")
            except ValueError:
                lines.append(f"DTSTART;VALUE=DATE:{day:%Y%m%d}")
        else:
            lines.append(f"DTSTART;VALUE=DATE:{day:%Y%m%d}")
        prefix = "[MANDATORY] " if d.mandatory else ""
        lines.append(f"SUMMARY:{_esc(prefix + d.label + ' - ' + s.project_name)}")
        lines.append(f"DESCRIPTION:{_esc(d.notes + chr(10) + 'Source: ' + d.source.document)}")
        if d.category == "bid_due":
            lines += ["BEGIN:VALARM", "TRIGGER:-P2D", "ACTION:DISPLAY", "DESCRIPTION:Bid due in 2 days", "END:VALARM"]
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"

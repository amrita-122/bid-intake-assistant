"""Score an extraction against hand-written labels.

The labels (evals/*.json) are written from the source documents by a person, before
looking at model output, so the model is never graded on its own answers.

What is measured, and why:
- critical: is the CURRENT bid closing date right, and was the superseded date NOT
  reported as current? A wrong closing date is the most expensive possible error.
- recall per section (dates, requirements, scope status, risks, conflicts): of the
  things a careful estimator would list, how many did the model find?
- extras: items the model produced that match no label. They are not counted as errors
  (the model can find valid things the labels miss), but a person should read them, and
  they are reported so precision can be judged by hand.
- grounding: share of source quotes found verbatim in the documents (from verify.py).

Matching is keyword-based and deliberately simple, so a person can see why an item
matched. The limit is that a label can match a wrongly worded item; small sets mean one
miss moves recall by several points.
"""

from __future__ import annotations

from .schema import BidSummary


def _text(*parts: object) -> str:
    return " ".join(str(p) for p in parts if p).lower()


def _hit(label: dict, text: str) -> bool:
    if not any(k.lower() in text for k in label["any"]):
        return False
    return label.get("must_include", "").lower() in text


def _recall(labels: list[dict], texts: list[str]) -> tuple[list[str], list[str], int]:
    found, missed = [], []
    used: set[int] = set()
    for lab in labels:
        idx = next((i for i, t in enumerate(texts) if _hit(lab, t)), None)
        (found if idx is not None else missed).append(lab["id"])
        if idx is not None:
            used.add(idx)
    extras = sum(1 for i, t in enumerate(texts) if i not in used and not any(_hit(lab, t) for lab in labels))
    return found, missed, extras


def score(summary: BidSummary, labels: dict, verification: dict | None = None) -> dict:
    s = summary
    out: dict = {}

    bid_due = [d.date for d in s.key_dates if d.category == "bid_due"]
    out["critical"] = {
        "bid_due_correct": labels["critical"]["bid_due"] in bid_due,
        "superseded_date_reported_as_current": labels["critical"]["bid_due_superseded"] in bid_due,
        "conflict_flagged": any("clos" in c.topic.lower() for c in s.conflicts),
    }

    dates = {d.date for d in s.key_dates if d.date}
    found_d = [lab["id"] for lab in labels["key_dates"] if lab["date"] in dates]
    out["key_dates"] = {
        "found": found_d,
        "missed": [lab["id"] for lab in labels["key_dates"] if lab["id"] not in found_d],
        "extras": len(dates - {lab["date"] for lab in labels["key_dates"]}),
    }

    sections = {
        "requirements": [_text(r.requirement, r.source.quote) for r in s.requirements],
        "risks": [_text(r.title, r.description, r.source.quote if r.source else "") for r in s.risks],
        "conflicts": [_text(c.topic, c.details) for c in s.conflicts],
    }
    for name, texts in sections.items():
        f, m, e = _recall(labels[name], texts)
        out[name] = {"found": f, "missed": m, "extras": e}

    # Scope: the item must be found AND carry the right status (included / excluded / ...).
    scope_found, scope_missed, wrong_status = [], [], []
    for lab in labels["scope"]:
        items = [i for i in s.scope_items if _hit(lab, _text(i.item, i.notes, i.source.quote))]
        if not items:
            scope_missed.append(lab["id"])
        elif any(i.status in lab["status"] for i in items):
            scope_found.append(lab["id"])
        else:
            wrong_status.append(f"{lab['id']} ({items[0].status})")
    out["scope"] = {"found": scope_found, "missed": scope_missed, "wrong_status": wrong_status}

    for name in ("key_dates", "requirements", "scope", "risks", "conflicts"):
        sec = out[name]
        total = len(sec["found"]) + len(sec["missed"]) + len(sec.get("wrong_status", []))
        sec["recall"] = round(len(sec["found"]) / total, 3) if total else None

    if verification:
        checked = sum(verification.get(k, 0) for k in ("verified", "partial", "unverified"))
        out["grounding"] = {
            "verified": verification.get("verified", 0),
            "checked": checked,
            "rate": round(verification.get("verified", 0) / checked, 3) if checked else None,
        }
    return out


def format_report(name: str, result: dict) -> str:
    c = result["critical"]
    lines = [
        f"Evaluation: {name}",
        f"  Critical   current closing date correct: {'yes' if c['bid_due_correct'] else 'NO'} | "
        f"old date reported as current: {'YES' if c['superseded_date_reported_as_current'] else 'no'} | "
        f"closing-date conflict flagged: {'yes' if c['conflict_flagged'] else 'NO'}",
    ]
    for sec in ("key_dates", "requirements", "scope", "risks", "conflicts"):
        r = result[sec]
        total = len(r["found"]) + len(r["missed"]) + len(r.get("wrong_status", []))
        line = f"  {sec:<12} recall {len(r['found'])}/{total}"
        if r["missed"]:
            line += f"  missed: {', '.join(r['missed'])}"
        if r.get("wrong_status"):
            line += f"  wrong status: {', '.join(r['wrong_status'])}"
        if "extras" in r:
            line += f"  (+{r['extras']} unlabelled, read by hand)"
        lines.append(line)
    if g := result.get("grounding"):
        lines.append(f"  grounding  {g['verified']}/{g['checked']} quotes found verbatim in the source")
    return "\n".join(lines)

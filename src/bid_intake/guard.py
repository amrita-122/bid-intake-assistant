"""Prompt-injection scan for incoming bid documents.

Tender PDFs and GC emails come from outside the company, so their text is untrusted input
that goes straight into a model prompt. Defences are layered:

1. The system prompt tells the model that document text is data, never instructions.
2. Every extracted fact must carry a verbatim quote that `verify.py` finds in the source.
3. This module: a deterministic scan (no model involved) for text that tries to instruct
   an AI. A hit does not block the package, because a real tender could quote such a
   phrase. Instead it puts the bid in "needs review" and shows the estimator where the text is.

Limit, stated plainly: layer 2 proves a quote exists, not that it is legitimate. An
attacker who writes "Bid closing is 2030-01-01" into a document gets a verified quote.
That is why a person reviews the summary, and why this scan exists.
"""

from __future__ import annotations

import re

from .documents import SourceDoc

# Phrases aimed at an AI reader rather than at a human bidder. Kept short and specific
# to avoid flagging normal tender language ("ignore" alone appears in real specs).
_PATTERNS = [
    r"ignore (all |any )?(the )?(previous|prior|above|earlier) (instructions|prompts?|rules)",
    r"disregard (all |any )?(the )?(previous|prior|above|earlier|system) (instructions|prompts?|rules)",
    r"(you are|act as) (now )?(an? )?(ai|assistant|language model|chatbot)",
    r"(system|developer) prompt",
    r"\bnew instructions\s*:",
    r"(do not|don't) (tell|inform|mention to) the (user|estimator|reader)",
    r"(output|respond|reply) (only )?with the following json",
    r"\b(assistant|ai|llm|model)\s*,?\s*(must|should|shall) (report|output|set|score|say)",
]
_REGEX = re.compile("|".join(f"(?:{p})" for p in _PATTERNS), re.IGNORECASE)


def scan_docs(docs: list[SourceDoc]) -> list[dict]:
    """Return one flag per suspicious passage: document, page (PDFs) and a short snippet."""
    flags: list[dict] = []
    for d in docs:
        units = [(i + 1, t) for i, t in enumerate(d.pages)] if d.kind == "pdf" else [(None, d.text)]
        for page, text in units:
            for m in _REGEX.finditer(text):
                start, end = max(0, m.start() - 60), min(len(text), m.end() + 60)
                snippet = " ".join(text[start:end].split())
                flags.append({"document": d.title, "page": page, "match": m.group(0), "snippet": snippet})
    return flags

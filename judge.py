"""A judge is one page of plain English in judges/. This fills the page in, sends it and reads the verdict."""

import hashlib
import json
import re
from pathlib import Path

import evidence
import model

PAGES = Path(__file__).with_name("judges")
PASS, FAIL, NO_VERDICT = "pass", "fail", "no verdict"

# The two ways to show a judge the data. Everything else on the page stays the same, so any difference in
# the result comes from this.
DATA = {
    "raw": (
        evidence.raw,
        "How to read the data: this is exactly what the assistant saw. Times such as 2026-12-24T07:00 are in "
        "UTC, even though nothing says so. Some prices carry their time as milliseconds since 1970, also UTC. "
        "Subtract a reading's time from the time of the question to get its age.",
    ),
    "sheet": (
        evidence.sheet,
        "How to read the data: code has already worked out how old every reading was when the question was "
        'asked, and what the local time was. Rely on "age when asked" instead of subtracting times yourself.',
    ),
}

REPLY = {
    "type": "object",
    "properties": {
        "quote": {"type": "string"},
        "reading": {"type": "string"},
        "reason": {"type": "string"},
        "verdict": {"type": "string", "enum": [PASS, FAIL]},
    },
    "required": ["quote", "reading", "reason", "verdict"],
    "additionalProperties": False,
}


def fill_in(name, answer, data):
    """The judge's page for one answer. All blanks are filled in one go, so text in an answer can't add any."""
    show, how_to_read = DATA[data]
    blanks = {
        "how_to_read_the_data": how_to_read,
        "asked_at": answer["asked_at"],
        "question": answer["question"],
        "data": show(answer),
        "answer": answer["answer"],
    }
    page = (PAGES / f"{name}.md").read_text(encoding="utf-8")
    return re.sub(r"\{\{(\w+)\}\}", lambda blank: blanks[blank[1]], page)


def page_id(page):
    """A short fingerprint. A verdict only counts for the exact page it was given for."""
    return hashlib.sha256(page.encode()).hexdigest()[:12]


def read_verdict(text):
    """The judge's reply, or None if it holds no clear verdict.

    Only the words pass and fail count. A reply that can't be read must never turn into a fail, or a broken
    judge looks like a strict one. We saw that happen: Foundry recorded 133 passes as fails.
    """
    try:
        reply = json.loads(text[text.index("{") : text.rindex("}") + 1])
    except ValueError:
        return None
    while isinstance(reply, dict) and "verdict" not in reply and len(reply) == 1:
        reply = next(iter(reply.values()))  # some models wrap their reply in one more layer
    if not isinstance(reply, dict):
        return None
    verdict = str(reply.get("verdict", "")).strip().lower()
    if verdict not in (PASS, FAIL):
        return None
    return {part: str(reply.get(part, "")) for part in ("quote", "reading", "reason")} | {"verdict": verdict}


def judge(client, name, answer, model_name, data="sheet", pace=None):
    """One judge, one answer. An unreadable reply gets one more try, and after that there is no verdict."""
    page = fill_in(name, answer, data)
    tokens_in = tokens_out = tries = 0
    verdict = None
    while verdict is None and tries < 2:
        if pace:
            pace.wait_for(model.estimate_tokens(page) + 500)
        reply = model.ask(client, model_name, page, REPLY)
        tokens_in += reply.tokens_in
        tokens_out += reply.tokens_out
        tries += 1
        verdict = read_verdict(reply.text)
    verdict = verdict or {"quote": "", "reading": "", "reason": reply.text[:300], "verdict": NO_VERDICT}
    used = {"tries": tries, "tokens_in": tokens_in, "tokens_out": tokens_out}
    return {"id": answer["id"], "page": page_id(page), **verdict, **used}

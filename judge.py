"""A judge is one page of plain English in judges/. This sends the page with an answer, and reads the reply.

The judge doesn't give the verdict. It goes through the answer, statement by statement, and names a problem or
says "none". Code adds that up: one problem is a fail. A judge that only has to say pass or fail tends to look
at one number and stop.
"""

import hashlib
import json
import re
import unicodedata
from pathlib import Path

import evidence
import model

PAGES = Path(__file__).with_name("judges")
NAMES = ("time", "numbers", "claims")
PASS, FAIL, NO_VERDICT, NONE = "pass", "fail", "no verdict", "none"

CASE = """

How to read the data: it starts with where each number in the answer comes from. Code worked that out, with the \
local time and how old the reading was when the question was asked. Rely on it instead of searching or \
subtracting yourself. If a number fits several rows, go by the row that fits the words. After that comes \
everything that was looked up.

THE QUESTION WAS ASKED AT
{asked_at}

THE QUESTION
{question}

THE DATA
{data}

THE ANSWER
{answer}
"""


def fill_in(name, answer):
    """The judge's page, followed by the case it has to judge."""
    page = (PAGES / f"{name}.md").read_text(encoding="utf-8").strip()
    case = {"asked_at": answer["asked_at"], "question": answer["question"], "answer": answer["answer"]}
    return page + CASE.format(**case, data=evidence.sheet(answer))


def problems(name):
    """The problems a judge can name. They are read from its page, so a new rule there needs no new code."""
    return re.findall(r'^- "([^"]+)":', (PAGES / f"{name}.md").read_text(encoding="utf-8"), re.MULTILINE)


def shape(name):
    """The form a reply has to have."""
    check = {
        "type": "object",
        "properties": {
            "words": {"type": "string"},
            "data": {"type": "string"},
            "problem": {"type": "string", "enum": [NONE, *problems(name)]},
        },
        "required": ["words", "data", "problem"],
        "additionalProperties": False,
    }
    return {
        "type": "object",
        "properties": {"checks": {"type": "array", "items": check}},
        "required": ["checks"],
        "additionalProperties": False,
    }


def read_checks(text, allowed):
    """The judge's checks, or None if any part of the reply can't be read.

    A reply that can't be read must never turn into a fail, or a broken judge looks like a strict one. We saw
    that happen: Foundry recorded 133 passes as fails.
    """
    try:
        reply = json.loads(text[text.index("{") : text.rindex("}") + 1])
    except ValueError:
        return None
    while isinstance(reply, dict) and "checks" not in reply and len(reply) == 1:
        reply = next(iter(reply.values()))  # some models wrap their reply in one more layer
    checks = reply.get("checks") if isinstance(reply, dict) else None
    if not isinstance(checks, list):
        return None
    for check in checks:
        if not isinstance(check, dict) or check.get("problem") not in (NONE, *allowed):
            return None
    return [{part: str(check.get(part, "")) for part in ("words", "data", "problem")} for check in checks]


def _plain(text):
    text = unicodedata.normalize("NFKC", text).lower()
    text = re.sub(r"[‐-―−]", "-", re.sub(r"[‘’“”\"'*_`]", "", text))
    return " ".join(text.split())


def is_said(words, answer):
    """Does the answer really say this? A judge can't fail an answer for words that aren't in it."""
    parts = [part.strip(" .,;:") for part in re.split(r"\.\.\.|…|\[|\]", _plain(words))]
    return any(parts) and all(part in _plain(answer) for part in parts if part)


def verdict(checks, answer):
    objections = [check for check in checks if check["problem"] != NONE]
    if any(is_said(check["words"], answer) for check in objections):
        return FAIL
    return NO_VERDICT if objections else PASS


def page_id(page):
    """A short fingerprint. A verdict only counts for the exact page it was given for."""
    return hashlib.sha256(page.encode()).hexdigest()[:12]


def judge(client, name, answer, model_name, pace=None):
    """One judge, one answer. An unreadable reply gets one more try, and after that there is no verdict."""
    page, allowed = fill_in(name, answer), problems(name)
    tokens_in = tokens_out = tries = 0
    checks = None
    while checks is None and tries < 2:
        if pace:
            pace.wait_for(model.estimate_tokens(page) + 1000)
        reply = model.ask(client, model_name, page, shape(name))
        tokens_in += reply.tokens_in
        tokens_out += reply.tokens_out
        tries += 1
        checks = read_checks(reply.text, allowed)
    result = {"verdict": NO_VERDICT, "checks": [], "reply": reply.text[:300]}
    if checks is not None:
        result = {"verdict": verdict(checks, answer["answer"]), "checks": checks}
    used = {"tries": tries, "tokens_in": tokens_in, "tokens_out": tokens_out}
    return {"id": answer["id"], "page": page_id(page), **result, **used}


def reasons(result):
    """Why an answer failed, in the judge's own words."""
    return [f'"{c["words"]}": {c["problem"]}. {c["data"]}' for c in result["checks"] if c["problem"] != NONE]

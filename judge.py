"""A judge is one page of plain English in judges/. This sends the page with an answer, and reads the reply.

The judge doesn't give the verdict. Code cuts the answer into sentences, and the judge has to sign off on every
one of them: it names a problem or says "none". Then code adds that up, and one problem is a fail. When a judge
could just say pass or fail, it looked at one number and stopped. Being told to check everything didn't help.
"""

import difflib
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

THE ANSWER, SENTENCE BY SENTENCE
{answer}
"""

# A full stop ends a sentence, but not in "U.S. grid", "N.Y.C." or "vs. 5".
SENTENCE_END = re.compile(
    r"(?<![A-Z]\.[A-Z]\.)(?<!\b[A-Z]\.)(?<!\bvs\.)(?<!\bapprox\.)(?<![ie]\.[eg]\.)(?<=[.!?])\s+(?=\S)"
)


def sentences(text):
    """The answer in pieces. A line of a list is a piece of its own."""
    pieces = [piece for line in text.splitlines() for piece in SENTENCE_END.split(line.strip())]
    joined = []
    for piece in filter(None, pieces):
        if joined and re.fullmatch(r"\W*\d{1,2}[.)]\W*", joined[-1]):  # "1." belongs to what comes after it
            joined[-1] += f" {piece}"
        else:
            joined.append(piece)
    return joined


def fill_in(name, answer):
    """The judge's page, followed by the case it has to judge."""
    page = (PAGES / f"{name}.md").read_text(encoding="utf-8").strip()
    numbered = "\n".join(f"[{n}] {one}" for n, one in enumerate(sentences(answer["answer"]), start=1))
    case = {"asked_at": answer["asked_at"], "question": answer["question"], "answer": numbered}
    return page + CASE.format(**case, data=evidence.sheet(answer))


def problems(name):
    """The problems a judge can name. They are read from its page, so a new rule there needs no new code."""
    return re.findall(r'^- "([^"]+)":', (PAGES / f"{name}.md").read_text(encoding="utf-8"), re.MULTILINE)


def shape(name, how_many):
    """The form a reply has to have: one box for every sentence, and none may stay empty."""
    check = {
        "type": "object",
        "properties": {
            "data": {"type": "string", "description": "what the data says about this sentence, in a few words"},
            "problem": {"type": "string", "enum": [NONE, *problems(name)]},
            "words": {"type": "string", "description": "the exact words with the problem, or nothing"},
        },
        "required": ["data", "problem", "words"],
        "additionalProperties": False,
    }
    numbers = [str(n) for n in range(1, how_many + 1)]
    return {
        "type": "object",
        "properties": dict.fromkeys(numbers, check),
        "required": numbers,
        "additionalProperties": False,
    }


def read_checks(text, allowed, how_many):
    """The judge's checks, one for each sentence, or None if any of them is missing or can't be read.

    A reply that can't be read must never turn into a fail, or a broken judge looks like a strict one. We saw
    that happen: Foundry recorded 133 passes as fails.
    """
    try:
        reply = json.loads(text[text.index("{") : text.rindex("}") + 1])
    except ValueError:
        return None
    numbers = [str(n) for n in range(1, how_many + 1)]
    while isinstance(reply, dict) and set(reply) != set(numbers) and len(reply) == 1:
        reply = next(iter(reply.values()))  # some models wrap their reply in one more layer
    if not isinstance(reply, dict) or set(reply) != set(numbers):
        return None
    checks = [reply[number] for number in numbers]
    if any(not isinstance(check, dict) or check.get("problem") not in (NONE, *allowed) for check in checks):
        return None
    return [{part: str(check.get(part, "")) for part in ("words", "data", "problem")} for check in checks]


def _plain(text):
    text = unicodedata.normalize("NFKC", text).lower()
    text = re.sub(r"[‐-―−]", "-", re.sub(r"[‘’“”\"'*_`]", "", text))
    return " ".join(text.split())


def is_said(words, answer):
    """Does the answer really say this? A judge can't fail an answer for words that aren't in it.

    Judges sometimes join two quotes, or write "and" for "while". That's fine as long as every number is there
    and nearly all of the words are, in the same order.
    """
    text = _plain(answer)
    parts = [part.strip(" .,:") for part in re.split(r"\.\.\.|…|[;\[\]]", _plain(words))]
    parts = [part for part in parts if part]
    return bool(parts) and all(part in text or _nearly_in(part, text) for part in parts)


def _nearly_in(part, text):
    ours, theirs = re.findall(r"[\w.,:%$°/-]*\w%?", part), re.findall(r"[\w.,:%$°/-]*\w%?", text)
    if len(ours) < 5 or any(word not in theirs for word in ours if re.search(r"\d", word)):
        return False
    blocks = difflib.SequenceMatcher(None, ours, theirs, autojunk=False).get_matching_blocks()
    return sum(block.size for block in blocks) >= 0.8 * len(ours)


def objections(checks):
    """The numbers of the sentences that a judge objects to."""
    return {number for number, check in enumerate(checks, start=1) if check["problem"] != NONE}


def verdict(checks, answer):
    """One objection to words that are really in the answer is a fail."""
    problems = [check for check in checks if check["problem"] != NONE]
    if any(is_said(check["words"], answer) for check in problems):
        return FAIL
    return NO_VERDICT if problems else PASS


def page_id(page):
    """A short fingerprint. A verdict only counts for the exact page it was given for."""
    return hashlib.sha256(page.encode()).hexdigest()[:12]


def judge(ask, name, answer, pace=None, longest_reply=0):
    """One judge, one answer. An unreadable reply gets one more try, and after that there is no verdict."""
    page, allowed, how_many = fill_in(name, answer), problems(name), len(sentences(answer["answer"]))
    tokens_in = tokens_out = tries = 0
    dollars = 0.0
    checks = None
    while checks is None and tries < 2:
        if pace:
            pace.wait_for(model.estimate_tokens(page) + longest_reply)
        reply = ask(page, shape(name, how_many), tries + 1)  # the second try may be longer
        tokens_in += reply.tokens_in
        tokens_out += reply.tokens_out
        dollars += reply.dollars
        tries += 1
        checks = read_checks(reply.text, allowed, how_many)
    result = {"verdict": NO_VERDICT, "checks": [], "reply": reply.text[:300]}
    if checks is not None:
        result = {"verdict": verdict(checks, answer["answer"]), "checks": checks}
    used = {"tries": tries, "tokens_in": tokens_in, "tokens_out": tokens_out, "dollars": round(dollars, 6)}
    return {"id": answer["id"], "page": page_id(page), **result, **used}


def reasons(result):
    """Why an answer failed, in the judge's own words."""
    return [f'"{c["words"]}": {c["problem"]}. {c["data"]}' for c in result["checks"] if c["problem"] != NONE]

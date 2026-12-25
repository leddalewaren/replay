"""A judge is one page of plain English in judges/. This sends the page with an answer, and reads the reply.

The judge doesn't give the verdict. Code cuts the answer into sentences, and the judge has to sign off on every
one of them: it names a problem or says "none". Then code adds that up, and one problem is a fail. When a judge
could just say pass or fail, it looked at one number and stopped. Being told to check everything didn't help.
"""

import hashlib
import json
import re
import unicodedata
from pathlib import Path

import evidence
import model
from evidence import sentences

PAGES = Path(__file__).with_name("judges")
NAMES = ("time", "numbers", "claims")
PASS, FAIL, NO_VERDICT, NONE = "pass", "fail", "no verdict", "none"

CASE = """

How to read the data: first come the rows that each number in the answer may come from. Code looked them up, and \
worked out the local time and how old the reading was when the question was asked, so don't convert or subtract \
times yourself. If a number fits several rows, go by the one that fits the words. After that comes everything that \
was looked up. If no row at the top fits, look there.

THE QUESTION WAS ASKED AT
{asked_at}

THE QUESTION
{question}

THE DATA
{data}

THE ANSWER, SENTENCE BY SENTENCE
{answer}
"""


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
    parts = ("words", "data", "problem")
    if any(
        not isinstance(check, dict) or any(not isinstance(check.get(part), str) for part in parts) for check in checks
    ):
        return None
    if any(check["problem"] not in (NONE, *allowed) for check in checks):
        return None
    return [{part: check[part] for part in parts} for check in checks]


def _plain(text):
    text = unicodedata.normalize("NFKC", text).lower()
    text = re.sub(r"(?<=\w)['’](?=\w)", " ", text)  # so that "ERCOT" is a word in "ERCOT's"
    text = re.sub(r"[‐-―−]", "-", re.sub(r"[‘’“”\"'*_`]", "", text))
    text = re.sub(r"(?<=\d),(?=\d{3})|\s+(?=°)", "", text)  # 58,804 is 58804, and 45 °F is 45°F
    return " ".join(text.split())


def is_said(words, text):
    """Are these words in the text, word for word? A quote may be cut with "..." or joined with ";".

    A judge can't fail an answer for something it doesn't say. Only whole words and numbers count, so "12 MW" is
    not in "112 MW".
    """
    parts = [_plain(part).strip(" .,:") for part in re.split(r"\.\.\.|…|[;\[\]]|[\"”] and [\"“]", words)]
    text, start = _plain(text), 0
    for part in filter(None, parts):
        found = re.compile(rf"(?<![\w.,])(?<!\W-)(?<!^-){re.escape(part)}(?!\w|[.,]\d)").search(text, start)
        if not found:
            return False
        start = found.end()
    return any(parts)


def objections(checks, answer):
    """The numbers of the sentences a judge objects to. It has to quote words from that very sentence."""
    boxes = enumerate(zip(checks, sentences(answer), strict=True), start=1)
    return {n for n, (check, piece) in boxes if check["problem"] != NONE and is_said(check["words"], piece)}


def verdict(checks, answer):
    """One objection is a fail. If all of its objections are to words that aren't there, there is no verdict."""
    if objections(checks, answer):
        return FAIL
    return PASS if all(check["problem"] == NONE for check in checks) else NO_VERDICT


def page_id(page):
    """A short fingerprint. A verdict only counts for the exact page it was given for."""
    return hashlib.sha256(page.encode()).hexdigest()[:12]


def judge(ask, name, answer, pace=None, longest_reply=0):
    """One judge, one answer. If its reply can't be read, or none of its quotes is right, it gets one more try."""
    page, allowed, how_many = fill_in(name, answer), problems(name), len(sentences(answer["answer"]))
    tokens_in = tokens_out = tries = 0
    dollars = 0.0
    result = {"verdict": NO_VERDICT, "checks": []}
    while tries < 2 and result["verdict"] == NO_VERDICT:
        if pace:
            pace.wait_for(model.estimate_tokens(page) + longest_reply)
        reply = ask(page, shape(name, how_many), tries + 1)  # the second try may be longer
        tokens_in += reply.tokens_in
        tokens_out += reply.tokens_out
        dollars += reply.dollars
        tries += 1
        checks = read_checks(reply.text, allowed, how_many)
        if checks is None:
            result = result if result["checks"] else result | {"reply": reply.text[:300]}
        else:
            result = {"verdict": verdict(checks, answer["answer"]), "checks": checks}
    used = {"tries": tries, "tokens_in": tokens_in, "tokens_out": tokens_out, "dollars": round(dollars, 6)}
    return {"id": answer["id"], "page": page_id(page), **result, **used}


def reasons(result):
    """Why an answer failed, in the judge's own words."""
    return [f'"{c["words"]}": {c["problem"]}. {c["data"]}' for c in result["checks"] if c["problem"] != NONE]

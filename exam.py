"""Give the judges the exam: answers where we know which are wrong. Then count the hits and the false alarms.

    uv run --env-file .env python exam.py                all three judges, and what they catch together
    uv run --env-file .env python exam.py time           one judge
    uv run --env-file .env python exam.py --rounds 3     ask three times, to see who changes their mind
    uv run --env-file .env python exam.py --final        the sealed exam, which only counts once

Verdicts are saved in results/. Running the same exam again costs nothing and prints the same score.
"""

import argparse
import csv
import hashlib
import json
import math
import random
import re
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import judge as judges
import model

EXAM = Path(__file__).with_name("exam")
RESULTS = Path(__file__).with_name("results")
GOOD_ANSWERS = 47  # how many good practice answers are mixed in with the 52 wrong ones
MOST_DOLLARS = 8.0  # for everything in results/ together, at list price

# ── The exam ─────────────────────────────────────────────────────────────────


def load(part="practice"):
    """The answers and, apart from them, the key. Its topics say which judge should catch a wrong answer."""
    lines = (EXAM / f"{part}.answers.jsonl").read_text(encoding="utf-8").splitlines()
    key = _table(f"{part}.key.csv")
    topics = _table(f"{part}.topics.csv") if (EXAM / f"{part}.topics.csv").exists() else {}
    for name, row in key.items():
        # The readers only noted "time" or "other". For practice, "other" was sorted into numbers and claims later.
        row["topics"] = set(row["about"].split(" and ")) - {""}
        if topics:
            row["topics"] = (row["topics"] - {"other"}) | set(topics.get(name, {"topics": ""})["topics"].split())
    return [json.loads(line) for line in lines], key


def _table(name):
    with open(EXAM / name, encoding="utf-8", newline="") as file:
        return {row["id"]: row for row in csv.DictReader(file)}


def pick(answers, key, good=GOOD_ANSWERS):
    """Every wrong answer, plus good ones drawn at random, always the same."""
    wrong = [one for one in answers if key[one["id"]]["verdict"] == "wrong"]
    right = [one for one in answers if key[one["id"]]["verdict"] == "right"]
    chosen = wrong + random.Random(1).sample(right, min(good, len(right)))
    return sorted(chosen, key=lambda one: one["id"])


def ten(answers):
    """The ten that a person judges by hand. make_exam.py picked them, and they never change."""
    by_id = {one["id"]: one for one in answers}
    return [by_id[name] for name in (EXAM / "ten.txt").read_text().split()]


# ── The seal ─────────────────────────────────────────────────────────────────


def version():
    """A fingerprint of everything that decides a verdict: the pages, the sheet, how a reply is read, the models."""
    here = Path(__file__).parent
    parts = [here / "judge.py", here / "evidence.py", *sorted(judges.PAGES.glob("*.md"))]
    names = f"{model.MODELS[model.MAIN]} {model.MODELS[model.SECOND]}"
    return hashlib.sha256(b"".join(part.read_bytes() for part in parts) + names.encode()).hexdigest()[:12]


def _git(*words):
    return subprocess.run(["git", *words], cwd=EXAM.parent, capture_output=True, text=True, check=True).stdout.strip()


def open_seal():
    """The final exam is only fair once. Write down who took it, and refuse a second try by changed judges."""
    book = EXAM / "opened.csv"
    if book.exists():
        first = next(csv.DictReader(book.read_text(encoding="utf-8").splitlines()))
        if first["version"] != version():
            raise model.SetupProblem(
                f"the final exam was taken on {first['when']} by another version of the judges. They have been "
                "changed since, so a second try wouldn't be fair. Write new questions instead."
            )
        return
    if _git("status", "--porcelain", "--", ".", ":!results"):
        raise model.SetupProblem("save everything in Git first, so that it's clear which version took the exam.")
    row = {"when": f"{datetime.now():%Y-%m-%d %H:%M}", "commit": _git("rev-parse", "--short", "HEAD")}
    row |= {"version": version(), "models": f"{model.MAIN} and {model.SECOND}"}
    book.write_text(",".join(row) + "\n" + ",".join(row.values()) + "\n", encoding="utf-8")


# ── Asking ───────────────────────────────────────────────────────────────────


def results_path(name, model_name):
    """One file for each version of a judge's page and each model, so that versions can be compared."""
    version = judges.page_id((judges.PAGES / f"{name}.md").read_text(encoding="utf-8"))[:6]
    return RESULTS / f"{name}-{version}-{model_name}.jsonl"


def read_results(path):
    """{(answer, round): result}. If something was asked again, the newest result counts."""
    if not path.exists():
        return {}
    saved = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    return {(one["id"], one.get("round", 1)): one for one in saved}


def spent():
    """Everything that was ever asked, at list price. Only the part on Foundry is really paid, from a free credit."""
    lines = [line for path in RESULTS.rglob("*.jsonl") for line in path.read_text(encoding="utf-8").splitlines()]
    return sum(json.loads(line)["dollars"] for line in lines)


def run(ask, name, answers, model_name, rounds=1, say=print):
    """Ask one judge about every answer it hasn't seen yet, several at a time, saving each result at once.

    Returns one {answer: result} for each round.
    """
    path = results_path(name, model_name)
    done = read_results(path)
    pages = {answer["id"]: judges.page_id(judges.fill_in(name, answer)) for answer in answers}
    waiting = [
        (answer, turn)
        for turn in range(1, rounds + 1)
        for answer in answers
        if done.get((answer["id"], turn), {}).get("page") != pages[answer["id"]]
    ]
    if waiting:
        if (so_far := spent()) > MOST_DOLLARS:
            raise model.SetupProblem(f"${so_far:.2f} has been spent, and the limit is ${MOST_DOLLARS:.0f}.")
        say(f"Asking the {name} judge {len(waiting)} times, on {model_name}...")
    RESULTS.mkdir(exist_ok=True)
    used = model.MODELS[model_name]
    pace = model.Pace(int(used.tokens_per_minute * 0.9))
    saving = threading.Lock()

    def one(case):
        answer, turn = case
        result = {"round": turn} | judges.judge(ask, name, answer, pace, used.longest_reply)
        with saving, open(path, "a", encoding="utf-8") as file:
            file.write(json.dumps(result, ensure_ascii=False) + "\n")

    with ThreadPoolExecutor(used.at_once) as pool:
        list(pool.map(one, waiting))
    done = read_results(path)
    # The verdict is worked out from what the judge wrote, every time, so better code never has to ask again.
    for answer in answers:
        for turn in range(1, rounds + 1):
            result = done[answer["id"], turn]
            if "reply" not in result:
                result["verdict"] = judges.verdict(result["checks"], answer["answer"])
            result["objections"] = judges.objections(result["checks"])
    return [{name: done[name, turn] for name in pages} for turn in range(1, rounds + 1)]


# ── The score ────────────────────────────────────────────────────────────────


def together(results):
    """The three judges as one: an answer fails if any of them fails it."""
    verdicts = {}
    for name in results[0]:
        given = [one[name]["verdict"] for one in results]
        unclear = judges.NO_VERDICT if judges.NO_VERDICT in given else judges.PASS
        objections = set().union(*(one[name]["objections"] for one in results))
        verdicts[name] = {"verdict": judges.FAIL if judges.FAIL in given else unclear, "objections": objections}
    return verdicts


def sentences_with(words, answer):
    """The numbers of the sentences that hold any of these quotes. The key puts " / " or "..." between quotes."""
    quotes = [quote for quote in re.split(r" / |\.\.\.|…", words) if quote.strip()]
    found = set()
    for number, piece in enumerate(judges.sentences(answer["answer"]), start=1):
        # A long quote can also hold a whole sentence, or two.
        if any(judges.is_said(quote, piece) or judges.is_said(piece, quote) for quote in quotes):
            found.add(number)
    return found


def right_spot(answers, key, verdicts, caught):
    """How many of the caught answers have an objection to a sentence that the key calls wrong. The rest is luck."""
    by_id = {answer["id"]: answer for answer in answers}
    return sum(bool(verdicts[name]["objections"] & sentences_with(key[name]["said"], by_id[name])) for name in caught)


def score(answers, key, verdicts, topic=None):
    """What a judge did with the wrong answers it is there for, and with the good ones."""
    result = {"caught": [], "missed": [], "false alarms": [], "passed": [], "no verdict": []}
    for answer in answers:
        name = answer["id"]
        verdict = verdicts[name]["verdict"]
        wrong = key[name]["verdict"] == "wrong"
        if wrong and topic and topic not in key[name]["topics"]:
            continue  # wrong in a way that is another judge's job
        if verdict == judges.NO_VERDICT:
            result["no verdict"].append(name)
        elif verdict == judges.FAIL:
            result["caught" if wrong else "false alarms"].append(name)
        else:
            result["missed" if wrong else "passed"].append(name)
    return result


def likely_range(hits, tries):
    """Where the true share probably lies (95%, Wilson). With few answers, luck alone moves a score a lot."""
    if not tries:
        return 0.0, 1.0
    z, share = 1.96, hits / tries
    middle = share + z * z / (2 * tries)
    spread = z * math.sqrt(share * (1 - share) / tries + z * z / (4 * tries * tries))
    return (middle - spread) / (1 + z * z / tries), (middle + spread) / (1 + z * z / tries)


def report(title, answers, key, verdicts, topic=None, say=print):
    result = score(answers, key, verdicts, topic)
    everything = [name for names in result.values() for name in names]
    wrong = sum(key[name]["verdict"] == "wrong" for name in everything)
    caught, alarms = len(result["caught"]), len(result["false alarms"])
    parts = []
    for hits, tries, what in (
        (caught, wrong, "wrong answers caught"),
        (alarms, len(everything) - wrong, "good ones failed"),
    ):
        low, high = likely_range(hits, tries)
        parts.append(f"{hits:>3} of {tries:<3} {what} ({low:.0%} to {high:.0%})")
    unclear = f"   {len(result['no verdict'])} without a verdict" if result["no verdict"] else ""
    spot = f"{right_spot(answers, key, verdicts, result['caught'])} at the right sentence"
    say(f"{title:<10}{parts[0]}, {spot}   {parts[1]}{unclear}")
    return result


def final():
    """The sealed exam: 100 answers to 36 questions that nobody looked at while the judges were built."""
    open_seal()
    answers, key = load("final")
    wrong = sum(row["verdict"] == "wrong" for row in key.values())
    for model_name in (model.MAIN, model.SECOND):
        ask = model.connect(model_name)
        by_judge = {name: run(ask, name, answers, model_name)[0] for name in judges.NAMES}
        print(f"\nFinal exam on {model_name}")
        report("time", answers, key, by_judge["time"], "time")
        report("others", answers, key, together([by_judge["numbers"], by_judge["claims"]]), "other")
        result = report("together", answers, key, together(list(by_judge.values())))
        to_read = len(answers) - len(result["missed"]) - len(result["passed"])
        found = len(result["caught"]) + sum(key[name]["verdict"] == "wrong" for name in result["no verdict"])
        print(f"{to_read} of {len(answers)} are flagged. Reading only those shows {found} of the {wrong} wrong ones.")


def main():
    parser = argparse.ArgumentParser(description="Give the judges the exam.")
    parser.add_argument("judge", nargs="*", choices=[*judges.NAMES, []], help="which judges, or all three")
    parser.add_argument("--rounds", type=int, default=1, metavar="N", help="ask N times")
    parser.add_argument("--model", choices=sorted(model.MODELS), default=model.MAIN)
    parser.add_argument("--final", action="store_true", help="the sealed exam, with all three judges")
    options = parser.parse_args()
    if options.final:
        final()
        return

    everything, key = load()
    answers = pick(everything, key)
    names = {answer["id"] for answer in answers}
    ask = model.connect(options.model)
    rounds = {}
    for name in options.judge or judges.NAMES:
        # The ten that a person judges get asked too, so that the two can be compared. They don't count here.
        extra = [one for one in ten(everything) if one["id"] not in names] if name == "time" else []
        rounds[name] = run(ask, name, answers + extra, options.model, options.rounds)

    for turn in range(options.rounds):
        print(f"\nPractice exam on {options.model}" + (f", round {turn + 1}" if options.rounds > 1 else ""))
        for name, results in rounds.items():
            report(name, answers, key, results[turn], name)
        if len(rounds) == len(judges.NAMES):
            results = [{one["id"]: results[turn][one["id"]] for one in answers} for results in rounds.values()]
            report("together", answers, key, together(results))
    print(f"\nSpent so far, on everything: ${spent():.2f}")


if __name__ == "__main__":
    try:
        main()
    except model.SetupProblem as problem:
        sys.exit(f"Cannot start: {problem}")

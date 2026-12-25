"""Give the judges the exam: answers where we know which are wrong. Then count the hits and the false alarms.

    uv run --env-file .env python exam.py                all three judges, and what they catch together
    uv run --env-file .env python exam.py time           one judge
    uv run --env-file .env python exam.py everything     one judge with all the rules, instead of three
    uv run --env-file .env python exam.py --rounds 3     ask three times, to see who changes their mind
    uv run --env-file .env python exam.py --final        the sealed exam, which only counts once

Verdicts are saved in results/. Running the same exam again costs nothing and prints the same score.
"""

import argparse
import contextlib
import csv
import fcntl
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
ONE_FOR_ALL = "everything"  # a page with the rules of all three judges, to see if three are worth it
GOOD_ANSWERS = 47  # how many good practice answers are mixed in with the 52 wrong ones
MOST_DOLLARS = 8.0  # for everything in results/ together, at list price

# Who takes the sealed exam. This was decided before it was opened, and the first score is the one that counts.
FINALISTS = (
    ("three judges, Claude Haiku", model.MAIN, judges.NAMES),
    ("one judge with all the rules, Claude Haiku", model.MAIN, (ONE_FOR_ALL,)),
    ("three judges, GPT-OSS", model.SECOND, judges.NAMES),
)

# ── The exam ─────────────────────────────────────────────────────────────────


def load(part="practice"):
    """The answers and, apart from them, the key. Its topics say which judge should catch a wrong answer."""
    if part == "final" and not book().exists():
        raise model.SetupProblem("the final exam is sealed. Only exam.py --final opens it.")
    lines = (EXAM / f"{part}.answers.jsonl").read_text(encoding="utf-8").splitlines()
    answers, key = [json.loads(line) for line in lines], _table(f"{part}.key.csv")
    if len(answers) != len(key) or {one["id"] for one in answers} != set(key):
        raise ValueError(f"the {part} answers and their key don't fit together")
    # The readers only noted "time" or "other". For practice, "other" was sorted into numbers and claims later.
    sorted_later = _table("practice.topics.csv") if part == "practice" else {}
    for name, row in key.items():
        row["topics"] = set(row["about"].split(" and ")) - {""}
        if part == "practice" and "other" in row["topics"]:
            row["topics"] = (row["topics"] - {"other"}) | set(sorted_later[name]["topics"].split())
    return answers, key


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


# ── Asking ───────────────────────────────────────────────────────────────────


def results_path(name, model_name, folder=None):
    """One file for each version of a judge's page and each model, so that versions can be compared."""
    version = judges.page_id((judges.PAGES / f"{name}.md").read_text(encoding="utf-8"))[:6]
    return (folder or RESULTS) / f"{name}-{version}-{model_name}.jsonl"


def read_results(path):
    """{(answer, round, page): result}. If something was asked twice, the first reply counts."""
    return _results_in(path.read_bytes()) if path.exists() else {}


def _results_in(saved):
    results = {}
    for one in map(json.loads, saved.decode("utf-8").splitlines()):
        results.setdefault((one["id"], one.get("round", 1), one["page"]), one)
    return results


def read_again(result, answer):
    """The verdict is worked out from what the judge wrote, every time, so better code never has to ask again."""
    if "reply" in result:  # nobody could read it
        return result | {"objections": set()}
    checks, text = result["checks"], answer["answer"]
    return result | {"verdict": judges.verdict(checks, text), "objections": judges.objections(checks, text)}


def spent():
    """Everything that was ever asked, at list price. Only the part on Foundry is really paid, from a free credit."""
    lines = [line for path in RESULTS.rglob("*.jsonl") for line in path.read_text(encoding="utf-8").splitlines()]
    return sum(json.loads(line)["dollars"] for line in lines)


def run(ask, name, answers, model_name, rounds=1, say=print, folder=None):
    """Ask one judge about every answer it hasn't seen yet, several at a time, saving each result at once.

    Returns one {answer: result} for each round.
    """
    path = results_path(name, model_name, folder)
    done = read_results(path)
    turns = range(1, rounds + 1)
    pages = {answer["id"]: judges.page_id(judges.fill_in(name, answer)) for answer in answers}
    waiting = [(one, turn) for turn in turns for one in answers if (one["id"], turn, pages[one["id"]]) not in done]
    if waiting:
        if (so_far := spent()) > MOST_DOLLARS:
            raise model.SetupProblem(f"${so_far:.2f} has been spent, and the limit is ${MOST_DOLLARS:.0f}.")
        say(f"Asking the {name} judge {len(waiting)} times, on {model_name}...")
    path.parent.mkdir(parents=True, exist_ok=True)
    used = model.MODELS[model_name]
    pace = model.Pace(int(used.tokens_per_minute * 0.9))
    saving = threading.Lock()

    def one_case(case):
        answer, turn = case
        result = {"round": turn} | judges.judge(ask, name, answer, pace, used.longest_reply)
        with saving, open(path, "a", encoding="utf-8") as file:
            file.write(json.dumps(result, ensure_ascii=False) + "\n")

    with ThreadPoolExecutor(used.at_once) as pool:
        list(pool.map(one_case, waiting))
    done = read_results(path)
    return [{a["id"]: read_again(done[a["id"], turn, pages[a["id"]]], a) for a in answers} for turn in turns]


# ── The score ────────────────────────────────────────────────────────────────


def together(results):
    """Several judges as one: an answer fails if any of them fails it."""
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


def likely_range(share, tries):
    """Where the true share probably lies (95%, Wilson). With few tries, luck alone moves a score a lot."""
    if not tries:
        return 0.0, 1.0
    z = 1.96
    middle = share + z * z / (2 * tries)
    spread = z * math.sqrt(share * (1 - share) / tries + z * z / (4 * tries * tries))
    return (middle - spread) / (1 + z * z / tries), (middle + spread) / (1 + z * z / tries)


def report(title, answers, key, verdicts, topic=None, say=print):
    """One line: wrong answers caught, how many of those with an objection to a sentence that the key calls wrong,
    good answers failed, and replies without a verdict."""
    result = score(answers, key, verdicts, topic)
    everything = [name for names in result.values() for name in names]
    parts = []
    for verdict, hits, what in (
        ("wrong", len(result["caught"]), "wrong answers caught"),
        ("right", len(result["false alarms"]), "good ones failed"),
    ):
        names = [name for name in everything if key[name]["verdict"] == verdict]
        # Asking one question five times isn't five independent tests, so for the range each question counts once.
        questions = len({name.split("-")[0] for name in names})
        low, high = likely_range(hits / max(len(names), 1), questions)
        unclear = sum(key[name]["verdict"] == verdict for name in result["no verdict"])
        parts.append(f"{hits:>3} of {len(names):<3} {what} ({low:.0%} to {high:.0%})")
        parts[-1] += f", {unclear} without a verdict" if unclear else ""
    by_id = {answer["id"]: answer for answer in answers}
    spots = {name: sentences_with(key[name]["said"], by_id[name]) for name in result["caught"]}
    right_spot = sum(bool(verdicts[name]["objections"] & spots[name]) for name in spots)
    say(f"{title:<10}{parts[0]}, {right_spot} at the right sentence   {parts[1]}")
    return result


# ── The sealed exam ──────────────────────────────────────────────────────────


def book():
    """Who took the final exam, when, and what the replies were."""
    return EXAM / "opened.json"


def version():
    """A fingerprint of everything that decides a score: the code, the judges' pages, the answers and the key."""
    here = Path(__file__).parent
    parts = [here / f"{name}.py" for name in ("evidence", "exam", "judge", "model")]
    parts += sorted(judges.PAGES.glob("*.md")) + [EXAM / "final.answers.jsonl", EXAM / "final.key.csv"]
    return _fingerprint(b"".join(part.read_bytes() for part in parts))


def _fingerprint(content):
    return hashlib.sha256(content).hexdigest()[:16]


def _git(*words):
    return subprocess.run(["git", *words], cwd=EXAM.parent, capture_output=True, text=True, check=True).stdout.strip()


@contextlib.contextmanager
def nobody_else():
    """Two runs at the same time would both ask, and the quicker one would count."""
    with open(EXAM / "final.lock", "w") as file:
        try:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise model.SetupProblem("the final exam is already running somewhere else.") from None
        yield


def open_seal(asks, folder):
    """The final exam is only fair once. Write down who takes it, and refuse a second try by changed judges."""
    if not book().exists():
        if _git("status", "--porcelain", "--", ".", ":!results"):
            raise model.SetupProblem("save everything in Git first, so that it's clear which version took the exam.")
        if folder.exists() and any(folder.iterdir()):
            raise model.SetupProblem(f"{folder} has to be empty before the final exam is opened.")
        for name, ask in asks.items():  # does everybody answer? Better to find out before the seal is broken
            if judges.judge(ask, "time", load()[0][0])["verdict"] == judges.NO_VERDICT:
                raise model.SetupProblem(f"{name} gave no usable reply to a practice question.")
        opened = {"opened": f"{datetime.now():%Y-%m-%d %H:%M}", "commit": _git("rev-parse", "HEAD")}
        _write_down(opened | {"version": version()})
    record = json.loads(book().read_text(encoding="utf-8"))
    if record["version"] != version():
        raise model.SetupProblem(
            f"the final exam was opened on {record['opened']} by another version of the judges. They have been "
            "changed since, so a second try wouldn't be fair. Write new questions instead."
        )
    return record


def _write_down(record):
    """All of it or nothing, even if the power goes out."""
    new = book().with_suffix(".new")
    new.write_text(json.dumps(record, indent=1), encoding="utf-8")
    new.replace(book())


def replies(record, answers, folder):
    """{(model, judge): verdicts} from the saved replies. Nobody is asked, and nothing may have changed."""
    verdicts = {}
    for name, fingerprint in record["replies"].items():
        saved = (folder / name).read_bytes() if (folder / name).exists() else b""
        if _fingerprint(saved) != fingerprint:
            raise model.SetupProblem(f"{name} in {folder} is not the one that was written down when the exam ended.")
        judge_name, _, model_name = name.removesuffix(".jsonl").split("-", 2)
        done = _results_in(saved)
        verdicts[model_name, judge_name] = {
            one["id"]: read_again(done[one["id"], 1, judges.page_id(judges.fill_in(judge_name, one))], one)
            for one in answers
        }
    return verdicts


def final(say=print):
    """The sealed exam: 100 answers to 36 questions that nobody looked at while the judges were built."""
    asks = {name: model.connect(name) for name in (model.MAIN, model.SECOND)}
    folder = RESULTS / "final"
    with nobody_else():
        record = open_seal(asks, folder)
        answers, key = load("final")
        if "replies" not in record:
            for _, model_name, names in FINALISTS:
                for name in names:
                    run(asks[model_name], name, answers, model_name, say=say, folder=folder)
            # Write down what the replies were before anyone sees a score. From here on they can only be replayed.
            fingerprints = {path.name: _fingerprint(path.read_bytes()) for path in sorted(folder.glob("*.jsonl"))}
            record |= {"finished": f"{datetime.now():%Y-%m-%d %H:%M}", "replies": fingerprints}
            if record["version"] != version():
                raise model.SetupProblem("something was changed while the final exam was running.")
            _write_down(record)
        verdicts = replies(record, answers, folder)

    wrong = sum(row["verdict"] == "wrong" for row in key.values())
    for title, model_name, names in FINALISTS:
        given = {name: verdicts[model_name, name] for name in names}
        say(f"\nFinal exam: {title}")
        if len(names) > 1:
            report("time", answers, key, given["time"], "time", say)
            report("others", answers, key, together([given["numbers"], given["claims"]]), "other", say)
        result = report("all", answers, key, together(list(given.values())), say=say)
        flagged = [name for what in ("caught", "false alarms", "no verdict") for name in result[what]]
        found = sum(key[name]["verdict"] == "wrong" for name in flagged)
        say(
            f"A person would read {len(flagged)} of the {len(answers)}, with {found} of the {wrong} wrong ones in them."
        )


def main():
    parser = argparse.ArgumentParser(description="Give the judges the exam.")
    parser.add_argument("judge", nargs="*", choices=[*judges.NAMES, ONE_FOR_ALL, []], help="which, or all three")
    parser.add_argument("--rounds", type=int, default=1, metavar="N", help="ask N times")
    parser.add_argument("--model", choices=sorted(model.MODELS), default=model.MAIN)
    parser.add_argument("--final", action="store_true", help="the sealed exam")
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
            report(name, answers, key, results[turn], None if name == ONE_FOR_ALL else name)
        if set(rounds) == set(judges.NAMES):
            theirs = [{one["id"]: results[turn][one["id"]] for one in answers} for results in rounds.values()]
            report("together", answers, key, together(theirs))
    print(f"\nSpent so far, on everything: ${spent():.2f}")


if __name__ == "__main__":
    try:
        main()
    except model.SetupProblem as problem:
        sys.exit(f"Cannot start: {problem}")

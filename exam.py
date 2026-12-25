"""Give the judges the exam: answers where we know which are wrong. Then count the hits and the false alarms.

    uv run --env-file .env python exam.py                all three judges, and what they catch together
    uv run --env-file .env python exam.py time           one judge
    uv run --env-file .env python exam.py --rounds 3     ask three times, to see who changes their mind

Verdicts are saved in results/. Running the same exam again costs nothing and prints the same score.
"""

import argparse
import csv
import json
import math
import random
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import judge as judges
import model

EXAM = Path(__file__).with_name("exam")
RESULTS = Path(__file__).with_name("results")
GOOD_ANSWERS = 47  # how many good practice answers are mixed in with the 52 wrong ones
MOST_DOLLARS = 5.0  # for everything in results/ together

# ── The exam ─────────────────────────────────────────────────────────────────


def load(part="practice"):
    """The answers and, apart from them, the key. Its topics say which judge should catch a wrong answer."""
    lines = (EXAM / f"{part}.answers.jsonl").read_text(encoding="utf-8").splitlines()
    key = _table(f"{part}.key.csv")
    topics = _table(f"{part}.topics.csv") if (EXAM / f"{part}.topics.csv").exists() else {}
    for name, row in key.items():
        about_time = {"time"} if "time" in row["about"] else set()
        row["topics"] = about_time | set(topics.get(name, {"topics": ""})["topics"].split())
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
    """Dollars for everything that was ever asked, at list price."""
    total = 0.0
    for path in RESULTS.rglob("*.jsonl"):
        model_name = next(name for name in model.MODELS if path.stem.endswith(name))
        for line in path.read_text(encoding="utf-8").splitlines():
            one = json.loads(line)
            total += model.cost(model_name, one["tokens_in"], one["tokens_out"])
    return total


def run(client, name, answers, model_name, rounds=1, say=print):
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
    pace = model.Pace(int(model.MODELS[model_name].tokens_per_minute * 0.9))
    saving = threading.Lock()

    def one(case):
        answer, turn = case
        result = {"round": turn} | judges.judge(client, name, answer, model_name, pace)
        with saving, open(path, "a", encoding="utf-8") as file:
            file.write(json.dumps(result, ensure_ascii=False) + "\n")

    with ThreadPoolExecutor(8) as pool:
        list(pool.map(one, waiting))
    done = read_results(path)
    return [{name: done[name, turn] for name in pages} for turn in range(1, rounds + 1)]


# ── The score ────────────────────────────────────────────────────────────────


def together(results):
    """The three judges as one: an answer fails if any of them fails it."""
    verdicts = {}
    for name in results[0]:
        given = [one[name]["verdict"] for one in results]
        unclear = judges.NO_VERDICT if judges.NO_VERDICT in given else judges.PASS
        verdicts[name] = {"verdict": judges.FAIL if judges.FAIL in given else unclear}
    return verdicts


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


def report(title, result, key, say=print):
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
    say(f"{title:<10}{parts[0]}   {parts[1]}{unclear}")


def main():
    parser = argparse.ArgumentParser(description="Give the judges the exam.")
    parser.add_argument("judge", nargs="*", choices=[*judges.NAMES, []], help="which judges, or all three")
    parser.add_argument("--rounds", type=int, default=1, metavar="N", help="ask N times")
    parser.add_argument("--model", choices=sorted(model.MODELS), default="gpt-oss-120b")
    options = parser.parse_args()

    everything, key = load()
    answers = pick(everything, key)
    names = {answer["id"] for answer in answers}
    client = model.connect()
    rounds = {}
    for name in options.judge or judges.NAMES:
        # The ten that a person judges get asked too, so that the two can be compared. They don't count here.
        extra = [one for one in ten(everything) if one["id"] not in names] if name == "time" else []
        rounds[name] = run(client, name, answers + extra, options.model, options.rounds)

    for turn in range(options.rounds):
        print(f"\nPractice exam on {options.model}" + (f", round {turn + 1}" if options.rounds > 1 else ""))
        for name, results in rounds.items():
            report(name, score(answers, key, results[turn], name), key)
        if len(rounds) == len(judges.NAMES):
            results = [{one["id"]: results[turn][one["id"]] for one in answers} for results in rounds.values()]
            report("together", score(answers, key, together(results)), key)
    print(f"\nSpent so far, on everything: ${spent():.2f}")


if __name__ == "__main__":
    try:
        main()
    except model.SetupProblem as problem:
        sys.exit(f"Cannot start: {problem}")

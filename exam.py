"""Give a judge the exam: answers where we know which are wrong. Then count its hits and its false alarms.

    uv run --env-file .env python exam.py time
    uv run --env-file .env python exam.py time --data raw --model gpt-4.1-mini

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
TOPICS = {"time": "time"}  # which kind of mistake each judge is there to catch
GOOD_ANSWERS = 47  # with the 33 wrong ones, that makes 80


def load(part="practice"):
    """The answers and, apart from them, the key."""
    lines = (EXAM / f"{part}.answers.jsonl").read_text(encoding="utf-8").splitlines()
    with open(EXAM / f"{part}.key.csv", encoding="utf-8", newline="") as file:
        key = {row["id"]: row for row in csv.DictReader(file)}
    return [json.loads(line) for line in lines], key


def pick(answers, key, topic, good=GOOD_ANSWERS):
    """Every answer with this judge's kind of mistake, plus good ones drawn at random, always the same."""
    wrong = [one for one in answers if key[one["id"]]["verdict"] == "wrong" and topic in key[one["id"]]["about"]]
    right = [one for one in answers if key[one["id"]]["verdict"] == "right"]
    chosen = wrong + random.Random(1).sample(right, min(good, len(right)))
    return sorted(chosen, key=lambda one: one["id"])


def ten(answers):
    """The ten that a person judges by hand. make_exam.py picked them, and they never change."""
    by_id = {one["id"]: one for one in answers}
    return [by_id[name] for name in (EXAM / "ten.txt").read_text().split()]


# ── Running it ───────────────────────────────────────────────────────────────


def results_path(name, data, model_name):
    """One file for each version of the judge's page, kind of data and model, so that all can be compared."""
    version = judges.page_id((judges.PAGES / f"{name}.md").read_text(encoding="utf-8"))[:6]
    return RESULTS / f"{name}-{version}-{data}-{model_name}.jsonl"


def read_results(path):
    if not path.exists():
        return {}
    return {(one := json.loads(line))["id"]: one for line in path.read_text(encoding="utf-8").splitlines()}


def run(client, name, answers, data, model_name, say=print):
    """Ask the judge about every answer it hasn't seen yet, several at a time, saving each verdict at once."""
    path = results_path(name, data, model_name)
    done = read_results(path)
    waiting = [
        answer
        for answer in answers
        if done.get(answer["id"], {}).get("page") != judges.page_id(judges.fill_in(name, answer, data))
    ]
    if waiting:
        say(f"Asking the {name} judge about {len(waiting)} answers, on {model_name}...")
    RESULTS.mkdir(exist_ok=True)
    pace = model.Pace(int(model.MODELS[model_name].tokens_per_minute * 0.9))
    saving = threading.Lock()

    def one(answer):
        verdict = judges.judge(client, name, answer, model_name, data, pace)
        with saving, open(path, "a", encoding="utf-8") as file:
            file.write(json.dumps(verdict, ensure_ascii=False) + "\n")

    with ThreadPoolExecutor(8) as pool:
        list(pool.map(one, waiting))
    return read_results(path)


# ── The score ────────────────────────────────────────────────────────────────


def likely_range(hits, tries):
    """Where the true share probably lies (95%, Wilson). With few answers, luck alone moves a score a lot."""
    if not tries:
        return 0.0, 1.0
    z, share = 1.96, hits / tries
    middle = share + z * z / (2 * tries)
    spread = z * math.sqrt(share * (1 - share) / tries + z * z / (4 * tries * tries))
    return (middle - spread) / (1 + z * z / tries), (middle + spread) / (1 + z * z / tries)


def score(answers, key, verdicts):
    """The four numbers that matter, and which answers are behind them."""
    result = {"caught": [], "missed": [], "false alarms": [], "passed": [], "no verdict": []}
    for answer in answers:
        name = answer["id"]
        verdict = verdicts[name]["verdict"]
        wrong = key[name]["verdict"] == "wrong"
        if verdict == judges.NO_VERDICT:
            result["no verdict"].append(name)
        elif verdict == judges.FAIL:
            result["caught" if wrong else "false alarms"].append(name)
        else:
            result["missed" if wrong else "passed"].append(name)
    return result


def report(result, key, say=print):
    wrong = sum(key[name]["verdict"] == "wrong" for names in result.values() for name in names)
    good = sum(len(names) for names in result.values()) - wrong
    for label, hits, tries, of_what in (
        ("Caught", len(result["caught"]), wrong, "wrong answers"),
        ("False alarms", len(result["false alarms"]), good, "good answers"),
    ):
        low, high = likely_range(hits, tries)
        say(f"{label + ':':<14}{hits} of {tries} {of_what} ({hits / tries:.0%}, likely {low:.0%} to {high:.0%})")
    say(f"{'No verdict:':<14}{len(result['no verdict'])}")


def main():
    parser = argparse.ArgumentParser(description="Give a judge the exam.")
    parser.add_argument("judge", choices=sorted(TOPICS))
    parser.add_argument("--data", choices=sorted(judges.DATA), default="sheet")
    parser.add_argument("--model", choices=sorted(model.MODELS), default="gpt-oss-120b")
    options = parser.parse_args()

    everything, key = load()
    answers = pick(everything, key, TOPICS[options.judge])
    # The ten that a person judges get asked too, so that the two can be compared. They don't count here.
    names = {answer["id"] for answer in answers}
    extra = [answer for answer in ten(everything) if answer["id"] not in names]
    verdicts = run(model.connect(), options.judge, answers + extra, options.data, options.model)
    print(f"\nThe {options.judge} judge on {options.model}, data: {options.data}\n")
    report(score(answers, key, verdicts), key)
    used = [verdicts[answer["id"]] for answer in answers]
    dollars = model.cost(options.model, sum(v["tokens_in"] for v in used), sum(v["tokens_out"] for v in used))
    print(f"{'Cost:':<14}${dollars:.3f}")


if __name__ == "__main__":
    try:
        main()
    except model.SetupProblem as problem:
        sys.exit(f"Cannot start: {problem}")

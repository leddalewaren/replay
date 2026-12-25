"""Build the exam from the answers saved in the gridpulse-foundry project. Run once.

    uv run python make_exam.py

An AI agent answered questions about the U.S. power grid. Two AI readers, Claude and Gemini, then compared
every answer with the raw data. An answer counts as wrong if both said so, and as right if neither did. The
ones they disagreed on are left out, because an exam needs a clear answer key.

    practice    40 questions, asked six times. We may look at these as often as we like.
    final       36 newer questions, asked three times. Sealed: nobody reads them until the judges are done.

ten.txt lists the ten practice answers that a person judges by hand.

The answers and the key go into separate files, so that a judge can never be shown the key by accident.
"""

import csv
import itertools
import json
import random
import sys
from pathlib import Path

import evidence

SOURCE = Path("~/PycharmProjects/gridpulse-foundry").expanduser()
EXAM = Path(__file__).with_name("exam")
KEY_COLUMNS = ("id", "verdict", "about", "said", "data_says")

# Not in those ten: the first run, because its mistakes are written up in the other project, and the questions
# used as examples in the walkthrough or talked about while this was built.
NOT_THE_FIRST_RUN = "-175316"
GIVEN_AWAY = ("q01", "q02", "q06", "q16", "q17", "q21", "q32", "q35", "q37")
LONGEST_SHEET = 17_500  # characters. The page shows the rows that matter first, so each takes about a minute


def questions_kyle_will_discuss():
    """Kyle checks ten answers by hand and talks about them. Those questions can't stay in a sealed exam."""
    ten = (SOURCE / "Check ten answers.md").read_text(encoding="utf-8").lower()
    lines = (SOURCE / "new_questions.jsonl").read_text(encoding="utf-8").splitlines()
    new = [json.loads(line) for line in lines if line.strip()]
    return {question["id"] for question in new if question["question"].lower() in ten}


def as_case(attempt, run, agent):
    """One of GridPulse's saved answers in the form that the judges read."""
    return {
        # The id says which question and which run, and nothing about right or wrong.
        "id": f"{attempt['id']}-{run[-6:]}",
        "question": attempt["question"]["question"],
        "asked_at": attempt["now_utc"],
        "agent": agent,
        "looked_up": [
            {"tool": call["name"], "input": call["input"], "output": call["output"]} for call in attempt["tool_calls"]
        ],
        "answer": attempt["answer"],
    }


def read_attempts(path):
    """The last finished answer to each question in one saved run."""
    attempts = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        attempt = json.loads(line)
        if attempt["answer"]:
            attempts[attempt["id"]] = attempt
    return attempts


def build():
    with open(SOURCE / "runs" / "checked_answers.csv", encoding="utf-8", newline="") as file:
        checked = [row for row in csv.DictReader(file) if row["verdict"] != "debatable"]
    left_out = questions_kyle_will_discuss()
    runs = {run: read_attempts(SOURCE / "runs" / f"{run}.jsonl") for run in {row["run"] for row in checked}}

    parts = {"practice": ([], []), "final": ([], [])}
    for row in checked:
        if row["id"] in left_out:
            continue
        part = "practice" if row["id"].startswith("q") else "final"
        answers, key = parts[part]
        attempt = runs[row["run"]][row["id"]]
        answers.append(as_case(attempt, row["run"], f"GridPulse {row['gridpulse']}"))
        name = answers[-1]["id"]
        key.append(
            {
                "id": name,
                "verdict": "wrong" if row["verdict"] == "wrong" else "right",
                "about": row["about"],
                "said": row["said"],
                "data_says": row["data_says"],
            }
        )
    return parts


def pick_ten(answers, key):
    """The ten a person judges: ten different questions, about half answered badly, each with a dated number."""
    order = random.Random(1)
    fits = [
        one
        for one in answers
        if NOT_THE_FIRST_RUN not in one["id"]
        and one["id"].split("-")[0] not in GIVEN_AWAY
        and "age when asked" in (sheet := evidence.sheet(one))
        and len(sheet) <= LONGEST_SHEET
    ]
    order.shuffle(fits)
    bad = [one for one in fits if key[one["id"]]["verdict"] == "wrong" and "time" in key[one["id"]]["about"]]
    good = [one for one in fits if key[one["id"]]["verdict"] == "right"]
    # Half of the good ones come from the older agent, because the newer one has a style that gives it away.
    good_old = [one for one in good if one["agent"] == "GridPulse 0.1"]
    how_many_bad = order.choice((4, 5, 6))
    chosen = {}  # by question, so that no question comes up twice
    for group, enough in ((bad, how_many_bad), (good_old, how_many_bad + (10 - how_many_bad) // 2), (good, 10)):
        for one in group:
            if len(chosen) < enough:
                chosen.setdefault(one["id"].split("-")[0], one)
    chosen = list(chosen.values())
    # Shuffle until good and bad take turns often enough. The first try had all the good ones in a row.
    for _ in range(1000):
        order.shuffle(chosen)
        if switches([key[one["id"]]["verdict"] for one in chosen]) >= 5:
            return chosen
    raise ValueError("too few good or bad answers to mix them")


def switches(verdicts):
    """How often a verdict differs from the one before it."""
    return sum(one != other for one, other in itertools.pairwise(verdicts))


def main():
    if (EXAM / "practice.answers.jsonl").exists():
        sys.exit("The exam is already built. Building it again could change it, and old scores wouldn't compare.")
    EXAM.mkdir(exist_ok=True)
    for part, (answers, key) in build().items():
        lines = "".join(json.dumps(answer, ensure_ascii=False) + "\n" for answer in answers)
        (EXAM / f"{part}.answers.jsonl").write_text(lines, encoding="utf-8")
        with open(EXAM / f"{part}.key.csv", "w", encoding="utf-8", newline="") as file:
            writer = csv.DictWriter(file, KEY_COLUMNS)
            writer.writeheader()
            writer.writerows(key)
        wrong = [row for row in key if row["verdict"] == "wrong"]
        about_time = sum("time" in row["about"] for row in wrong)
        questions = len({answer["id"].split("-")[0] for answer in answers})
        print(
            f"{part}: {len(answers)} answers to {questions} questions. "
            f"{len(wrong)} are wrong, {about_time} of them about time."
        )

        if part == "practice":
            names = [one["id"] for one in pick_ten(answers, {row["id"]: row for row in key})]
            (EXAM / "ten.txt").write_text("\n".join(names) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()

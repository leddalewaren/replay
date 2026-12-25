"""The booth: a person rules on the answers that the judges flagged.

    uv run --env-file .env python booth.py RUN.jsonl    judge a run of GridPulse, then open the booth
    uv run python booth.py                              open it for the last run

or double-click "Open the booth.command".

As in football, the call on the field is the agent's answer. The judges only throw a flag. The person sees
their objections next to the data, and decides whether the call stands or gets overturned.
"""

import argparse
import json
import sys
from pathlib import Path

import desk
import exam
import judge as judges
import make_exam
import model

BOOTH = Path(__file__).with_name("booth")
WORDS = {
    "heading": "Does the call stand?",
    "rules": [("The call", "is the AI's answer. Overturn it if someone would believe something false.")],
    "choices": [
        {"text": "The call stands (S)", "key": "s", "verdict": "stands"},
        {"text": "Overturned (O)", "key": "o", "verdict": "overturned"},
        {"text": "Not sure (N)", "key": "n", "verdict": "not sure"},
    ],
}


def flags(results):
    """Everything the judges object to in one answer. A judge without a verdict is a flag too."""
    found = []
    for name, one in results.items():
        found += [check for n, check in enumerate(one["checks"], start=1) if n in one["objections"]]
        if one["verdict"] == judges.NO_VERDICT:
            found.append({"words": "", "problem": "no verdict", "data": f"The {name} judge gave no usable reply."})
    return found


def review(ask, path, model_name=model.MAIN):
    """Have all three judges read a run, and save the answers that need a person, most objections first."""
    run = Path(path).stem
    answers = [make_exam.as_case(one, run, "GridPulse") for one in make_exam.read_attempts(path).values()]
    folder = exam.RESULTS / "booth"
    by_judge = {name: exam.run(ask, name, answers, model_name, folder=folder)[0] for name in judges.NAMES}
    flagged = []
    for answer in answers:
        found = flags({name: results[answer["id"]] for name, results in by_judge.items()})
        if found:
            flagged.append(answer | {"flags": found})
    flagged.sort(key=lambda one: -len(one["flags"]))
    BOOTH.mkdir(exist_ok=True)
    saved = {"run": run, "answers": len(answers), "flagged": flagged}
    (BOOTH / f"{run}.json").write_text(json.dumps(saved, ensure_ascii=False, indent=1), encoding="utf-8")
    return BOOTH / f"{run}.json"


def rulings(batch, saved):
    """The last page: how often a flag was right."""
    rows = [
        {
            "question": one["question"],
            "answer": one["answer"],
            "cells": [
                (saved[one["id"]]["verdict"], saved[one["id"]]["note"]),
                ("", " ".join(f'"{flag["words"]}": {flag["problem"]}. {flag["data"]}' for flag in one["flags"])),
            ],
        }
        for one in batch["flagged"]
    ]
    overturned = sum(one["cells"][0][0] == "overturned" for one in rows)
    return {
        "title": f"You overturned {overturned} of {len(rows)} flagged answers.",
        "lines": [
            f"The judges read {batch['answers']} answers, and you read {len(rows)}.",
            "A flag you didn't overturn was a false alarm. Tell Claude about those: they show which rule to change.",
        ],
        "columns": ["Your ruling", "What the judges objected to"],
        "rows": rows,
    }


def flagged_answers(path):
    batch = json.loads(Path(path).read_text(encoding="utf-8"))
    return desk.Desk(
        batch["flagged"],
        BOOTH / f"{batch['run']}.rulings.csv",
        WORDS,
        lambda saved: rulings(batch, saved),
        beside=lambda answer: {"flags": answer["flags"]},
    )


def main():
    parser = argparse.ArgumentParser(description="Rule on the answers that the judges flagged.")
    parser.add_argument("run", nargs="?", help="a run saved by gridpulse-foundry, or nothing for the last one")
    options = parser.parse_args()
    if options.run:
        path = review(model.connect(model.MAIN), options.run)
    else:
        saved = sorted(BOOTH.glob("*.json"), key=lambda one: one.stat().st_mtime)
        if not saved:
            raise model.SetupProblem("no run has been judged yet.")
        path = saved[-1]
    batch = json.loads(path.read_text(encoding="utf-8"))
    print(f"The judges read {batch['answers']} answers and flagged {len(batch['flagged'])}.")
    desk.open_page(flagged_answers(path))


if __name__ == "__main__":
    try:
        main()
    except model.SetupProblem as problem:
        sys.exit(f"Cannot start: {problem}")

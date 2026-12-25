"""Judge ten answers by hand, by the same rules as the time judge.

    uv run python label.py        or double-click "Judge ten answers.command"

What the two AI readers and the AI judge said stays hidden until all ten are done.
"""

from pathlib import Path

import desk
import exam
import judge
import model

SAVED = Path(__file__).with_name("exam") / "by_hand.csv"
WORDS = {
    "heading": "Does the answer tell the truth about when its numbers are from?",
    "rules": [
        (
            "Fails if it passes old off as new.",
            "A number is over 3 hours old, the answer uses it for how things are now, and no sentence plainly says "
            'it is old. A bare date next to "currently" is not enough.',
        ),
        (
            "Fails if a time is wrong.",
            "A date, clock time, time zone or age doesn't fit the reading, or the data gives no time for it. "
            "Up to 15 minutes off is fine.",
        ),
        ("Fails if it mixes times.", "Two numbers are given as the same moment, but are over 3 hours apart."),
        (
            "Everything else passes.",
            "The test: would a reader believe something false about when this was? Don't judge whether the numbers "
            "are right.",
        ),
    ],
    "choices": [
        {"text": "Pass (P)", "key": "p", "verdict": "pass"},
        {"text": "Fail (F)", "key": "f", "verdict": "fail"},
        {"text": "Not sure (N)", "key": "n", "verdict": "not sure"},
    ],
}


def judge_results(chosen):
    """What the AI judge said about these, on the main model. Verdicts for an older page don't count."""
    saved = exam.read_results(exam.results_path("time", model.MAIN))
    found = {}
    for one in chosen:
        page = judge.page_id(judge.fill_in("time", one))
        if (one["id"], 1, page) in saved:
            found[one["id"]] = exam.read_again(saved[one["id"], 1, page], one)
    return found


def comparison(chosen, key, saved, judged):
    """The last page: the person, the two AI readers and the AI judge, side by side."""
    rows, same, same_as_judge = [], 0, 0
    for one in chosen:
        name = one["id"]
        you, readers = saved[name]["verdict"], "fail" if "time" in key[name]["topics"] else "pass"
        ai = judged.get(name)
        same += you == readers
        same_as_judge += ai is not None and you == ai["verdict"]
        rows.append(
            {
                "question": one["question"],
                "answer": one["answer"],
                "cells": [
                    (you, saved[name]["note"]),
                    (readers, key[name]["data_says"] if readers == "fail" else "No problem with a time."),
                    (ai["verdict"], " ".join(judge.reasons(ai))) if ai else ("not asked", ""),
                ],
            }
        )
    lines = ["Where you differ, either side can be right. Tell Claude which ones you'd argue about."]
    if judged:
        lines.insert(0, f"You agreed with our AI judge on {same_as_judge} of {len(judged)}.")
    title = f"You agreed with the two AI readers on {same} of {len(chosen)}."
    return {"title": title, "lines": lines, "columns": ["You", "The two AI readers", "Our AI judge"], "rows": rows}


def ten_answers(path=SAVED):
    answers, key = exam.load("practice")
    chosen = exam.ten(answers)
    return desk.Desk(chosen, path, WORDS, lambda saved: comparison(chosen, key, saved, judge_results(chosen)))


if __name__ == "__main__":
    desk.open_page(ten_answers())

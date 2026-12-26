"""The scores on the front page have to be the ones that the saved replies give."""

import re
from pathlib import Path

import exam
import model
import stress

PAGE = (Path(__file__).parents[1] / "README.md").read_text(encoding="utf-8")


def scores_under(heading):
    """[[(hits, out of), (hits, out of)]] from the first table under a heading."""
    lines = PAGE.split(f"### {heading}\n")[1].splitlines()
    start = next(n for n, line in enumerate(lines) if line.startswith("|---"))
    rows = lines[start + 1 : lines.index("", start)]
    return [[(int(hits), int(tries)) for hits, tries in re.findall(r"(\d+)\sof\s(\d+)", row)] for row in rows]


def nobody(*_):
    raise AssertionError("every reply should be saved already")


def test_the_sealed_exam():
    said = []
    exam.final(say=said.append)
    totals = [re.findall(r"(\d+) of (\d+)", line) for line in said if line.startswith("all ")]
    assert scores_under("The sealed exam") == [[(int(a), int(b)) for a, b in total] for total in totals]


def test_the_planted_mistakes():
    rows = []
    answers, key = exam.load()
    for judge, cases in stress.plant(answers, key).items():
        befores = {before["id"]: before for _, before, _, _ in cases}
        results = exam.run(nobody, judge, [*befores.values(), *(after for _, _, after, _ in cases)], model.MAIN)[0]
        for kind in stress.KINDS[judge]:
            these = [case for case in cases if case[0] == kind]
            caught = sum(stress.found(results[after["id"]], words) for _, _, after, words in these)
            flagged = sum(results[before["id"]]["verdict"] == "fail" for _, before, _, _ in these)
            rows.append([(caught, len(these)), (flagged, len(these))])
    assert scores_under("Trying to break the judges") == rows

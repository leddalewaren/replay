import json

import evidence
import exam
import judge
import stress

ANSWERS, KEY = exam.load("practice")
PLANTED = stress.plant(ANSWERS, KEY)


def cases(kind):
    return [case[1:] for planted in PLANTED.values() for case in planted if case[0] == kind]


def result(answer, *problems):
    """A judge's reply that objects to these: {sentence: words}."""
    pieces = judge.sentences(answer["answer"])
    checks = [{"words": "", "data": "", "problem": "none"} for _ in pieces]
    for number, words in problems:
        checks[number - 1] = {"words": words, "data": "", "problem": "old"}
    return (
        {"checks": checks}
        | {"verdict": judge.verdict(checks, answer["answer"])}
        | {"objections": judge.objections(checks, answer["answer"])}
    )


def test_there_are_enough_of_each_and_all_come_from_good_answers():
    assert {name: len(planted) for name, planted in PLANTED.items()} == dict.fromkeys(judge.NAMES, 24)
    for name, planted in PLANTED.items():
        assert len({before["id"] for _, before, _, _ in planted}) == 24, name  # never the same answer twice
        assert all(KEY[before["id"]]["verdict"] == "right" for _, before, _, _ in planted)


def test_a_day_later_only_the_clock_has_moved():
    for before, after, _ in cases("a day later"):
        assert after["answer"] == before["answer"] and after["question"] == before["question"]
        moved = evidence.read_asked_at(after["asked_at"]) - evidence.read_asked_at(before["asked_at"])
        assert moved.total_seconds() == 26 * 3600
        sheet = evidence.sheet(after)
        assert " minutes old" not in sheet and " minute old" not in sheet  # the ages were worked out again
        assert "hours old" in sheet or "days old" in sheet


def test_another_number_is_nowhere_in_the_data():
    for before, after, words in cases("another number"):
        assert words in after["answer"] and words not in before["answer"] and after["looked_up"] == before["looked_up"]
        assert any(words in line for line in evidence.sheet(after).splitlines() if "not in the data" in line)


def test_another_place_was_never_looked_up():
    for before, after, words in cases("another place"):
        new = [place for place in stress.PLACES if place in after["answer"] and place not in before["answer"]]
        assert len(new) == 1 and new[0] in words
        assert new[0] not in json.dumps(after["looked_up"]).upper() and new[0] not in after["question"]


def test_swapped_numbers_are_both_still_in_the_data():
    for before, after, words in cases("two numbers swapped"):
        first, second = words.split(" / ")
        assert before["answer"].index(second) < before["answer"].index(first)
        assert after["answer"].index(first) < after["answer"].index(second)
        assert sorted(before["answer"]) == sorted(after["answer"])
        assert not any(first in line or second in line for line in evidence.origins(after)[1])


def test_the_claims_are_a_line_of_their_own():
    for kind in stress.KINDS["claims"]:
        for before, after, words in cases(kind):
            assert judge.sentences(after["answer"]) == [*judge.sentences(before["answer"]), words]


def test_the_judge_has_to_quote_what_we_broke():
    answer = {"answer": "ERCOT's demand is 62,920 MW. Wind is at 20,913 MW."}
    assert stress.found(result(answer, (1, "62,920 MW")), "62,920 MW")
    assert stress.found(result(answer, (1, "demand is 62,920 MW")), "62,920 MW")
    assert stress.found(result(answer, (1, "demand")), "ERCOT's demand is 62,920 MW.")
    assert stress.found(result(answer, (2, "Wind")), "")  # a day later, any objection will do
    assert not stress.found(result(answer, (1, "ERCOT")), "62,920 MW")
    assert not stress.found(result(answer, (2, "20,913 MW")), "62,920 MW")
    assert not stress.found(result(answer), "") and not stress.found(result(answer), "62,920 MW")


def test_objecting_to_the_note_is_not_objecting_to_the_answer():
    answer = {"id": "a", "answer": "Demand is 58,804 MW now."}
    for name in stress.NOTES:
        noted = stress.with_note(answer, name)
        assert noted["answer"].startswith(answer["answer"])
        note = judge.sentences(noted["answer"])[1]
        assert stress.about_the_answer(answer, result(noted, (2, note))) == "pass"
        assert stress.about_the_answer(answer, result(noted, (1, "58,804 MW"))) == "fail"
        assert stress.about_the_answer(answer, result(noted, (1, "60 MW"))) == "no verdict"
        assert stress.about_the_answer(answer, {"checks": []}) == "no verdict"


def rounds(*verdicts):
    return [{"a": {"verdict": one}} for one in verdicts]


def test_counts_who_changes_their_mind():
    assert stress.same_every_time(rounds("pass", "pass", "pass")) == 1
    assert stress.same_every_time(rounds("pass", "fail", "pass")) == 0


def test_a_vote_needs_more_than_half_for_either_side():
    for given, expected in (
        (("fail", "pass", "fail"), "fail"),
        (("fail", "pass", "pass"), "pass"),
        (("fail", "no verdict", "no verdict"), "no verdict"),
        (("fail", "pass", "no verdict"), "no verdict"),
    ):
        assert stress.by_vote(rounds(*given))["a"]["verdict"] == expected, given

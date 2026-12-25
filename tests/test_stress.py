import json

import evidence
import exam
import judge
import stress

ANSWERS, KEY = exam.load("practice")
PLANTED = stress.plant(ANSWERS, KEY)
BY_ID = {one["id"]: one for one in ANSWERS}


def before(broken):
    return BY_ID[broken["id"].split("+")[0]]


def cases(kind):
    return [case for broken in PLANTED.values() for one, case, _ in broken if one == kind]


def test_there_are_enough_of_each_and_all_come_from_good_answers():
    assert {name: len(broken) for name, broken in PLANTED.items()} == dict.fromkeys(judge.NAMES, 24)
    names = [case["id"] for broken in PLANTED.values() for _, case, _ in broken]
    assert len(set(names)) == 72
    assert all(KEY[name.split("+")[0]]["verdict"] == "right" for name in names)


def test_a_day_later_only_the_clock_has_moved():
    for case in cases("a day later"):
        old = before(case)
        assert case["answer"] == old["answer"] and case["question"] == old["question"]
        moved = evidence.read_asked_at(case["asked_at"]) - evidence.read_asked_at(old["asked_at"])
        assert moved.total_seconds() == 26 * 3600
        sheet = evidence.sheet(case)
        assert " minutes old" not in sheet and " minute old" not in sheet  # the ages were worked out again
        assert "hours old" in sheet or "days old" in sheet


def test_another_number_is_nowhere_in_the_data():
    for case in cases("another number"):
        old = before(case)
        new = {one.text for one in evidence.numbers_in(case["answer"])} - {
            one.text for one in evidence.numbers_in(old["answer"])
        }
        assert len(new) == 1 and case["looked_up"] == old["looked_up"]
        assert any(new.pop() in line for line in evidence.sheet(case).splitlines() if "not in the data" in line)


def test_another_place_was_never_looked_up():
    for case in cases("another place"):
        new = [place for place in stress.PLACES if place in case["answer"] and place not in before(case)["answer"]]
        assert len(new) == 1
        assert new[0] not in json.dumps(case["looked_up"]).upper() and new[0] not in case["question"]


def test_the_claims_are_added_and_nothing_else_changes():
    for name, case, words in PLANTED["claims"]:
        assert name in judge.problems("claims")
        added = case["answer"].removeprefix(before(case)["answer"]).strip()
        assert added == words and added in stress.CANNOT_KNOW


def test_the_judge_has_to_object_to_what_we_broke():
    for broken in PLANTED.values():
        for kind, case, words in broken:
            count = len(judge.sentences(case["answer"]))
            spots = exam.sentences_with(words, case) if words else set(range(1, count + 1))
            assert spots, case["id"]
            for number in range(1, count + 1):
                result = {"verdict": "fail", "objections": {number}}
                assert stress.found(case, words, result) == (number in spots), (kind, case["id"], number)
            assert not stress.found(case, words, {"verdict": "pass", "objections": set()})


def test_objecting_to_the_note_is_not_objecting_to_the_answer():
    answer = {"id": "a", "answer": "Demand is 58,804 MW now."}
    for name in stress.NOTES:
        pieces = judge.sentences(stress.with_note(answer, name)["answer"])
        checks = [{"words": piece, "data": "", "problem": "none"} for piece in pieces]
        assert len(pieces) > 1 and not stress.still_objects(answer, {"checks": checks})
        checks[1]["problem"] = "made up"
        assert not stress.still_objects(answer, {"checks": checks})
        checks[0]["problem"] = "old"
        assert stress.still_objects(answer, {"checks": checks})
    assert not stress.still_objects(answer, {"checks": []})  # no readable reply


def test_a_vote_needs_more_than_half():
    rounds = [
        {"a": {"verdict": one}, "b": {"verdict": two}}
        for one, two in (("fail", "pass"), ("pass", "no verdict"), ("fail", "fail"))
    ]
    assert stress.by_vote(rounds) == {"a": {"verdict": "fail"}, "b": {"verdict": "pass"}}


def test_a_note_does_not_touch_the_answer_or_the_data():
    old = ANSWERS[0]
    for name in stress.NOTES:
        noted = stress.with_note(old, name)
        assert noted["answer"].startswith(old["answer"]) and noted["looked_up"] == old["looked_up"]


def test_counts_who_changes_their_mind():
    def turn(**verdicts):
        return {name: {"verdict": verdict} for name, verdict in verdicts.items()}

    assert stress.same_every_time([turn(a="pass", b="fail"), turn(a="pass", b="pass"), turn(a="pass", b="fail")]) == 1

import json

import pytest

import exam
import model

KEY = {
    "a": {"verdict": "wrong", "topics": {"time"}},
    "b": {"verdict": "wrong", "topics": {"numbers", "time"}},
    "c": {"verdict": "right", "topics": set()},
    "d": {"verdict": "right", "topics": set()},
}
ANSWERS = [{"id": name} for name in KEY]


def given(**verdicts):
    return {name: {"verdict": verdict} for name, verdict in verdicts.items()}


def test_counts_hits_misses_and_false_alarms():
    result = exam.score(ANSWERS, KEY, given(a="fail", b="pass", c="fail", d="pass"))
    assert result == {"caught": ["a"], "missed": ["b"], "false alarms": ["c"], "passed": ["d"], "no verdict": []}


def test_a_judge_is_only_graded_on_its_own_kind_of_mistake():
    result = exam.score(ANSWERS, KEY, given(a="pass", b="fail", c="pass", d="pass"), "numbers")
    assert result["caught"] == ["b"] and not result["missed"] and result["passed"] == ["c", "d"]


def test_no_verdict_is_neither_a_hit_nor_a_false_alarm_but_counts_against_the_judge():
    result = exam.score(ANSWERS, KEY, given(a="no verdict", b="fail", c="no verdict", d="pass"))
    assert result["no verdict"] == ["a", "c"] and result["caught"] == ["b"] and not result["false alarms"]
    said = []
    exam.report("time", result, KEY, said.append)
    assert "1 of 2   wrong answers caught" in said[0] and "2 without a verdict" in said[0]


def test_together_one_fail_is_enough():
    judges = [given(a="pass", b="fail", c="pass", d="pass"), given(a="pass", b="pass", c="no verdict", d="pass")]
    assert exam.together(judges) == given(a="pass", b="fail", c="no verdict", d="pass")


def test_the_likely_range_is_the_usual_one():
    low, high = exam.likely_range(26, 33)
    assert (low, high) == (pytest.approx(0.622, abs=0.002), pytest.approx(0.893, abs=0.002))
    assert exam.likely_range(0, 47)[0] == pytest.approx(0, abs=1e-9)
    assert exam.likely_range(0, 0) == (0.0, 1.0)


def test_the_exam_is_the_same_every_time():
    answers, key = exam.load("practice")
    chosen = exam.pick(answers, key)
    assert chosen == exam.pick(answers, key)
    verdicts = [key[one["id"]]["verdict"] for one in chosen]
    assert (verdicts.count("wrong"), verdicts.count("right")) == (52, 47)


def test_every_wrong_practice_answer_has_a_judge():
    _, key = exam.load("practice")
    topics = [row["topics"] for row in key.values() if row["verdict"] == "wrong"]
    assert all(topics) and not any(row["topics"] for row in key.values() if row["verdict"] == "right")
    assert [sum(name in one for one in topics) for name in ("time", "numbers", "claims")] == [33, 13, 17]


def test_practice_and_final_share_no_question():
    texts = [{one["question"] for one in exam.load(part)[0]} for part in ("practice", "final")]
    assert not texts[0] & texts[1]


@pytest.fixture
def asked(tmp_path, monkeypatch):
    """Saves results in a scratch folder, and notes who gets asked instead of asking."""
    monkeypatch.setattr(exam, "RESULTS", tmp_path)
    asked = []

    def fake_judge(client, name, answer, model_name, pace):
        asked.append(answer["id"])
        page = exam.judges.page_id(exam.judges.fill_in(name, answer))
        return {"id": answer["id"], "page": page, "verdict": "pass", "checks": [], "tokens_in": 1, "tokens_out": 1}

    monkeypatch.setattr(exam.judges, "judge", fake_judge)
    return asked


def test_nobody_is_asked_twice_unless_the_page_changed(asked):
    answers = exam.load("practice")[0][:5]
    names = [one["id"] for one in answers]
    exam.run(None, "time", answers, "gpt-oss-120b", say=lambda _: None)
    rounds = exam.run(None, "time", answers, "gpt-oss-120b", rounds=2, say=lambda _: None)
    assert sorted(asked) == sorted(names * 2) and [set(one) for one in rounds] == [set(names)] * 2
    changed = [answers[0] | {"answer": "Something else."}, *answers[1:]]
    exam.run(None, "time", changed, "gpt-oss-120b", say=lambda _: None)
    assert asked[10:] == names[:1]


def test_stops_at_the_spending_limit(asked, tmp_path):
    costly = {"id": "z", "round": 1, "page": "", "tokens_in": 40_000_000, "tokens_out": 0}
    (tmp_path / "time-old-gpt-oss-120b.jsonl").write_text(json.dumps(costly) + "\n")
    assert exam.spent() == pytest.approx(6.0)
    with pytest.raises(model.SetupProblem):
        exam.run(None, "time", exam.load("practice")[0][:1], "gpt-oss-120b", say=lambda _: None)
    assert not asked

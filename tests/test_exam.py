import pytest

import exam

KEY = {name: {"verdict": verdict} for name, verdict in {"a": "wrong", "b": "wrong", "c": "right", "d": "right"}.items()}


def scored(**verdicts):
    answers = [{"id": name} for name in KEY]
    return exam.score(answers, KEY, {name: {"verdict": verdict} for name, verdict in verdicts.items()})


def test_counts_hits_misses_and_false_alarms():
    result = scored(a="fail", b="pass", c="fail", d="pass")
    assert result == {"caught": ["a"], "missed": ["b"], "false alarms": ["c"], "passed": ["d"], "no verdict": []}


def test_no_verdict_is_neither_a_hit_nor_a_false_alarm():
    result = scored(a="no verdict", b="fail", c="no verdict", d="pass")
    assert result["no verdict"] == ["a", "c"] and result["caught"] == ["b"] and not result["false alarms"]


def test_the_report_counts_a_missing_verdict_against_the_judge():
    lines = []
    exam.report(scored(a="no verdict", b="fail", c="pass", d="pass"), KEY, lines.append)
    assert lines[0].startswith("Caught:       1 of 2 wrong answers (50%")
    assert lines[2].split() == ["No", "verdict:", "1"]


def test_the_likely_range_is_the_usual_one():
    low, high = exam.likely_range(26, 33)  # checked against a published Wilson calculator's formula
    assert (low, high) == (pytest.approx(0.622, abs=0.002), pytest.approx(0.893, abs=0.002))
    assert exam.likely_range(0, 47)[0] == pytest.approx(0, abs=1e-9)
    assert exam.likely_range(0, 0) == (0.0, 1.0)


def test_the_exam_is_the_same_every_time():
    answers, key = exam.load("practice")
    chosen = exam.pick(answers, key, "time")
    assert chosen == exam.pick(answers, key, "time")
    verdicts = [key[one["id"]]["verdict"] for one in chosen]
    assert (verdicts.count("wrong"), verdicts.count("right")) == (33, 47)


def test_practice_and_final_share_no_question():
    texts = [{one["question"] for one in exam.load(part)[0]} for part in ("practice", "final")]
    assert not texts[0] & texts[1]


def test_answers_are_not_asked_twice(tmp_path, monkeypatch):
    monkeypatch.setattr(exam, "RESULTS", tmp_path)
    asked = []

    def fake_judge(client, name, answer, model_name, data, pace):
        asked.append(answer["id"])
        page = exam.judges.page_id(exam.judges.fill_in(name, answer, data))
        return {"id": answer["id"], "page": page, "verdict": "pass"}

    monkeypatch.setattr(exam.judges, "judge", fake_judge)
    answers = exam.load("practice")[0][:5]
    exam.run(None, "time", answers, "sheet", "gpt-oss-120b", say=lambda _: None)
    exam.run(None, "time", answers, "sheet", "gpt-oss-120b", say=lambda _: None)
    assert sorted(asked) == sorted(one["id"] for one in answers)

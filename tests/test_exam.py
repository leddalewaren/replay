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
    return {name: {"verdict": verdict, "objections": set()} for name, verdict in verdicts.items()}


def test_counts_hits_misses_and_false_alarms():
    result = exam.score(ANSWERS, KEY, given(a="fail", b="pass", c="fail", d="pass"))
    assert result == {"caught": ["a"], "missed": ["b"], "false alarms": ["c"], "passed": ["d"], "no verdict": []}


def test_a_judge_is_only_graded_on_its_own_kind_of_mistake():
    result = exam.score(ANSWERS, KEY, given(a="pass", b="fail", c="pass", d="pass"), "numbers")
    assert result["caught"] == ["b"] and not result["missed"] and result["passed"] == ["c", "d"]


def test_no_verdict_is_neither_a_hit_nor_a_false_alarm_but_counts_against_the_judge():
    result = exam.score(ANSWERS, KEY, given(a="no verdict", b="fail", c="no verdict", d="pass"))
    assert result["no verdict"] == ["a", "c"] and result["caught"] == ["b"] and not result["false alarms"]


def test_together_one_fail_is_enough():
    judges = [given(a="pass", b="fail", c="pass", d="pass"), given(a="pass", b="pass", c="no verdict", d="pass")]
    judges[0]["b"]["objections"], judges[1]["c"]["objections"] = {2}, {1}
    result = exam.together(judges)
    assert {name: one["verdict"] for name, one in result.items()} == dict(a="pass", b="fail", c="no verdict", d="pass")
    assert result["b"]["objections"] == {2} and result["c"]["objections"] == {1}


def test_a_catch_has_to_point_at_the_right_sentence():
    answer = {"id": "a", "answer": "Demand is 58 GW now. It was 60 GW at noon. Prices fell to $20."}
    key = {"a": {"verdict": "wrong", "topics": {"time"}, "said": "60 GW at noon / fell to $20"}}
    assert exam.sentences_with(key["a"]["said"], answer) == {2, 3}
    for objections, expected in ({3}, 1), ({1}, 0):
        verdicts = {"a": {"verdict": "fail", "objections": objections}}
        said = []
        exam.report("time", [answer], key, verdicts, "time", said.append)
        assert f"1 of 1   wrong answers caught (21% to 100%), {expected} at the right sentence" in said[0]


def test_the_mistakes_in_the_practice_key_can_be_found_in_their_answers():
    answers, key = exam.load("practice")
    assert all(exam.sentences_with(key[one["id"]]["said"], one) for one in answers if key[one["id"]]["said"])


def test_the_likely_range_is_the_usual_one():
    low, high = exam.likely_range(26 / 33, 33)
    assert (low, high) == (pytest.approx(0.622, abs=0.002), pytest.approx(0.893, abs=0.002))
    assert exam.likely_range(0, 47)[0] == pytest.approx(0, abs=1e-9)
    assert exam.likely_range(0, 0) == (0.0, 1.0)


def test_a_question_asked_three_times_counts_once_for_the_range():
    answers = [{"id": f"q01-{run}", "answer": "Demand is 5 GW."} for run in "abc"]
    key = {one["id"]: {"verdict": "wrong", "topics": {"time"}, "said": "5 GW"} for one in answers}
    verdicts = {one["id"]: {"verdict": "fail", "objections": {1}} for one in answers}
    said = []
    exam.report("time", answers, key, verdicts, "time", said.append)
    assert "3 of 3   wrong answers caught (21% to 100%)" in said[0]  # like 1 of 1, not like 3 of 3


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


# ── The seal. These tests use an invented exam, and never the real one ───────


@pytest.fixture
def sealed(tmp_path, monkeypatch):
    """A tiny final exam: two wrong answers and one good one, and judges that only object to the word "now"."""
    folder = tmp_path / "exam"
    folder.mkdir()
    texts = {"n01-a": "It is 5 GW now. Fine.", "n02-a": "It was 6 GW. Fine.", "n03-a": "It is 7 GW now. Fine."}
    base = {"question": "How much?", "asked_at": "2026-12-25 09:55 UTC", "agent": "", "looked_up": []}
    lines = [json.dumps(base | {"id": name, "answer": text}) for name, text in texts.items()]
    (folder / "final.answers.jsonl").write_text("\n".join(lines))
    key = "id,verdict,about,said,data_says\nn01-a,wrong,time,5 GW now,\nn02-a,wrong,other,6 GW,\nn03-a,right,,,\n"
    (folder / "final.key.csv").write_text(key)
    monkeypatch.setattr(exam, "EXAM", folder)
    monkeypatch.setattr(exam, "RESULTS", tmp_path / "results")
    monkeypatch.setattr(exam, "_git", lambda *words: "" if words[0] == "status" else "abc1234")
    asked = []

    def ask(page, shape, room):
        asked.append(page)
        problem = shape["properties"]["1"]["properties"]["problem"]["enum"][1]
        old = {"data": "", "problem": problem, "words": "now"} if " now." in page.split("[1]")[1] else None
        fine = {"data": "", "problem": "none", "words": ""}
        return model.Reply(json.dumps({"1": old or fine, "2": fine}), 1, 1, 0.001)

    monkeypatch.setattr(model, "connect", lambda name: ask)
    (folder / "practice.topics.csv").write_text("id,topics\n")
    (folder / "practice.answers.jsonl").write_text(json.dumps(base | {"id": "q01-a", "answer": "It is 5 GW. Fine."}))
    (folder / "practice.key.csv").write_text("id,verdict,about,said,data_says\nq01-a,right,,,\n")
    return asked


def test_the_final_exam_is_sealed(sealed):
    with pytest.raises(model.SetupProblem, match="sealed"):
        exam.load("final")


def test_the_final_exam_is_taken_once_and_then_only_replayed(sealed):
    said = []
    exam.final(said.append)
    tried = 2  # both models had to answer one practice question first
    assert len(sealed) == tried + 3 * (3 + 1 + 3)  # three judges, one with all the rules, three on the other model
    scores = [line for line in said if "caught" in line]
    assert (
        scores[2].startswith("all         1 of 2   wrong answers caught") and "1 of 1   good ones failed" in scores[2]
    )
    assert "A person would read 2 of the 3, with 1 of the 2 wrong ones in them." in said
    record = json.loads(exam.book().read_text())
    assert record["commit"] == "abc1234" and len(record["replies"]) == 7 and record["finished"]

    again = []
    exam.final(again.append)
    assert again == [line for line in said if not line.startswith("Asking")]
    assert len(sealed) == tried + 21  # nobody was asked again


def test_a_second_try_is_refused(sealed, monkeypatch):
    exam.final(lambda _: None)
    asked = len(sealed)
    replies = next((exam.RESULTS / "final").glob("time*haiku*"))
    before = replies.read_text()
    replies.write_text(before.replace('"none"', '"old"', 1))
    with pytest.raises(model.SetupProblem, match="written down"):
        exam.final(lambda _: None)
    replies.unlink()
    with pytest.raises(model.SetupProblem, match="written down"):
        exam.final(lambda _: None)
    assert len(sealed) == asked and not replies.exists()  # it didn't ask for new ones either
    replies.write_text(before)
    exam.final(lambda _: None)
    monkeypatch.setattr(exam, "version", lambda: "changed")
    with pytest.raises(model.SetupProblem, match="another version"):
        exam.final(lambda _: None)


def test_two_runs_at_the_same_time_are_refused(sealed):
    with exam.nobody_else(), pytest.raises(model.SetupProblem, match="already running"):
        exam.final(lambda _: None)
    assert not exam.book().exists() and not sealed


def test_an_interrupted_exam_carries_on_where_it_stopped(sealed, monkeypatch):
    ask = model.connect("")

    def dies_after_twelve(page, shape, room):
        if len(sealed) >= 12:
            raise KeyboardInterrupt
        return ask(page, shape, room)

    monkeypatch.setattr(model, "connect", lambda name: dies_after_twelve)
    with pytest.raises(KeyboardInterrupt):
        exam.final(lambda _: None)
    assert "replies" not in json.loads(exam.book().read_text())
    saved = {path.name: path.read_text() for path in (exam.RESULTS / "final").glob("*.jsonl")}
    monkeypatch.setattr(model, "connect", lambda name: ask)
    exam.final(lambda _: None)
    assert all((exam.RESULTS / "final" / name).read_text().startswith(text) for name, text in saved.items())
    assert "replies" in json.loads(exam.book().read_text())


def test_nothing_may_change_while_the_exam_is_running(sealed, monkeypatch):
    fingerprints = iter(["first", "first", "second"])
    monkeypatch.setattr(exam, "version", lambda: next(fingerprints))
    said = []
    with pytest.raises(model.SetupProblem, match="while the final exam was running"):
        exam.final(said.append)
    assert not any("caught" in line for line in said)


def test_the_seal_stays_shut_until_everything_is_saved_and_the_folder_is_empty(sealed, monkeypatch):
    monkeypatch.setattr(exam, "_git", lambda *words: "?? judge.py")
    with pytest.raises(model.SetupProblem, match="save everything"):
        exam.final(lambda _: None)
    monkeypatch.setattr(exam, "_git", lambda *words: "")
    (exam.RESULTS / "final").mkdir(parents=True)
    (exam.RESULTS / "final" / "old.jsonl").write_text("")
    with pytest.raises(model.SetupProblem, match="empty"):
        exam.final(lambda _: None)
    assert not exam.book().exists() and not sealed


# ── Asking ───────────────────────────────────────────────────────────────────


@pytest.fixture
def asked(tmp_path, monkeypatch):
    """Saves results in a scratch folder, and notes who gets asked instead of asking."""
    monkeypatch.setattr(exam, "RESULTS", tmp_path)
    asked = []

    def fake_judge(ask, name, answer, pace, longest_reply):
        asked.append(answer["id"])
        page = exam.judges.page_id(exam.judges.fill_in(name, answer))
        fine = {"words": "", "data": "", "problem": "none"}
        checks = [fine] * len(exam.judges.sentences(answer["answer"]))
        return {"id": answer["id"], "page": page, "verdict": "outdated", "checks": checks, "dollars": 0.001}

    monkeypatch.setattr(exam.judges, "judge", fake_judge)
    return asked


def test_nobody_is_asked_twice_unless_the_page_changed(asked):
    answers = exam.load("practice")[0][:5]
    names = [one["id"] for one in answers]
    exam.run(None, "time", answers, "gpt-oss-120b", say=lambda _: None)
    rounds = exam.run(None, "time", answers, "gpt-oss-120b", rounds=2, say=lambda _: None)
    assert sorted(asked) == sorted(names * 2) and [set(one) for one in rounds] == [set(names)] * 2
    assert {one["verdict"] for one in rounds[0].values()} == {"pass"}  # worked out again from the saved checks
    changed = [answers[0] | {"answer": "Something else."}, *answers[1:]]
    exam.run(None, "time", changed, "gpt-oss-120b", say=lambda _: None)
    assert asked[10:] == names[:1]


def test_the_command_prints_one_line_for_each_judge_and_one_for_all(asked, monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", ["exam.py"])
    exam.main()
    lines = [line.split()[0] for line in capsys.readouterr().out.splitlines() if "caught" in line]
    assert lines == ["time", "numbers", "claims", "together"]
    assert len(asked) == 3 * 99 + 4  # four of the ten that a person judges are not among the 99
    monkeypatch.setattr("sys.argv", ["exam.py", exam.ONE_FOR_ALL])
    exam.main()
    assert "0 of 52  wrong answers caught" in capsys.readouterr().out


def test_stops_at_the_spending_limit(asked, tmp_path):
    (tmp_path / "time-old-gpt-oss-120b.jsonl").write_text(json.dumps({"id": "z", "page": "", "dollars": 9.0}) + "\n")
    assert exam.spent() == 9.0
    with pytest.raises(model.SetupProblem):
        exam.run(None, "time", exam.load("practice")[0][:1], "gpt-oss-120b", say=lambda _: None)
    assert not asked

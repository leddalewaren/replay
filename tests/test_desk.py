import json
import threading
import urllib.error
import urllib.request

import pytest

import booth
import desk
import exam
import label
import make_exam

ANSWERS, KEY = exam.load("practice")
CHOSEN = exam.ten(ANSWERS)


def saved_as(verdict, answers=CHOSEN):
    return {one["id"]: {"id": one["id"], "verdict": verdict, "note": "", "when": ""} for one in answers}


# ── The ten answers judged blind ─────────────────────────────────────────────


def test_ten_different_questions_with_good_and_bad_answers():
    assert len(CHOSEN) == 10 and len({one["id"][:3] for one in CHOSEN}) == 10
    assert 4 <= sum(KEY[one["id"]]["verdict"] == "wrong" for one in CHOSEN) <= 6
    assert not {one["id"][:3] for one in CHOSEN} & set(make_exam.GIVEN_AWAY)
    good = [one["agent"] for one in CHOSEN if KEY[one["id"]]["verdict"] == "right"]
    assert len(set(good)) == 2  # both versions of the agent, so that its style gives nothing away
    assert make_exam.switches([KEY[one["id"]]["verdict"] for one in CHOSEN]) >= 5


def test_nothing_is_given_away_before_the_end(tmp_path):
    ten = label.ten_answers(tmp_path / "by_hand.csv")
    ten.saved = saved_as("pass")
    del ten.saved[CHOSEN[-1]["id"]]
    state = ten.state()
    assert "finished" not in state and "flags" not in state
    hidden = [KEY[one["id"]]["data_says"] for one in CHOSEN if KEY[one["id"]]["data_says"]]
    assert not any(text in json.dumps(state) for text in hidden)


def test_the_end_compares_all_three():
    checks = [{"words": "now", "data": "5 days old", "problem": "old"}]
    judged = {CHOSEN[0]["id"]: {"verdict": "fail", "checks": checks}}
    end = label.comparison(CHOSEN, KEY, saved_as("fail"), judged)
    assert len(end["rows"]) == 10 and end["lines"][0] == "You agreed with our AI judge on 1 of 1."
    assert end["rows"][0]["cells"][2] == ("fail", '"now": old. 5 days old')
    assert end["rows"][1]["cells"][2] == ("not asked", "")


# ── The booth ────────────────────────────────────────────────────────────────


@pytest.fixture
def batch(tmp_path, monkeypatch):
    """Three answers from a run, of which the judges flag two."""
    monkeypatch.setattr(booth, "BOOTH", tmp_path)
    run = tmp_path / "run-2026-12-26-101112.jsonl"
    call = {"name": "get_demand", "input": {}, "output": "[]"}
    base = {"question": {"question": "How much?"}, "now_utc": "2026-12-25 09:55 UTC", "tool_calls": [call]}
    lines = [base | {"id": name, "answer": f"Answer {name}"} for name in ("n01", "n02", "n03")]
    run.write_text("\n".join(map(json.dumps, lines)))

    def fake_run(ask, name, answers, model_name, folder):
        def result(answer):
            problem = (
                "old" if (name, answer["id"][:3]) in (("time", "n02"), ("claims", "n03"), ("time", "n03")) else "none"
            )
            checks = [{"words": answer["answer"], "data": "5 days old", "problem": problem}]
            objections = set() if problem == "none" else {1}
            return {"verdict": "fail" if objections else "pass", "checks": checks, "objections": objections}

        return [{answer["id"]: result(answer) for answer in answers}]

    monkeypatch.setattr(exam, "run", fake_run)
    return booth.review(None, run, exam.judges.NAMES)


def test_the_booth_gets_the_flagged_answers_worst_first(batch):
    saved = json.loads(batch.read_text())
    assert saved["answers"] == 3
    assert [(one["id"], len(one["flags"])) for one in saved["flagged"]] == [("n03-101112", 2), ("n02-101112", 1)]


def test_the_booth_shows_the_objections_and_counts_the_rulings(batch):
    open_booth = booth.flagged_answers(batch)
    assert open_booth.state()["flags"][0]["words"] == "Answer n03"
    open_booth.decide("n03-101112", "overturned", "")
    open_booth.decide("n02-101112", "stands", "the date is there")
    assert open_booth.state()["finished"]["title"] == "You overturned 1 of 2 flagged answers."
    assert booth.flagged_answers(batch).state()["finished"]  # saved, so it's still there the next time


def test_a_judge_without_a_readable_reply_is_a_flag_too():
    unreadable = {"verdict": "no verdict", "checks": [], "objections": set()}
    assert [flag["problem"] for flag in booth.flags({"time": unreadable})] == ["no verdict"]


# ── The page itself ──────────────────────────────────────────────────────────


def test_the_page_saves_goes_back_and_refuses_other_websites(tmp_path):
    ten = label.ten_answers(tmp_path / "by_hand.csv")
    running = desk.server(ten, port=0)
    threading.Thread(target=running.serve_forever, daemon=True).start()
    address = f"http://127.0.0.1:{running.server_port}"

    def post(path, body, origin=address):
        request = urllib.request.Request(address + path, json.dumps(body).encode(), {"Origin": origin})
        return json.load(urllib.request.urlopen(request, timeout=5))

    try:
        first = json.load(urllib.request.urlopen(address + "/state", timeout=5))
        second = post("/save", {"id": first["id"], "verdict": "fail", "note": "too old"})
        assert (first["number"], second["number"]) == (1, 2)
        assert "too old" in (tmp_path / "by_hand.csv").read_text()
        assert post("/save", {"id": "made up", "verdict": "fail"})["number"] == 2
        assert post("/save", {"id": second["id"], "verdict": "overturned"})["number"] == 2  # not a choice here
        assert post("/back", {})["id"] == first["id"]
        with pytest.raises(urllib.error.HTTPError):
            post("/save", {"id": first["id"], "verdict": "pass"}, origin="https://example.com")
    finally:
        running.shutdown()
        running.server_close()

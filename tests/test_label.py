import json
import threading
import urllib.error
import urllib.request

import pytest

import exam
import label
import make_exam

ANSWERS, KEY = exam.load("practice")
CHOSEN = exam.ten(ANSWERS)


def all_saved(verdict="pass"):
    return {one["id"]: {"id": one["id"], "verdict": verdict, "note": "", "when": ""} for one in CHOSEN}


def test_ten_different_questions_with_good_and_bad_answers():
    assert len(CHOSEN) == 10 and len({one["id"][:3] for one in CHOSEN}) == 10
    assert 4 <= sum(KEY[one["id"]]["verdict"] == "wrong" for one in CHOSEN) <= 6
    assert not {one["id"][:3] for one in CHOSEN} & set(make_exam.GIVEN_AWAY)
    good = [one["agent"] for one in CHOSEN if KEY[one["id"]]["verdict"] == "right"]
    assert len(set(good)) == 2  # both versions of the agent, so that its style gives nothing away
    assert make_exam.switches([KEY[one["id"]]["verdict"] for one in CHOSEN]) >= 5


def test_nothing_is_given_away_before_the_end():
    saved = all_saved()
    del saved[CHOSEN[-1]["id"]]
    shown = json.dumps(label.state(CHOSEN, KEY, saved, judged={}))
    for word in ("readers", "judge", "verdict"):
        assert f'"{word}' not in shown


def test_the_end_compares_all_three():
    checks = [{"words": "now", "data": "5 days old", "problem": "old"}]
    judged = {CHOSEN[0]["id"]: {"verdict": "fail", "checks": checks}}
    rows = label.state(CHOSEN, KEY, all_saved(), judged)["finished"]
    assert len(rows) == 10 and rows[0]["judge"] == "fail" and rows[1]["judge"] == "not asked"
    assert rows[0]["judge_said"] == '"now": old. 5 days old'


def test_the_page_saves_goes_back_and_refuses_other_websites(tmp_path, monkeypatch):
    monkeypatch.setattr(label, "SAVED", tmp_path / "by_hand.csv")
    monkeypatch.setattr(label, "PORT", 0)
    monkeypatch.setattr(label, "read_saved", lambda: {})
    monkeypatch.setattr(label.save, "__defaults__", (tmp_path / "by_hand.csv",))
    server = label.serve()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    address = f"http://127.0.0.1:{server.server_port}"

    def post(path, body, origin=label.ADDRESS):
        request = urllib.request.Request(address + path, json.dumps(body).encode(), {"Origin": origin})
        return json.load(urllib.request.urlopen(request, timeout=5))

    try:
        first = json.load(urllib.request.urlopen(address + "/state", timeout=5))
        second = post("/save", {"id": first["id"], "verdict": "fail", "note": "too old"})
        assert (first["number"], second["number"]) == (1, 2)
        assert "too old" in (tmp_path / "by_hand.csv").read_text()
        assert post("/save", {"id": "made up", "verdict": "fail"})["number"] == 2
        assert post("/back", {})["id"] == first["id"]
        with pytest.raises(urllib.error.HTTPError):
            post("/save", {"id": first["id"], "verdict": "pass"}, origin="https://example.com")
    finally:
        server.shutdown()
        server.server_close()

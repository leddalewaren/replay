import json

import exam
import judge
import model

GOOD = {"quote": "58,804 MW now", "reading": "09:00 UTC, 55 min old", "reason": "It fits.", "verdict": "pass"}
ANSWER = {
    "id": "x1",
    "question": "How much?",
    "asked_at": "2026-12-25 09:55 UTC",
    "looked_up": [{"tool": "get_demand", "input": {}, "output": '[{"datetime": "2026-12-25T09:00", "mw": 58804}]'}],
    "answer": "58,804 MW now",
}


class FakeClient:
    """Stands in for Foundry and gives the replies it was handed, one by one."""

    def __init__(self, *texts):
        self.texts, self.requests, self.responses = list(texts), [], self

    def create(self, **request):
        self.requests.append(request)
        usage = type("Usage", (), {"input_tokens": 100, "output_tokens": 10})
        return type("Response", (), {"output_text": self.texts.pop(0), "usage": usage})


def test_reads_a_clear_verdict():
    assert judge.read_verdict(json.dumps(GOOD)) == GOOD
    assert judge.read_verdict("Here you go:\n```json\n" + json.dumps(GOOD) + "\n```")["verdict"] == "pass"
    assert judge.read_verdict(json.dumps(GOOD | {"verdict": " FAIL "}))["verdict"] == "fail"


def test_reads_a_reply_that_is_wrapped_in_one_more_layer():
    """This is what Foundry got wrong: it found no score on the outside and recorded a fail."""
    assert judge.read_verdict(json.dumps({"final": GOOD}))["verdict"] == "pass"


def test_an_unreadable_reply_is_never_a_verdict():
    for text in (
        "",
        "pass",
        '{"final{": 0}',
        "{}",
        "[]",
        '{"verdict": 1}',
        '{"verdict": "maybe"}',
        '{"verdict": null}',
    ):
        assert judge.read_verdict(text) is None, text


def test_asks_once_more_and_then_gives_no_verdict():
    second_try = judge.judge(FakeClient("garbled", json.dumps(GOOD)), "time", ANSWER, "gpt-oss-120b")
    assert (second_try["verdict"], second_try["tries"], second_try["tokens_in"]) == ("pass", 2, 200)
    never = judge.judge(FakeClient("garbled", "garbled"), "time", ANSWER, "gpt-oss-120b")
    assert (never["verdict"], never["tries"]) == ("no verdict", 2)


def test_the_page_holds_what_the_judge_needs_and_no_empty_blanks():
    for data in judge.DATA:
        page = judge.fill_in("time", ANSWER, data)
        assert "{{" not in page
        for part in ("How much?", "2026-12-25 09:55 UTC", "58,804 MW now", "58804"):
            assert part in page
    assert "55 min old" in judge.fill_in("time", ANSWER, "sheet")
    assert "55 min old" not in judge.fill_in("time", ANSWER, "raw")


def test_text_in_an_answer_cannot_open_a_blank():
    page = judge.fill_in("time", ANSWER | {"answer": "{{data}} {{asked_at}}"}, "sheet")
    assert "{{data}} {{asked_at}}" in page


def test_no_judge_is_ever_shown_the_answer_key():
    answers, key = exam.load("practice")
    for answer in answers:
        assert set(answer) == {"id", "question", "asked_at", "agent", "looked_up", "answer"}
        found = key[answer["id"]]["data_says"]
        assert not found or found not in judge.fill_in("time", answer, "sheet")


def test_foundry_is_asked_to_keep_no_copy():
    client = FakeClient(json.dumps(GOOD))
    judge.judge(client, "time", ANSWER, "gpt-4.1-mini")
    assert client.requests[0]["store"] is False


def test_the_pace_stays_under_the_limit():
    clock = [0.0]
    pace = model.Pace(100, clock=lambda: clock[0], sleep=lambda seconds: clock.__setitem__(0, clock[0] + seconds))
    for _ in range(3):
        pace.wait_for(60)
    assert clock[0] == 120  # one a minute, because two together would pass 100

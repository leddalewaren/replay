import json

import exam
import judge
import model

ANSWER = {
    "id": "x1",
    "question": "How much?",
    "asked_at": "2026-12-25 09:55 UTC",
    "looked_up": [{"tool": "get_demand", "input": {}, "output": '[{"datetime": "2026-12-25T09:00", "mw": 58804}]'}],
    "answer": "**Demand** is 58,804 MW now, the “latest” reading.",
}


def check(problem="none", words="58,804 MW now"):
    return {"words": words, "data": "09:00 UTC, 55 min old", "problem": problem}


def reply(*checks):
    return json.dumps({"checks": list(checks)})


class FakeClient:
    """Stands in for Foundry and gives the replies it was handed, one by one."""

    def __init__(self, *texts):
        self.texts, self.requests, self.responses = list(texts), [], self

    def create(self, **request):
        self.requests.append(request)
        usage = type("Usage", (), {"input_tokens": 100, "output_tokens": 10})
        return type("Response", (), {"output_text": self.texts.pop(0), "usage": usage})


def ask(*texts):
    return judge.judge(FakeClient(*texts), "time", ANSWER, "gpt-oss-120b")


def test_every_page_names_its_problems():
    for name in judge.NAMES:
        assert len(judge.problems(name)) == 3
        allowed = judge.shape(name)["properties"]["checks"]["items"]["properties"]["problem"]["enum"]
        assert allowed == ["none", *judge.problems(name)]


def test_one_problem_among_many_good_checks_is_a_fail():
    assert ask(reply(check(), check("old"), check()))["verdict"] == "fail"
    assert ask(reply(check(), check()))["verdict"] == "pass"
    assert ask(reply())["verdict"] == "pass"  # nothing in the answer to check


def test_a_reply_wrapped_in_one_more_layer_can_be_read():
    """This is what Foundry got wrong: it found no score on the outside and recorded a fail."""
    assert ask(json.dumps({"final": {"checks": [check()]}}))["verdict"] == "pass"


def test_an_unreadable_reply_is_never_a_verdict():
    for text in ("", "fail", '{"final{": 0}', "{}", "[]", '{"checks": 1}', '{"checks": ["old"]}', reply(check("bad"))):
        assert judge.read_checks(text, judge.problems("time")) is None, text
    result = ask("garbled", "garbled")
    assert (result["verdict"], result["tries"], result["tokens_in"]) == ("no verdict", 2, 200)
    assert ask("garbled", reply(check()))["verdict"] == "pass"


def test_a_judge_cannot_fail_an_answer_for_words_it_does_not_say():
    assert ask(reply(check("old", "demand is 90,000 MW")))["verdict"] == "no verdict"
    assert ask(reply(check("old", "demand is 90,000 MW"), check("old")))["verdict"] == "fail"


def test_quotes_may_differ_in_looks_only():
    for words in (
        "Demand is 58,804 MW now",
        'the "latest" reading.',
        "Demand is … the latest reading",
        "58,804\u202fMW",
    ):
        assert judge.is_said(words, ANSWER["answer"]), words
    for words in ("", "...", "58,805 MW", "Demand … rising"):
        assert not judge.is_said(words, ANSWER["answer"]), words


def test_the_reasons_are_the_judges_own_words():
    result = ask(reply(check(), check("old")))
    assert judge.reasons(result) == ['"58,804 MW now": old. 09:00 UTC, 55 min old']


def test_the_page_holds_the_rules_and_the_case():
    page = judge.fill_in("time", ANSWER)
    for part in ("You check one thing", "How much?", "2026-12-25 09:55 UTC", "58,804 MW now", "55 min old"):
        assert part in page


def test_an_answer_cannot_smuggle_in_a_blank():
    page = judge.fill_in("time", ANSWER | {"answer": "{data} {question}"})
    assert "{data} {question}" in page


def test_no_judge_is_ever_shown_the_answer_key():
    answers, key = exam.load("practice")
    for answer in answers:
        assert set(answer) == {"id", "question", "asked_at", "agent", "looked_up", "answer"}
        found = key[answer["id"]]["data_says"]
        assert not found or found not in judge.fill_in("numbers", answer)


def test_foundry_is_asked_to_keep_no_copy():
    client = FakeClient(reply())
    judge.judge(client, "time", ANSWER, "gpt-4.1-mini")
    assert client.requests[0]["store"] is False


def test_the_pace_stays_under_the_limit():
    clock = [0.0]
    pace = model.Pace(100, clock=lambda: clock[0], sleep=lambda seconds: clock.__setitem__(0, clock[0] + seconds))
    for _ in range(3):
        pace.wait_for(60)
    assert clock[0] == 120  # one a minute, because two together would pass 100

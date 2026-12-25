import json

import exam
import judge
import model

ANSWER = {
    "id": "x1",
    "question": "How much?",
    "asked_at": "2026-12-25 09:55 UTC",
    "looked_up": [{"tool": "get_demand", "input": {}, "output": '[{"datetime": "2026-12-25T09:00", "mw": 58804}]'}],
    "answer": "**Demand** is 58,804 MW now, the “latest” reading. The U.S. grid is fine.",
}


def check(problem="none", words="58,804 MW now"):
    return {"words": words, "data": "09:00 UTC, 55 min old", "problem": problem}


def reply(*checks):
    return json.dumps({str(n): one for n, one in enumerate(checks, start=1)})


def ask(*texts):
    """One judge, with a model that gives these replies one after the other."""
    replies = iter(texts)
    return judge.judge(lambda page, shape, room: model.Reply(next(replies), 100, 10, 0.001), "time", ANSWER)


def test_cuts_an_answer_into_sentences():
    text = (
        "The U.S. grid is up 2.5% vs. Monday. In N.Y.C. it's calm!\n\n1. **PJM**: 90 GW.\n2. SPP is next. Ask me more?"
    )
    assert judge.sentences(text) == [
        "The U.S. grid is up 2.5% vs. Monday.",
        "In N.Y.C. it's calm!",
        "1. **PJM**: 90 GW.",
        "2. SPP is next.",
        "Ask me more?",
    ]


def test_nothing_is_lost_when_an_answer_is_cut():
    for answer in exam.load("practice")[0]:
        assert "".join("".join(judge.sentences(answer["answer"])).split()) == "".join(answer["answer"].split())


def test_the_form_has_a_required_box_for_every_sentence():
    for name in judge.NAMES:
        form = judge.shape(name, 3)
        assert form["required"] == list(form["properties"]) == ["1", "2", "3"]
        assert form["properties"]["2"]["properties"]["problem"]["enum"] == ["none", *judge.problems(name)]
        assert len(judge.problems(name)) == 3


def test_one_problem_among_good_sentences_is_a_fail():
    assert ask(reply(check(), check("old")))["verdict"] == "fail"
    assert ask(reply(check(), check()))["verdict"] == "pass"


def test_a_judge_that_skips_a_sentence_has_to_try_again():
    result = ask(reply(check()), reply(check(), check()))
    assert (result["verdict"], result["tries"]) == ("pass", 2)
    assert ask(reply(check()), reply(check()))["verdict"] == "no verdict"


def test_a_reply_wrapped_in_one_more_layer_can_be_read():
    """This is what Foundry got wrong: it found no score on the outside and recorded a fail."""
    assert ask(json.dumps({"final": json.loads(reply(check(), check()))}))["verdict"] == "pass"
    only_one = {"final": {"1": check()}}
    assert judge.read_checks(json.dumps(only_one), judge.problems("time"), 1) == [check()]


def test_an_unreadable_reply_is_never_a_verdict():
    broken = ("", "fail", '{"final{": 0}', "{}", "[]", '{"1": 1, "2": 2}', reply(check("bad"), check()))
    for text in broken:
        assert judge.read_checks(text, judge.problems("time"), 2) is None, text
    result = ask("garbled", "garbled")
    assert (result["verdict"], result["tries"], result["tokens_in"], result["dollars"]) == ("no verdict", 2, 200, 0.002)


def test_a_judge_cannot_fail_an_answer_for_words_it_does_not_say():
    made_up = check("old", "demand is 90,000 MW")
    assert ask(reply(made_up, check()))["verdict"] == "no verdict"
    assert ask(reply(made_up, check("old")))["verdict"] == "fail"


def test_quotes_may_differ_in_looks_only():
    for words in ("Demand is 58,804 MW", 'the "latest" reading.', "Demand is … the latest reading", "58,804\u202fMW"):
        assert judge.is_said(words, ANSWER["answer"]), words
    for words in ("", "...", "58,805 MW", "Demand … rising"):
        assert not judge.is_said(words, ANSWER["answer"]), words


def test_small_slips_in_a_long_quote_are_fine_but_never_in_a_number():
    text = "Demand rose in Xcel CO (52%), while regions like PJM have lower shares around 14% now, at 6 to 8 PM."
    for words in ("Xcel CO (52%), and regions like PJM have lower shares around 14%", "around 14%; 6 to 8 PM"):
        assert judge.is_said(words, text), words
    for words in ("Xcel CO (53%), and regions like PJM have lower shares around 14%", "shares and PJM are lower"):
        assert not judge.is_said(words, text), words


def test_the_reasons_are_the_judges_own_words():
    result = ask(reply(check(), check("old")))
    assert judge.reasons(result) == ['"58,804 MW now": old. 09:00 UTC, 55 min old']


def test_the_page_holds_the_rules_and_the_case():
    page = judge.fill_in("time", ANSWER)
    for part in (
        "You check one thing",
        "How much?",
        "2026-12-25 09:55 UTC",
        "58,804 MW now",
        "55 min old",
        "[2] The U.S.",
    ):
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

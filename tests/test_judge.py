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
FIRST, SECOND = "58,804 MW now", "The U.S. grid"


def check(problem="none", words=FIRST):
    return {"words": words, "data": "09:00 UTC, 55 min old", "problem": problem}


def reply(*checks):
    return json.dumps({str(n): one for n, one in enumerate(checks, start=1)})


def ask(*texts):
    """One judge, with a model that gives these replies one after the other."""
    replies = iter(texts)
    return judge.judge(lambda page, shape, room: model.Reply(next(replies), 100, 10, 0.001), "time", ANSWER)


def test_cuts_an_answer_into_sentences():
    text = (
        "The U.S. grid is up 2.5% vs. Monday. In N.Y.C. it's calm!\n\n1. **PJM**: 90 GW.\n2. SPP is next. Ask me more? "
        "St. Louis is at 45°F. Chicago isn't."
    )
    assert judge.sentences(text) == [
        "The U.S. grid is up 2.5% vs. Monday.",
        "In N.Y.C. it's calm!",
        "1. **PJM**: 90 GW.",
        "2. SPP is next.",
        "Ask me more?",
        "St. Louis is at 45°F.",
        "Chicago isn't.",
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
    assert ask(reply(check(), check("old", SECOND)))["verdict"] == "fail"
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
    only_the_problem = json.dumps({"1": {"problem": "none"}, "2": {"problem": "none"}})
    broken = (
        "",
        "fail",
        '{"final{": 0}',
        "{}",
        "[]",
        '{"1": 1, "2": 2}',
        reply(check("bad"), check()),
        only_the_problem,
    )
    for text in broken:
        assert judge.read_checks(text, judge.problems("time"), 2) is None, text
    result = ask("garbled", "garbled")
    assert (result["verdict"], result["tries"], result["tokens_in"], result["dollars"]) == ("no verdict", 2, 200, 0.002)


def test_a_judge_cannot_fail_an_answer_for_words_it_does_not_say():
    made_up = reply(check("old", "demand is 90,000 MW"), check())
    result = ask(made_up, made_up)
    assert (result["verdict"], result["tries"]) == ("no verdict", 2)
    assert ask(made_up, reply(check("old"), check()))["verdict"] == "fail"  # it gets one more try
    assert ask(made_up, "garbled")["checks"]  # what it did say is kept


def test_the_words_have_to_be_in_the_sentence_it_objects_to():
    somewhere_else = reply(check("old", SECOND), check())
    assert ask(somewhere_else, somewhere_else)["verdict"] == "no verdict"
    checks = [check("old", SECOND), check("old", SECOND)]
    assert judge.objections(checks, ANSWER["answer"]) == {2}


def test_quotes_may_differ_in_looks_only():
    text = "**Demand** is 58,804 MW now, the “latest” reading, up from 2.5 to 112 MW at -62 or 45 °F, not 15%."
    same = (
        "Demand is 58,804 MW",
        'the "latest" reading',
        "Demand is … the latest",
        "58,804\u202fMW",
        "58804 MW",
        "45°F",
    )
    for words in (*same, "Demand is 58,804 MW; up from", 'Demand is" and "up from'):
        assert judge.is_said(words, text), words
    other = ("", "...", "58,805 MW", "Demand … rising", "12 MW", "5%", "804 MW", "5 to 112 MW", "62 or 45", "is 15%")
    for words in (*other, "up from … Demand is", "Demand was 58,804 MW"):
        assert not judge.is_said(words, text), words
    assert not judge.is_said("62 MW", "Solar (-62 MW)") and not judge.is_said("62 MW", "-62 MW of solar")
    assert judge.is_said("5%", "about 3-5% more")


def test_the_reasons_are_the_judges_own_words():
    result = ask(reply(check("old"), check()))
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

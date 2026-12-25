import json
from datetime import UTC, datetime

import evidence
import exam

ASKED = datetime(2026, 12, 25, 9, 55, tzinfo=UTC)


def one(output, tool="get_lmp", **asked_for):
    return {"asked_at": "2026-12-25 09:55 UTC", "looked_up": [{"tool": tool, "input": asked_for, "output": output}]}


def test_reads_every_way_the_tools_write_a_time():
    two_in_the_morning = datetime(2026, 12, 25, 2, 0, tzinfo=UTC)
    for written in ("2026-12-25T02:00", "2026-12-25T02:00:00Z", 1798164000000, "9:00 PM EST on Dec 24"):
        assert evidence.read_time(written, ASKED) == two_in_the_morning, written
    for not_a_time in ("wind", 58804, None, "2026-12-25", True):
        assert evidence.read_time(not_a_time, ASKED) is None


def test_a_time_without_a_year_gets_the_nearest_one():
    asked = datetime(2027, 1, 1, 3, 0, tzinfo=UTC)
    assert evidence.read_time("9:00 PM EST on Dec 31", asked) == datetime(2027, 1, 1, 2, 0, tzinfo=UTC)


def test_ages_in_words():
    def age(*when):
        return evidence.age(datetime(2026, *when, tzinfo=UTC), ASKED)

    assert age(12, 25, 9, 0) == "55 min old"
    assert age(12, 25, 2, 0) == "7.9 hours old"
    assert age(12, 20, 11, 0) == "5.0 days old"
    assert age(12, 25, 18, 0) == "still 8.1 hours ahead"


def test_the_sheet_puts_the_age_and_the_local_time_next_to_the_number():
    rows = [
        {"datetime": 1798164000000, "node": "N.Y.C.", "lmp": 17.75, "iso": "nyiso"},
        {"datetime": 1798167600000, "node": "WEST", "lmp": 13.47, "iso": "nyiso"},
    ]
    sheet = evidence.sheet(one(json.dumps(rows), iso="nyiso"))
    assert "Dec 25, 02:00 | Dec 24, 9:00 PM Eastern | 7.9 hours old | N.Y.C. | 17.75" in sheet
    assert "iso: nyiso" in sheet.splitlines()[1]  # said once, not on every row


def test_an_age_that_the_tool_gave_is_kept():
    """The agent saw "1 minute old" and said so. A sheet with "0 min old" made the judge fail a good answer."""
    row = {"price": 22.05, "time": "4:55 AM EST on Dec 25", "time_utc": "2026-12-25T09:55:00Z", "age": "1 minute old"}
    sheet = evidence.sheet(one(json.dumps(row)))
    assert "age when asked: 1 minute old" in sheet and "0 min old" not in sheet


def test_a_table_saved_by_column_becomes_rows():
    sheet = evidence.sheet(one('{"iso": {"0": "spp", "1": "pjm"}, "wind": {"0": 5, "1": 6}}', "get_renewable_summary"))
    assert "spp | 5" in sheet and "pjm | 6" in sheet


def test_no_look_up_and_text_that_is_not_data():
    assert evidence.sheet({"asked_at": "2026-12-25 09:55 UTC", "looked_up": []}) == "The assistant looked nothing up."
    assert "service is down" in evidence.sheet(one("service is down"))


def numbers(value, skip=("datetime", "time", "time_utc", "hour_ending", "age", *evidence.DAY_KEYS)):
    if isinstance(value, dict):
        for name, inner in value.items():
            if name not in skip:
                yield from numbers(inner)
    elif isinstance(value, list):
        for inner in value:
            yield from numbers(inner)
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        yield str(value)


def test_no_number_gets_lost_on_the_way_to_the_sheet():
    answers, _ = exam.load("practice")
    checked = 0
    for answer in answers:
        sheet = evidence.sheet(answer)
        for look_up in answer["looked_up"]:
            try:
                data = json.loads(look_up["output"])
            except ValueError:
                continue
            for number in numbers(data):
                assert number in sheet, (answer["id"], number)
                checked += 1
    assert checked > 10_000

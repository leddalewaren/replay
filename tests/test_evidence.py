import json
from datetime import UTC, datetime

import evidence
import exam

ASKED = datetime(2026, 12, 25, 9, 55, tzinfo=UTC)


def one(data, answer="", tool="get_lmp", **asked_for):
    output = data if isinstance(data, str) else json.dumps(data)
    look_up = {"tool": tool, "input": asked_for, "output": output}
    return {"asked_at": "2026-12-25 09:55 UTC", "question": "", "looked_up": [look_up], "answer": answer}


def test_reads_every_way_the_tools_write_a_time():
    two_in_the_morning = datetime(2026, 12, 25, 2, 0, tzinfo=UTC)
    for written in ("2026-12-25T02:00", "2026-12-25T02:00:00Z", 1798164000000, "9:00 PM EST on Dec 24"):
        assert evidence.read_time(written, ASKED) == two_in_the_morning, written
    for not_a_time in ("wind", 58804, None, "2026-12-25", True):
        assert evidence.read_time(not_a_time, ASKED) is None


def test_a_time_without_a_year_gets_the_nearest_one():
    asked = datetime(2027, 1, 1, 3, 0, tzinfo=UTC)
    assert evidence.read_time("9:00 PM EST on Dec 31", asked) == datetime(2027, 1, 1, 2, 0, tzinfo=UTC)
    asked = datetime(2028, 3, 1, 3, 0, tzinfo=UTC)
    assert evidence.read_time("9:00 PM EST on Feb 29", asked) == datetime(2028, 3, 1, 2, 0, tzinfo=UTC)


def test_the_local_time_is_the_one_where_the_reading_is_from():
    midnight = {"time_utc": "2026-12-25T00:00:00Z", "mw": 5}
    assert "Dec 24, 4:00 PM Pacific" in evidence.sheet(one({"iso": "caiso", "rows": [midnight]}))  # the group says it
    assert "Dec 24, 6:00 PM Central" in evidence.sheet(one([midnight | {"iso": "soco"}]))
    late = one([{"iso": "caiso", "day": "2026-12-31", "price": 5}]) | {"asked_at": "2027-01-01 03:00 UTC"}
    assert "2026-12-31 (the day of the question)" in evidence.sheet(late)  # still December 31 in California
    late = one({"iso": "caiso", "as_of": "2026-12-31"}) | {"asked_at": "2027-01-01 06:00 UTC"}
    assert "2026-12-31 (the day of the question)" in evidence.sheet(late)
    inside = one([{"iso": "caiso", "zones": [midnight]}])
    assert "Dec 24, 4:00 PM Pacific" in evidence.sheet(inside)


def test_ages_in_words():
    def age(*when):
        return evidence.age(datetime(2026, *when, tzinfo=UTC), ASKED)

    assert age(12, 25, 9, 0) == "55 min old"
    assert age(12, 25, 2, 0) == "7.9 hours old"
    assert age(12, 20, 11, 0) == "5.0 days old"
    assert age(12, 25, 18, 0) == "still 8.1 hours ahead"


NEW_YORK = [
    {"datetime": 1798164000000, "node": "N.Y.C.", "lmp": 17.75, "iso": "nyiso"},
    {"datetime": 1798167600000, "node": "WEST", "lmp": 13.47, "iso": "nyiso"},
]


def test_the_sheet_starts_with_where_the_answers_numbers_come_from():
    sheet = evidence.sheet(
        one(NEW_YORK, "The latest price is $17.75, around 09:00 UTC. Twice that is $35.50.", iso="nyiso")
    )
    first, everything = sheet.split("EVERYTHING THAT WAS LOOKED UP")
    assert "$17.75: iso: nyiso: Dec 25, 02:00 UTC, Dec 24, 9:00 PM Eastern, 7.9 hours old, node: N.Y.C." in first
    assert "13.47" not in first and "not in the data as written, so rounded, worked out or wrong: $35.50" in first
    assert "Dec 25, 03:00 UTC | Dec 24, 10:00 PM Eastern | 6.9 hours old | WEST | 13.47" in everything


def test_an_age_that_the_tool_gave_is_kept():
    """The agent saw "1 minute old" and said so. A sheet with "0 min old" made the judge fail a good answer."""
    row = {"price": 22.05, "time": "4:55 AM EST on Dec 25", "time_utc": "2026-12-25T09:55:00Z", "age": "1 minute old"}
    sheet = evidence.sheet(one(row))
    assert "1 minute old" in sheet and "0 min old" not in sheet


def test_the_fuels_of_one_hour_stand_side_by_side():
    rows = [
        {"datetime": f"2026-12-24T0{hour}:00", "iso": "caiso", "fuel": fuel, "fuel_code": code, "mwh": mwh}
        | {"is_renewable": renewable}
        for hour in (7, 6)
        for fuel, code, mwh, renewable in (("Coal", "COL", 3, False), ("Solar", "SUN", -62, True))
    ]
    sheet = evidence.sheet(one(rows, "Solar is at -62 MW.", "get_fuel_mix", iso="caiso"))
    assert "time in UTC | local time | age when asked | Coal | Solar (renewable)" in sheet
    assert "iso: caiso, numbers are in: mwh" in sheet
    assert "Dec 24, 07:00 UTC | Dec 23, 11:00 PM Pacific | 26.9 hours old | 3 | -62" in sheet


def test_two_values_for_one_place_are_not_put_side_by_side():
    rows = [{"datetime": "2026-12-24T07:00", "type": kind, "mw": mw} for kind, mw in (("a", 1), ("a", 2), ("b", 3))]
    sheet = evidence.sheet(one(rows))
    assert "type | mw" in sheet and "a | 1" in sheet and "a | 2" in sheet


def test_rows_with_different_columns_are_not_put_side_by_side():
    rows = [{"type": "Demand", "mw": 5}, {"type": "Forecast", "mw": 6, "iso": "nyiso", "price": 33}]
    sheet = evidence.sheet(one(rows))
    assert "Demand | 5" in sheet and "Forecast | 6 | nyiso | 33" in sheet


def test_which_numbers_an_answer_quotes():
    text = (
        "1. At 5:00 AM on December 25, 2026, demand was 58,804 MW (58.8 GW), 64.6% of the record. "
        "It is 2.1 hours old. Prices were $16 to $23.32 over the last 12 hours, for 3 regions."
    )
    assert [quoted.text for quoted in evidence.numbers_in(text)] == ["58,804 MW", "58.8 GW", "64.6%", "$16", "$23.32"]
    names = "GEN-2021-070 at the Spearville - Holcomb 345kV line, 30-60% done"
    assert [quoted.text for quoted in evidence.numbers_in(names)] == ["60%"]


def test_finds_a_number_as_it_is_rounded_or_in_another_unit():
    def is_there(quoted, *cells):
        line = evidence.Line("", "", tuple("abcdef"[: len(cells)]), cells)
        return evidence.numbers_in(quoted)[0].is_in(line)

    assert is_there("58,804 MW", 58804) and is_there("58.8 GW", 58804) and is_there("58,800 MW", 58804)
    assert is_there("62 MW", -62) and is_there("410,290 MW", 410.29) and is_there("0 MW", 0)
    assert not is_there("$16", 16181) and not is_there("0 MW", 0.3) and not is_there("44.9 GW", 449.07)
    assert not is_there("50,000 MW", 54497)  # too round to say where it comes from
    assert is_there("87.3 gigawatts", 87301) and is_there("22,602 MWh", 22602) and is_there("50%", "over 50 percent")
    assert is_there("1.9%", "off by 1.9% on average") and not is_there("12 mph", 12000)


def where_from(sheet):
    top = [line for line in sheet.split("EVERYTHING")[0].splitlines() if line.startswith("- ")]
    return [line for line in top if not line.startswith(("- also on other rows", "- not in the data"))]


def test_of_two_rows_with_the_same_number_it_shows_the_one_that_fits_the_sentence():
    """Los Angeles has 46.1°F, and so does an hour of tomorrow's forecast. The sheet used to show the forecast."""
    data = {
        "forecast": [{"datetime": "2026-12-26T17:00", "temp_f": 46.1, "gw": 447.14}],
        "hub_weather": [
            {"iso": "caiso", "city": "Los Angeles", "temp_f": 46.1},
            {"iso": "bpa", "city": "x", "temp_f": 1},
        ],
    }
    shown = where_from(evidence.sheet(one(data, "Tomorrow looks calm.\n- CAISO (Los Angeles): 46.1°F")))
    assert len(shown) == 1 and "city: Los Angeles" in shown[0]


def test_of_rows_that_fit_equally_it_shows_those_with_a_time():
    data = {"newest": {"time_utc": "2026-12-25T09:00:00Z", "demand_mw": 58804}, "average": {"demand_mw": 58804}}
    shown = where_from(evidence.sheet(one(data, "Demand is 58,804 MW.")))
    assert len(shown) == 1 and "55 min old" in shown[0]


def test_it_says_when_a_number_is_on_more_rows_than_it_shows():
    rows = [{"zone": zone, "demand_mw": 500, "iso": "nyiso"} for zone in "abcd"]
    sheet = evidence.sheet(one(rows, "Demand is 500 MW."))
    assert len(where_from(sheet)) == 3 and "also on other rows, which fit the words less well: 500 MW (1)" in sheet


def test_a_number_only_comes_from_a_column_in_the_same_unit():
    """64.6 percent of the record was taken for 64,600 MW, and a wind speed of 13.5 for 13.5 GW."""
    data = {
        "newest": {"time_utc": "2026-12-25T08:00:00Z", "demand_mw": 58804, "percent_of_record": 64.6, "wind_mph": 13.5},
        "daily": [{"day": "Tue Dec 15", "highest_mw": 64600}],
    }
    shown = where_from(evidence.sheet(one(data, "The highest was 64,600 MW. Demand is 13.5 GW.")))
    assert len(shown) == 1 and "highest_mw: 64600" in shown[0]
    rows = [{"demand_mw": 50}, {"demand_mw": 50}, {"demand_mw": 50}, {"demand_mw": 50000}]
    assert where_from(evidence.sheet(one(rows, "Demand is 50 GW."))) == ["- 50 GW: demand_mw: 50000"]


def test_a_number_keeps_its_sign():
    texts = [
        quoted.text for quoted in evidence.numbers_in("Solar is at -62 MW, prices at -$5.20, and 3-5% more. 1975 MW")
    ]
    assert texts == ["-62 MW", "-$5.20", "5%", "1975 MW"]


def test_a_number_from_the_question_is_not_called_wrong():
    answer = one({"demand_mw": 58804}, "That is far below 85 GW.") | {"question": "Wasn't the record 85 GW?"}
    assert "85 GW (it's in the question)" in evidence.sheet(answer)


def test_a_table_saved_by_column_becomes_rows():
    by_column = {"iso": {"0": "spp", "1": "pjm"}, "wind": {"0": 5, "1": 6}}
    sheet = evidence.sheet(one(by_column, "", "get_renewable_summary"))
    assert "spp | 5" in sheet and "pjm | 6" in sheet
    assert " | 6" in evidence.sheet(one({"iso": {"0": "spp"}, "wind": {"0": 5, "1": 6}}))  # a gap in the first column


def test_no_look_up_an_empty_one_and_text_that_is_not_data():
    nothing = {"asked_at": "2026-12-25 09:55 UTC", "question": "", "looked_up": [], "answer": "Hello"}
    assert evidence.sheet(nothing) == "The assistant looked nothing up."
    assert "(nothing)" in evidence.sheet(one([]))
    assert "service is down" in evidence.sheet(one("service is down"))
    assert "error: no such region" in evidence.sheet(one({"error": "no such region"}))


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
        everything = evidence.sheet(answer).split("EVERYTHING THAT WAS LOOKED UP")[-1]
        for look_up in answer["looked_up"]:
            try:
                data = json.loads(look_up["output"])
            except ValueError:
                continue
            for number in numbers(data):
                assert number in everything, (answer["id"], number)
                checked += 1
    assert checked > 10_000

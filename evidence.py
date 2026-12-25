"""Turns the raw data behind an answer into a sheet that is easy to check.

To judge "current demand is 58,804 MW", you need to know how old that number was when the question was asked.
Language models are bad at subtracting dates, so this code does the arithmetic. It writes the local time and
the age next to every reading, and the judge only has to read.

It adds no opinion. Every number in the sheet is in the raw data too.
"""

import json
import re
from datetime import UTC, date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

EASTERN, CENTRAL = ("America/New_York", "Eastern"), ("America/Chicago", "Central")
MOUNTAIN, PACIFIC = ("America/Denver", "Mountain"), ("America/Los_Angeles", "Pacific")
CLOCKS = {
    **dict.fromkeys(("pjm", "nyiso", "isone", "duk", "fpc", "fpl", "soco"), EASTERN),
    **dict.fromkeys(("ercot", "miso", "spp", "tva"), CENTRAL),
    **dict.fromkeys(("pace", "psco", "nwmt"), MOUNTAIN),
    **dict.fromkeys(("caiso", "bpa", "nevp"), PACIFIC),
    "azps": ("America/Phoenix", "Arizona"),
}

# "9:00 PM EST on Dec 25", the way newer versions of the agent's tools write a time
WRITTEN_TIME = re.compile(r"(\d{1,2}):(\d\d) (AM|PM) ([A-Z]{3}) on ([A-Z][a-z]{2}) (\d{1,2})")
ZONE_HOURS = {"EST": -5, "EDT": -4, "CST": -6, "CDT": -5, "MST": -7, "MDT": -6, "PST": -8, "PDT": -7}
CLOCK_KEYS = ("datetime", "time_utc", "time", "hour_ending")  # when a reading was taken, best one first
DAY_KEYS = ("day", "as_of")


# ── Times ────────────────────────────────────────────────────────────────────


def read_asked_at(text):
    return datetime.strptime(text, "%Y-%m-%d %H:%M UTC").replace(tzinfo=UTC)


def read_time(value, asked_at):
    """A reading's time, or None if the value isn't one. Times without a zone are UTC in this data."""
    if isinstance(value, int) and value > 10**12:  # milliseconds since 1970
        return datetime.fromtimestamp(value / 1000, UTC)
    if not isinstance(value, str):
        return None
    if written := WRITTEN_TIME.fullmatch(value):
        hour, minute, half, zone, month, day = written.groups()
        if zone not in ZONE_HOURS:
            return None
        clock = datetime.strptime(f"{month} {day} {asked_at.year} {hour}:{minute} {half}", "%b %d %Y %I:%M %p")
        when = clock.replace(tzinfo=timezone(timedelta(hours=ZONE_HOURS[zone])))
        # No year is written, so take the one that puts the reading closest to the question.
        years = [when.replace(year=when.year + step) for step in (-1, 0, 1)]
        return min(years, key=lambda one: abs(one - asked_at)).astimezone(UTC)
    if re.match(r"\d{4}-\d\d-\d\dT\d\d:\d\d", value):
        when = datetime.fromisoformat(value)
        return when.astimezone(UTC) if when.tzinfo else when.replace(tzinfo=UTC)
    return None


def age(reading, asked_at):
    """How old a reading was when the question was asked, in words."""
    minutes = (asked_at - reading).total_seconds() / 60
    if minutes < -1:
        return f"still {_span(-minutes)} ahead"
    return f"{_span(max(minutes, 0))} old"


def _span(minutes):
    if minutes < 90:
        return f"{minutes:.0f} min"
    if minutes < 48 * 60:
        return f"{minutes / 60:.1f} hours"
    return f"{minutes / 60 / 24:.1f} days"


def _clock_time(when):
    return f"{when:%b} {when.day}, {when.hour % 12 or 12}:{when:%M} {when:%p}"


def _day(value, asked_at):
    if not re.fullmatch(r"\d{4}-\d\d-\d\d", str(value)):
        return value
    days = (asked_at.date() - date.fromisoformat(value)).days
    return f"{value} ({'the day of the question' if days == 0 else f'{days} days before the question'})"


def with_age(row, asked_at, region):
    """The same reading with its time spelled out and its age added."""
    key = next((key for key in CLOCK_KEYS if read_time(row.get(key), asked_at)), None)
    row = {name: _day(value, asked_at) if name in DAY_KEYS else value for name, value in row.items()}
    if key is None:
        return row
    reading = read_time(row[key], asked_at)
    zone, zone_name = CLOCKS.get(str(row.get("iso", region)).lower(), EASTERN)
    times = {"time in UTC": f"{reading:%b} {reading.day}, {reading:%H:%M}"}
    if key == "datetime":  # older versions of the tools give no local time
        times["local time"] = f"{_clock_time(reading.astimezone(ZoneInfo(zone)))} {zone_name}"
    else:
        times["local time"] = row.get("time") or row.get("hour_ending")
    # Newer tools say how old a reading is, and the agent repeats that. Working it out again can differ by a
    # minute, and the judge once failed three good answers over that minute.
    times["age when asked"] = row.get("age") or age(reading, asked_at)
    rest = {name: value for name, value in row.items() if name not in (*CLOCK_KEYS, "age")}
    return times | rest


# ── The sheet ────────────────────────────────────────────────────────────────


def _rows(value):
    """Some tools give their table by column: {"mw": {"0": 5, "1": 6}}. Turn that into rows."""
    columns = value.values()
    if value and all(isinstance(column, dict) and column and all(map(str.isdigit, column)) for column in columns):
        return [{name: column.get(n) for name, column in value.items()} for n in next(iter(columns))]
    return None


def _table(rows, indent):
    """Rows as a table. A column that never changes is said once, on top."""
    names = list(dict.fromkeys(name for row in rows for name in row))
    same = [name for name in names if len(rows) > 1 and len({str(row.get(name)) for row in rows}) == 1]
    lines = [indent + ", ".join(f"{name}: {rows[0].get(name)}" for name in same)] if same else []
    names = [name for name in names if name not in same]
    lines.append(indent + " | ".join(names))
    lines += [indent + " | ".join(str(row.get(name, "")) for name in names) for row in rows]
    return lines


def _write(value, asked_at, region, indent=""):
    if isinstance(value, dict) and (rows := _rows(value)):
        value = rows
    if isinstance(value, list):
        if value and all(isinstance(row, dict) for row in value):
            simple = [{k: v for k, v in row.items() if not isinstance(v, (dict, list))} for row in value]
            lines = _table([with_age(row, asked_at, region) for row in simple], indent)
            for number, row in enumerate(value, start=1):
                for name, inner in row.items():
                    if isinstance(inner, (dict, list)) and inner:
                        lines.append(f"{indent}row {number}, {name}:")
                        lines += _write(inner, asked_at, row.get("region", region), indent + "  ")
            return lines
        return [indent + (", ".join(map(str, value)) or "(nothing)")]
    if isinstance(value, dict):
        simple = {k: v for k, v in value.items() if not isinstance(v, (dict, list))}
        lines = [f"{indent}{name}: {v}" for name, v in with_age(simple, asked_at, region).items()]
        for name, inner in value.items():
            if isinstance(inner, (dict, list)):
                lines.append(f"{indent}{name}:")
                lines += _write(inner, asked_at, value.get("region", region), indent + "  ")
        return lines
    return [f"{indent}{value}"]


def sheet(answer):
    """Everything the agent looked up, with every reading's age worked out."""
    asked_at = read_asked_at(answer["asked_at"])
    lines = []
    for number, look_up in enumerate(answer["looked_up"], start=1):
        asked_for = ", ".join(f"{name}={value}" for name, value in look_up["input"].items()) or "everything"
        lines.append(f"LOOK-UP {number}: {look_up['tool']} ({asked_for})")
        try:
            data = json.loads(look_up["output"])
        except ValueError:
            data = look_up["output"]
        lines += _write(data, asked_at, look_up["input"].get("iso"), "  ")
        lines.append("")
    return "\n".join(lines).strip() or "The assistant looked nothing up."


def raw(answer):
    """Everything the agent looked up, exactly as it saw it."""
    parts = [
        f"{look_up['tool']} {json.dumps(look_up['input'])} returned:\n{look_up['output']}"
        for look_up in answer["looked_up"]
    ]
    return "\n\n".join(parts) or "The assistant looked nothing up."

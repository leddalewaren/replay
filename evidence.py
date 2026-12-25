"""Turns the raw data behind an answer into a sheet that is easy to check.

Language models are bad at subtracting dates and at searching long tables, so code does both. The sheet has
two parts:

    1. where each number in the answer comes from: its row, with the local time and the age when asked
    2. everything that was looked up, with the age on every line

It adds no opinion. Every number in the sheet is in the raw data too.
"""

import json
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, timezone
from itertools import groupby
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
MOST_COLUMNS = 12  # how many fuels a table may put side by side
MOST_ROWS_PER_NUMBER = 3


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
    times = {"time in UTC": f"{reading:%b} {reading.day}, {reading:%H:%M} UTC"}
    if key == "datetime":  # older versions of the tools give no local time
        times["local time"] = f"{_clock_time(reading.astimezone(ZoneInfo(zone)))} {zone_name}"
    else:
        times["local time"] = row.get("time") or row.get("hour_ending")
    # Newer tools say how old a reading is, and the agent repeats that. Working it out again can differ by a
    # minute, and the judge once failed three good answers over that minute.
    times["age when asked"] = row.get("age") or age(reading, asked_at)
    rest = {name: value for name, value in row.items() if name not in (*CLOCK_KEYS, "age")}
    return times | rest


SPEAKS_FOR_ITSELF = ("time in UTC", "local time", "age when asked")


# ── Lines ────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Line:
    look_up: str  # which look-up it came from
    table: str  # the name of the table, and any words that are the same on all of its rows
    columns: tuple
    cells: tuple

    @property
    def numbers(self):
        return [abs(cell) for cell in self.cells if _is_number(cell)]

    @property
    def has_age(self):
        return "age when asked" in self.columns or " old" in self.table

    def alone(self):
        """The line with every column named, so that it can be read without its table."""
        named = [
            str(cell) if column in SPEAKS_FOR_ITSELF or not column else f"{column}: {cell}"
            for column, cell in zip(self.columns, self.cells, strict=True)
            if cell is not None and cell != ""
        ]
        return f"{self.table}: {', '.join(named)}" if self.table else ", ".join(named)


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _rows(value):
    """Some tools give their table by column: {"mw": {"0": 5, "1": 6}}. Turn that into rows."""
    columns = list(value.values())
    if columns and all(isinstance(one, dict) and one and all(map(str.isdigit, one)) for one in columns):
        return [{name: column.get(n) for name, column in value.items()} for n in columns[0]]
    return None


def _flat(row, asked_at, region):
    """One row. A small group inside it, such as the highest price and its zone, becomes columns of its own."""
    region = row.get("region", region)
    flat = with_age({k: v for k, v in row.items() if not isinstance(v, (dict, list))}, asked_at, region)
    for name, inner in row.items():
        if isinstance(inner, dict):
            flat |= {f"{name} {k}": v for k, v in _flat(inner, asked_at, region).items()}
    return flat


def _lists_in(value, path=""):
    """The lists inside a group, however deep, with the way to get there."""
    for name, inner in value.items():
        if isinstance(inner, list):
            yield f"{path}{name}", inner
        elif isinstance(inner, dict):
            yield from _lists_in(inner, f"{path}{name}, ")


def _one_line_per_hour(rows):
    """The nine fuels of one hour come as nine rows. Put them side by side in one."""
    label = next((name for name in ("fuel", "type") if all(name in row for row in rows)), None)
    values = [name for name in rows[0] if all(_is_number(row.get(name)) for row in rows)]
    if label is None or len(values) != 1:
        return rows
    titles = [f"{row[label]} (renewable)" if row.get("is_renewable") is True else str(row[label]) for row in rows]
    names = list(dict.fromkeys(titles))
    if not 1 < len(names) <= MOST_COLUMNS:
        return rows
    kept = [name for name in rows[0] if name not in (label, values[0], "fuel_code", "is_renewable")]
    hours = {}
    for title, row in zip(titles, rows, strict=True):
        hour = hours.setdefault(tuple(str(row.get(name)) for name in kept), {name: row.get(name) for name in kept})
        if title in hour:  # two values for one place, so this table can't be turned
            return rows
        hour[title] = row[values[0]]
    return [{name: hour.get(name) for name in (*kept, *names)} for hour in hours.values()]


def _table(rows, name, look_up, asked_at, region):
    flat = _one_line_per_hour([_flat(row, asked_at, region) for row in rows])
    names = list(dict.fromkeys(column for row in flat for column in row))
    same = [
        n
        for n in names
        if len(flat) > 1 and len({str(row.get(n)) for row in flat}) == 1 and not _is_number(flat[0].get(n))
    ]
    once = {n: flat[0].get(n) for n in same if flat[0].get(n) is not None}
    said = (str(value) if n in SPEAKS_FOR_ITSELF else f"{n}: {value}" for n, value in once.items())
    title = ", ".join(filter(None, (name, *said)))
    columns = tuple(n for n in names if n not in same)
    for row in flat:
        yield Line(look_up, title, columns, tuple(row.get(n) for n in columns))
    for row in rows:
        place = next((str(row[k]) for k in ("market", "region", "city", "zone") if row.get(k)), "")
        when = with_age(row, asked_at, region).get("age when asked", "")
        for path, inner in _lists_in(row):
            about = ", ".join(filter(None, (place, when)))
            yield from _lines(inner, f"{path} ({about})" if about else path, look_up, asked_at, region)


def _lines(value, name, look_up, asked_at, region):
    if isinstance(value, dict) and (rows := _rows(value)):
        value = rows
    if isinstance(value, list) and value and all(isinstance(row, dict) for row in value):
        yield from _table(value, name, look_up, asked_at, region)
    elif isinstance(value, list):
        yield Line(look_up, name, ("",) * max(len(value), 1), tuple(value) or ("(nothing)",))
    elif not isinstance(value, dict):
        yield Line(look_up, name, ("",), (value,))
    elif name or any(read_time(value.get(key), asked_at) for key in CLOCK_KEYS):
        flat = _flat(value, asked_at, region)
        if flat:
            yield Line(look_up, name, tuple(flat), tuple(flat.values()))
        for path, inner in _lists_in(value):
            inside = f"{name}, {path}" if name else path
            yield from _lines(inner, inside, look_up, asked_at, value.get("region", region))
    else:  # the outermost group: one line for each thing in it
        for key, inner in value.items():
            if isinstance(inner, (dict, list)):
                yield from _lines(inner, key, look_up, asked_at, value.get("region", region))
            else:
                yield Line(look_up, "", (key,), (_day(inner, asked_at) if key in DAY_KEYS else inner,))


def lines(answer):
    """Everything that was looked up, line by line."""
    asked_at = read_asked_at(answer["asked_at"])
    found = []
    for number, look_up in enumerate(answer["looked_up"], start=1):
        asked_for = ", ".join(f"{name}={value}" for name, value in look_up["input"].items()) or "everything"
        title = f"LOOK-UP {number}: {look_up['tool']} ({asked_for})"
        try:
            data = json.loads(look_up["output"])
        except ValueError:
            data = look_up["output"]
        found += list(_lines(data, "", title, asked_at, look_up["input"].get("iso")))
    return found


# ── Where the answer's numbers come from ─────────────────────────────────────

NOT_A_READING = re.compile(
    r"\d{1,2}:\d\d(?:\s?[AP]M)?|\d{4}-\d\d-\d\d|\b(?:19|20)\d\d\b"  # clock times, dates, years
    r"|\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.? \d{1,2}\b"
    r"|\b\d{1,2}\s?[AP]M\b|\b[\d.]+[- ](?:hours?|minutes?|min|days?)\b"  # hours of the day, spans of time
    r"|(?m:^\s*\d{1,2}[.)] )"  # the numbers in front of a list
)
NUMBER = re.compile(
    r"(?<![\w.,])(\$?)(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)(\s?(?:%|°F|GW|MW|mph|W/m²))?(?![\d:])"
)


@dataclass(frozen=True)
class Quoted:
    text: str  # the way the answer writes it
    value: float
    places: int  # digits after the point
    unit: str

    def is_in(self, line):
        """Is it on this line: as it is, rounded, or in GW where the data has MW?"""
        return any(self._same(number) for number in self._as_written(line))

    def _as_written(self, line):
        times = {"GW": (1, 0.001), "MW": (1, 1000)}.get(self.unit, (1,))
        return [number * factor for number in line.numbers for factor in times]

    def closest(self, every):
        """The nearest number in the data if it's within 2%, because "$48.00" may be a rounded 47.99."""
        near = [n for line in every for n in self._as_written(line) if abs(n - self.value) <= 0.02 * self.value]
        return min(near, key=lambda n: abs(n - self.value), default=None)

    def _same(self, number):
        if self.value == 0:
            return number == 0
        if round(number, self.places) == self.value:
            return True
        digits = f"{self.value:.0f}"
        zeros = len(digits) - len(digits.rstrip("0"))  # 58,800 for 58,804
        return self.places == 0 and zeros > 0 and len(digits) - zeros >= 3 and round(number, -zeros) == self.value


def numbers_in(text):
    """The readings that an answer quotes. Dates, times, spans of time and small counts are left out."""
    found = {}
    for match in NUMBER.finditer(NOT_A_READING.sub(lambda gone: " " * len(gone[0]), text)):
        dollar, digits, unit = match[1], match[2], (match[3] or "").strip()
        if dollar or unit or "." in digits or len(digits.replace(",", "")) >= 3:
            places = len(digits.split(".")[1]) if "." in digits else 0
            text = match[0].strip()
            found.setdefault(text, Quoted(text, float(digits.replace(",", "")), places, unit))
    return list(found.values())


def origins(answer):
    """[(numbers from the answer, the line they are on)] and the numbers that aren't in the data as written."""
    every = lines(answer)
    by_line, nowhere = {}, []
    for quoted in numbers_in(answer["answer"]):
        places = [n for n, line in enumerate(every) if quoted.is_in(line)]
        places = [n for n in places if every[n].has_age] or places  # a row that says when is worth more
        if not places:
            near = quoted.closest(every)
            nowhere.append(quoted.text if near is None else f"{quoted.text} (closest: {near:g})")
        for n in places[:MOST_ROWS_PER_NUMBER]:
            by_line.setdefault(n, []).append(quoted.text)
    return [(numbers, every[n]) for n, numbers in sorted(by_line.items())], nowhere


# ── The sheet ────────────────────────────────────────────────────────────────


def sheet(answer):
    """Where the answer's numbers come from, and then everything that was looked up."""
    every = lines(answer)
    if not every:
        return "The assistant looked nothing up."
    found, nowhere = origins(answer)
    text = ["WHERE THE ANSWER'S NUMBERS COME FROM"]
    text += [f"- {' and '.join(numbers)}: {line.alone()}" for numbers, line in found]
    if nowhere:
        text.append(f"- not in the data as written, so rounded, worked out or wrong: {', '.join(nowhere)}")
    if len(text) == 1:
        text.append("- it quotes no numbers")
    text += ["", "EVERYTHING THAT WAS LOOKED UP"]
    for look_up, its_lines in groupby(every, key=lambda line: line.look_up):
        text.append(look_up)
        for (table, columns), group in groupby(its_lines, key=lambda line: (line.table, line.columns)):
            rows = list(group)
            if len(rows) == 1:
                text.append(f"  {rows[0].alone()}")
                continue
            text += [f"  {table}:"] if table else []
            text.append("  " + " | ".join(columns))
            text += ["  " + " | ".join("" if cell is None else str(cell) for cell in row.cells) for row in rows]
    return "\n".join(text)

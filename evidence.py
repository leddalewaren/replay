"""Turns the raw data behind an answer into a sheet that is easy to check.

Language models are bad at subtracting dates and at searching long tables, so code does both. The sheet has
two parts:

    1. where each number in the answer comes from: its row, with the local time and the age when asked
    2. everything that was looked up, with the age on every line

It adds no opinion. Every number in the sheet is in the raw data too.
"""

import contextlib
import json
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, timezone
from functools import cached_property
from itertools import groupby
from zoneinfo import ZoneInfo

EASTERN, CENTRAL = ("America/New_York", "Eastern"), ("America/Chicago", "Central")
MOUNTAIN, PACIFIC = ("America/Denver", "Mountain"), ("America/Los_Angeles", "Pacific")
CLOCKS = {
    **dict.fromkeys(("pjm", "nyiso", "isone", "duk", "fpc", "fpl"), EASTERN),
    **dict.fromkeys(("ercot", "miso", "spp", "tva", "soco"), CENTRAL),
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


# A full stop ends a sentence, but not in "U.S. grid", "N.Y.C.", "St. Louis" or "vs. 5". It does after "45°F."
SENTENCE_END = re.compile(
    r"(?:(?<=°F\.)|(?<![A-Z]\.[A-Z]\.)(?<!\b[A-Z]\.)(?<!\bSt\.)(?<!\bvs\.)(?<!\bapprox\.)(?<![ie]\.[eg]\.)(?<=[.!?]))"
    r"\s+(?=\S)"
)


def sentences(text):
    """The answer in pieces. A line of a list is a piece of its own."""
    pieces = [piece for line in text.splitlines() for piece in SENTENCE_END.split(line.strip())]
    joined = []
    for piece in filter(None, pieces):
        if joined and re.fullmatch(r"\W*\d{1,2}[.)]\W*", joined[-1]):  # "1." belongs to what comes after it
            joined[-1] += f" {piece}"
        else:
            joined.append(piece)
    return joined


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
        # No year is written, so take the one that puts the reading closest to the question.
        possible = []
        for year in (asked_at.year - 1, asked_at.year, asked_at.year + 1):
            with contextlib.suppress(ValueError):  # February 29 is only there every fourth year
                clock = datetime.strptime(f"{month} {day} {year} {hour}:{minute} {half}", "%b %d %Y %I:%M %p")
                possible.append(clock.replace(tzinfo=timezone(timedelta(hours=ZONE_HOURS[zone]))))
        return min(possible, key=lambda one: abs(one - asked_at)).astimezone(UTC) if possible else None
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


def _day(value, asked_at, zone=EASTERN[0]):
    if not re.fullmatch(r"\d{4}-\d\d-\d\d", str(value)):
        return value
    # Late in the evening in the U.S. it's already tomorrow in UTC, so go by the local day.
    days = (asked_at.astimezone(ZoneInfo(zone)).date() - date.fromisoformat(value)).days
    return f"{value} ({'the day of the question' if days == 0 else f'{days} days before the question'})"


def with_age(row, asked_at, region):
    """The same reading with its time spelled out and its age added."""
    key = next((key for key in CLOCK_KEYS if read_time(row.get(key), asked_at)), None)
    zone, zone_name = CLOCKS.get(str(row.get("iso", region)).lower(), EASTERN)
    row = {name: _day(value, asked_at, zone) if name in DAY_KEYS else value for name, value in row.items()}
    if key is None:
        return row
    reading = read_time(row[key], asked_at)
    times = {"time in UTC": f"{reading:%b} {reading.day}, {reading:%H:%M} UTC"}
    # Older versions of the tools give no local time.
    ours = f"{_clock_time(reading.astimezone(ZoneInfo(zone)))} {zone_name}"
    given = None if key == "datetime" else row.get("time") or row.get("hour_ending")
    times["local time"] = given if isinstance(given, str) and WRITTEN_TIME.fullmatch(given) else ours
    # Newer tools say how old a reading is, and the agent repeats that. Working it out again can differ by a
    # minute, and the judge once failed three good answers over that minute.
    times["age when asked"] = row.get("age") or age(reading, asked_at)
    rest = {name: value for name, value in row.items() if name not in (*CLOCK_KEYS, "age")}
    return times | rest


ITS_TIME = ("time in UTC", "local time", "age when asked")
# "64,600 MW" can't come from percent_of_record: 64.6. Power goes by many names, so a column without a clue is fine.
MEASURES = {
    "%": r"%|percent|pct",
    "$": r"\$|price|lmp|spread",
    "°F": r"°F|temp_f|temperature|feels_like",
    "mph": r"mph",
    "GW": r"^(GW|gigawatt)|(^|_)gwh?$",
    "MW": r"^(MW|megawatt)|(^|_)mw$|(?<!per_)mwh$",
}


# ── Lines ────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Line:
    look_up: str  # which look-up it came from
    table: str  # the name of the table, and any words that are the same on all of its rows
    columns: tuple
    cells: tuple

    @cached_property
    def numbers(self):
        """[(what it's in, the number)] for this line. A note such as "off by 1.9% on average" counts too."""
        found = []
        for column, cell in zip(self.columns, self.cells, strict=True):
            if _is_number(cell):
                found.append((_measure(column), abs(cell)))
            elif isinstance(cell, str) and column not in ITS_TIME:
                found += [(quoted.measure, quoted.value) for quoted in numbers_in(cell)]
        return found

    @cached_property
    def words(self):
        """What the line is about, to tell which of two rows with the same number an answer means."""
        return _words(f"{self.look_up} {self.alone()}")

    @property
    def has_age(self):
        return any(column.endswith("age when asked") for column in self.columns) or " old" in self.table

    def alone(self):
        """The line with every column named, so that it can be read without its table."""
        named = [
            str(cell) if column in ITS_TIME or not column else f"{column}: {cell}"
            for column, cell in zip(self.columns, self.cells, strict=True)
            if cell is not None and cell != ""
        ]
        return f"{self.table}: {', '.join(named)}" if self.table else ", ".join(named)


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _measure(name):
    """What a number is in, as far as its column or its unit says so."""
    return next((measure for measure, names in MEASURES.items() if re.search(names, name)), "")


def _rows(value):
    """Some tools give their table by column: {"mw": {"0": 5, "1": 6}}. Turn that into rows."""
    columns = list(value.values())
    if columns and all(isinstance(one, dict) and one and all(map(str.isdigit, one)) for one in columns):
        numbers = dict.fromkeys(n for column in columns for n in column)
        return [{name: column.get(n) for name, column in value.items()} for n in numbers]
    return None


def _region(value, otherwise):
    """Which part of the country a group is about. What it doesn't say itself, the group around it does."""
    return value.get("iso") or value.get("region") or otherwise


def _flat(row, asked_at, region):
    """One row. A small group inside it, such as the highest price and its zone, becomes columns of its own."""
    region = _region(row, region)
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
    if label is None or len(values) != 1 or any(set(row) != set(rows[0]) for row in rows):
        return rows
    titles = [f"{row[label]} (renewable)" if row.get("is_renewable") is True else str(row[label]) for row in rows]
    names = list(dict.fromkeys(titles))
    if not 1 < len(names) <= MOST_COLUMNS:
        return rows
    kept = [name for name in rows[0] if name not in (label, values[0], "fuel_code", "is_renewable")]
    hours = {}
    for title, row in zip(titles, rows, strict=True):
        start = {name: row.get(name) for name in kept} | {"numbers are in": values[0]}
        hour = hours.setdefault(tuple(str(row.get(name)) for name in kept), start)
        if title in hour:  # two values for one place, so this table can't be turned
            return rows
        hour[title] = row[values[0]]
    return [{name: hour.get(name) for name in (*kept, "numbers are in", *names)} for hour in hours.values()]


def _table(rows, name, look_up, asked_at, region):
    flat = _one_line_per_hour([_flat(row, asked_at, region) for row in rows])
    names = list(dict.fromkeys(column for row in flat for column in row))
    same = [
        n
        for n in names
        if len(flat) > 1 and len({str(row.get(n)) for row in flat}) == 1 and not _is_number(flat[0].get(n))
    ]
    once = {n: flat[0].get(n) for n in same if flat[0].get(n) is not None}
    said = (str(value) if n in ITS_TIME else f"{n}: {value}" for n, value in once.items())
    title = ", ".join(filter(None, (name, *said)))
    columns = tuple(n for n in names if n not in same)
    for row in flat:
        yield Line(look_up, title, columns, tuple(row.get(n) for n in columns))
    for row in rows:
        place = next((str(row[k]) for k in ("market", "region", "city", "zone") if row.get(k)), "")
        when = with_age(row, asked_at, region).get("age when asked", "")
        for path, inner in _lists_in(row):
            about = ", ".join(filter(None, (place, when)))
            yield from _lines(inner, f"{path} ({about})" if about else path, look_up, asked_at, _region(row, region))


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
            yield from _lines(inner, inside, look_up, asked_at, _region(value, region))
    else:  # the outermost group: one line for each thing in it
        for key, inner in value.items():
            if isinstance(inner, (dict, list)):
                yield from _lines(inner, key, look_up, asked_at, _region(value, region))
            else:
                zone, _ = CLOCKS.get(str(_region(value, region)).lower(), EASTERN)
                yield Line(look_up, "", (key,), (_day(inner, asked_at, zone) if key in DAY_KEYS else inner,))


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
    r"\d{1,2}:\d\d(?:\s?[AP]M)?|\d{4}-\d\d-\d\d|\b(?:19|20)\d\d\b(?!\s?[MG]W)"  # clock times, dates, years
    r"|\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.? \d{1,2}\b"
    r"|\b\d{1,2}\s?[AP]M\b|\b[\d.]+[- ](?:hours?|minutes?|min|days?)\b"  # hours of the day, spans of time
    r"|(?m:^\s*\d{1,2}[.)] )"  # the numbers in front of a list
)
# Not the "070" and "345kV" in the name of a power line.
NUMBER = re.compile(
    r"(?<![\w.,])((?:(?<![^\s(])[-−])?\$?-?)(?!0\d)(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
    r"(\s?(?:%|percent|°F|GWh?|MWh?|gigawatts?|megawatts?|mph|W/m²))?(?![\w:])"
)


@dataclass(frozen=True)
class Quoted:
    text: str  # the way the answer writes it
    value: float  # without its sign
    places: int  # digits after the point
    unit: str

    @property
    def measure(self):
        return _measure(self.unit)

    def is_in(self, line):
        """Is it on this line: as it is, rounded, or in GW where the data has MW?"""
        return any(self._same(number) for number in self._as_written(line))

    def _as_written(self, line):
        """The line's numbers in the unit of this one. A column that doesn't name its unit may be in MW or in GW."""
        other_unit = {"GW": 0.001, "MW": 1000}
        found = []
        for measure, number in line.numbers:
            if not measure or not self.measure or measure == self.measure:
                found.append(number)
            if self.measure in other_unit and measure in ("", *other_unit) and measure != self.measure:
                found.append(number * other_unit[self.measure])
        return found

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
        digits, unit = match[2], (match[3] or "").strip() or ("$" if "$" in match[1] else "")
        if unit or "." in digits or len(digits.replace(",", "")) >= 3:
            places = len(digits.split(".")[1]) if "." in digits else 0
            text = match[0].strip()
            found.setdefault(text, Quoted(text, float(digits.replace(",", "")), places, unit))
    return list(found.values())


def _words(text):
    return set(re.findall(r"[a-z]{3,}|\d{1,2}:\d\d", text.lower()))


def _best_rows(quoted, answer, every):
    """The rows that a number may come from, best first. Those about the same thing as its sentence fit best."""
    around = _words(" ".join(piece for piece in sentences(answer["answer"]) if quoted.text in piece))
    shared = {n: len(around & line.words) for n, line in enumerate(every) if quoted.is_in(line)}
    fitting = [n for n in shared if shared[n] * 2 >= max(shared.values())]
    fitting = [n for n in fitting if every[n].has_age] or fitting  # a row that says when is worth more
    best = sorted(fitting, key=lambda n: (-shared[n], n))[:MOST_ROWS_PER_NUMBER]
    return best, len(shared) - len(best)


def origins(answer):
    """Three lists about the numbers in an answer.

    [(numbers, the line they may come from)], those that aren't in the data as written, and those that are on
    more lines than the first list shows.
    """
    every = lines(answer)
    asked = [quoted.value for quoted in numbers_in(answer["question"])]
    by_line, nowhere, more = {}, [], []
    for quoted in numbers_in(answer["answer"]):
        places, left_out = _best_rows(quoted, answer, every)
        for n in places:
            by_line.setdefault(n, []).append(quoted.text)
        if left_out:
            more.append(f"{quoted.text} ({left_out})")
        if not places and quoted.value in asked:
            nowhere.append(f"{quoted.text} (it's in the question)")
        elif not places:
            near = quoted.closest(every)
            nowhere.append(quoted.text if near is None else f"{quoted.text} (closest: {near:g})")
    return [(numbers, every[n]) for n, numbers in sorted(by_line.items())], nowhere, more


# ── The sheet ────────────────────────────────────────────────────────────────


def sheet(answer):
    """Where the answer's numbers come from, and then everything that was looked up."""
    every = lines(answer)
    if not every:
        return "The assistant looked nothing up."
    found, nowhere, more = origins(answer)
    text = ["WHERE THE ANSWER'S NUMBERS MAY COME FROM"]
    text += [f"- {' and '.join(numbers)}: {line.alone()}" for numbers, line in found]
    if more:
        text.append(f"- also on other rows, which fit the words less well: {', '.join(more)}")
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

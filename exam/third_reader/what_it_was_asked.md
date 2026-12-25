# Check 46 answers against their data

Read-only work on one file: `answers.jsonl`. Don't open anything else outside that folder. Other folders hold earlier opinions about these answers, and yours is only worth something if you haven't seen them. Don't start other workers or helpers.

An AI agent answered questions about the U.S. power grid. It looked numbers up with tools first. Find every statement in its answers that is false or misleading according to the raw data it was given.

Each line of the file is one answer: `id`, `question`, `asked_at` (when it was asked, UTC), `looked_up` (each look-up with `tool`, `input` and the raw `output`) and `answer` (what the person saw). The agent's tools changed at some point, so there are two kinds. Use exactly the same standard for both.

- **Without "age" in the outputs:** times written as "2026-12-24T07:00" are UTC, even though nothing says so. Prices carry their time as milliseconds since 1970, also UTC. Some tools return no time at all. If the age of a number can't be known from the output, don't count "currently" as wrong for that alone.
- **With "age" in the outputs:** each reading comes with "time" (the region's own clock, with its zone), "time_utc" and "age". The three belong together. "hour_ending" and demand hours name the end of the hour. Results carry "notes" for the agent, which are part of what it was told. Battery and pumped storage is reported apart from generation.

An hour's generation in MWh is the same number as its average MW. 1 GW is 1,000 MW.

Judge an answer against the tool output, not against the real world, except where it claims something that no tool returned.

## What to check

For every one of the 46 answers, check each figure, date, clock time, time zone, "highest/lowest/largest", "above/below", "same time", "currently/latest", every explanation, and any claim that something does or doesn't exist.

Do the arithmetic with a script wherever there is any: ages (`asked_at` minus the time of the reading), time zone conversions, totals, ranks. Find the reading behind each quoted figure and look up its time. Don't assume it.

Mark each problem as one of:

- **WRONG**: a reader would believe something false
- **ARGUABLE**: careless or incomplete, but a fair reader would not be misled, or it can be defended

And say what it is about: **time** (how old a number is, its date, its clock time or its time zone, or two times mixed up) or **other**.

## What to write

Two CSV files in the same folder. Quote every field.

1. `problems.csv` with the header `id,mark,about,said,data_says` and one row per problem. `said` is the exact words from the answer. `data_says` is what the data says, with the raw value and its time.
2. `verdicts.csv` with the header `id,verdict` and exactly 46 rows: WRONG if the answer has at least one WRONG, otherwise ARGUABLE if it has at least one of those, otherwise FINE.

Finish with one line: how many of each. No other report is needed.

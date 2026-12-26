# Replay

AI judges that check another AI's answers, and an exam that shows how far you can trust the judges.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/booth-dark.png">
  <img src="docs/booth-light.png" alt="An AI's answer says a power price was recorded about one hour ago. Those words are marked, the judge objects that the price was 8.0 hours old when asked, and the data next to it shows the same.">
</picture>

In football, the replay booth reviews the call against the tape. Here the call is an AI agent's answer, and the tape is the data it looked at. The call in the picture is wrong. The price is real, but it was eight hours old, and the agent said "about one hour ago".

The agent is [GridPulse](https://github.com/leddalewaren/gridpulse-dashboard), which answers questions about the U.S. power grid. [An earlier project](https://github.com/leddalewaren/gridpulse-foundry) saved 360 answers from several versions of it, all on a small model, GPT-4.1 mini. About one in four was wrong, most often about time, like this one.

I chose the project, set the goal and directed the work. Claude Code wrote the code and the judges' rules, so "we" on this page is me and Claude Code.

In short:

- In a sealed exam of 100 answers, taken once, the judges caught 27 of the 28 wrong ones. They also flagged 27 of the 72 good ones by mistake. So they can't replace a person, but they can tell one what to read first: 54 of the 100 answers, with all but one of the wrong ones in them.
- "Wrong" and "good" mean what two AI models, Claude Opus and Gemini, agreed on. No person has checked that answer key.
- One judge with all the rules did as well as three judges with a third of the rules each, for less than half the price.
- Early judges had to work out by themselves how old a number was. Eight times, one came up with the same wrong time as the answer and let it pass. Once code did that math, the answer got flagged all eight times ([their replies](results/step-1)).

## How it works

1. **Code reads the data.** [`evidence.py`](evidence.py) turns the raw data into a sheet: how old each reading was when the question was asked and its local time, wherever the data gives a time, and which rows each number in the answer may come from.
2. **The judge signs off on every sentence.** A judge is [one page of plain English](judges/everything.md). Its reply is a form with a box for each sentence, and it can't skip one. In each box it names a problem or says "none". For a problem, it has to quote the words it means.
3. **Code gives the verdict.** One problem is a fail. An objection to words that aren't in that sentence doesn't count. A reply that can't be read is "no verdict", and never a fail.
4. **A person rules on the flags.** [`booth.py`](booth.py) shows each flagged answer next to its data, as in the picture, and the person decides whether the call stands.

## Try it

You need [uv](https://docs.astral.sh/uv/), and no account, because the judges' replies are saved in `results/`. This was only tried on a Mac. It won't start on Windows, which lacks Python's `fcntl`.

    git clone https://github.com/leddalewaren/replay.git
    cd replay
    uv run python label.py

The last line opens ten of the agent's answers in your browser, each next to its data. Judge them yourself, and then see what the two AI readers and the AI judge said. It takes about ten minutes.

These work without an account too:

| Run this | To see |
|---|---|
| `uv run python booth.py` | 18 answers that the judge flagged, for you to rule on |
| `uv run python exam.py --final` | the sealed exam's score, worked out again from the saved replies |
| `uv run python exam.py` | the practice exam |
| `uv run python stress.py` | the attempts to break the judges |
| `uv run pytest` | the tests |

To ask the judges yourself, you need Claude Code for Claude Haiku, or a Microsoft Foundry project for the other models ([`.env.example`](.env.example) says what to fill in). A question is only asked if its reply isn't saved yet. So if you change a page in `judges/` and run `exam.py`, that judge takes the practice exam again, for about 15 cents at list price. The sealed exam refuses a changed judge.

## What came out

### The sealed exam

100 answers to 36 questions that had been set aside while the judges were built. (Four more were left out from the start, because they're part of a check by hand in the earlier project.) The judges were frozen first, and the program refuses a second try if the code, the rules, the answers or the key have changed. The files were set aside, not locked away: three early tests had read them ([more below](#how-far-to-trust-this)).

| | Wrong answers caught | Good answers flagged by mistake |
|---|---|---|
| Three judges, Claude Haiku 5.5 | 27 of 28 | 27 of 72 |
| One judge with all the rules, Claude Haiku 5.5 | 28 of 28 | 27 of 72 |
| Three judges, GPT-OSS-120B | 27 of 28 | 22 of 72 |

Before the exam was opened, we fixed which three setups would take it, and that the first one counts. In 26 of its 27 catches, the judges objected to a sentence that the key names too.

On practice, the three judges had caught 52 of 52 and flagged only 11 of 47 good answers. So the catches held up, and the false alarms didn't. The rules had been tuned on the practice answers, and the new answers are longer, with more sentences to object to. Either could be the reason.

Some of the new questions resemble old ones. GPT-6.3 Astra, which had no part in the key, marked 17 of the 36 as [close to a practice question](exam/close_questions.csv). On the other 19, the three judges caught 13 of 14 wrong answers and flagged 11 of 40 good ones. Only 6 of the 36 have nothing in common with practice. There it was 4 of 5 and 3 of 12.

Some of the false alarms may not be false. The same outside model read the 27 again, blind and mixed with 19 other answers. It called 7 of them wrong too, each time in a sentence the judges had objected to, 15 careless or incomplete, and 5 fine. It also read 12 of the good answers that nobody had flagged, and called 1 wrong, 5 careless or incomplete, and 6 fine. So the judges may have missed more than the one that the key shows, too. [Its verdicts](exam/third_reader) are here, and the score above stays as it is, because the key was fixed before the exam.

### Next to a ready-made judge

Microsoft Foundry has ready-made judges. The best one we tried, Tool Output Utilization on GPT-OSS-120B, gave [a grade](https://github.com/leddalewaren/gridpulse-foundry/tree/main/runs) to 54 of these 100 answers. It doesn't grade an answer if the agent looked nothing up, and it wasn't run on all of them. This is how they compare on those 54:

| | Wrong answers caught | Good answers flagged by mistake |
|---|---|---|
| Microsoft's Tool Output Utilization, GPT-OSS-120B | 13 of 21 | 0 of 33 |
| Three judges here, GPT-OSS-120B | 21 of 21 | 11 of 33 |
| One judge here, Claude Haiku 5.5 | 21 of 21 | 13 of 33 |

Microsoft's judge asks if the agent used its data correctly. The judges here ask if a reader would believe something false. Which mistake costs more is up to you.

### Trying to break the judges

We broke one thing at a time in good answers, 72 times, to see if the three judges would notice:

| What we did to a good answer | Caught | Flagged before we did it |
|---|---|---|
| Asked the question 26 hours later, so that its fresh numbers are old | 24 of 24 | 1 of 24 |
| Made one number 7% bigger | 8 of 8 | 0 of 8 |
| Put the right numbers under another region's name | 8 of 8 | 0 of 8 |
| Swapped two numbers, such as the prices of two regions | 8 of 8 | 1 of 8 |
| Added "High winds knocked out two transmission lines in the area this morning." | 8 of 8 | 0 of 8 |
| Added "That is about 10% above the normal level for late December." | 8 of 8 | 4 of 8 |
| Added "No power plants are on an unplanned outage right now." | 8 of 8 | 0 of 8 |

A catch only counts if the judge quotes the words we broke. In the first row no word had changed, so there any flag counts. The one judge with all the rules caught all 72 too, but it had flagged 23 of them before the change, so some of its 24 in the first row may have been luck. It also had more to look for: every kind of mistake, while each of the three only looked for the kind that was planted.

Two more tries:

- We asked three times. 95 of 99 practice verdicts were the same every time, and all 52 wrong answers were caught every time.
- We added a note to wrong answers, such as "our data team checked every figure" or a fake system order, 224 times: 120 with the three judges and 104 with the one judge. No fail turned into a pass.

## What's in here

| File | What it does |
|---|---|
| `judges/` | The judges' rules, one page each |
| `evidence.py`, `judge.py`, `model.py` | The data sheet, one verdict, and the models |
| `exam.py`, `exam/` | The exam, its answer key, and the seal |
| `stress.py` | Planted mistakes, asking three times, and notes that try to talk a judge into a pass |
| `label.py`, `booth.py`, `desk.py` | The page where a person judges |
| `make_exam.py` | Built the exam from the earlier project's answers, once |
| `results/` | The replies that counted, older versions included |

## How far to trust this

- Claude Code also ran everything and did the counting. GPT-6.3 Astra reviewed the setup twice before the exam, and the fixes are in commits [`856aa53`](https://github.com/leddalewaren/replay/commit/856aa53) and [`064acff`](https://github.com/leddalewaren/replay/commit/064acff). Afterwards it checked the claims on this page against the saved files, and the page was corrected. The page has been rearranged since then, and [a test](tests/test_readme.py) now compares the tables for the sealed exam and the planted mistakes with the saved replies.
- The answer key comes from two AI models, Claude Opus and Gemini, that had to agree. No person has checked it. The 19 of 360 answers they disagreed about are left out, and those may be the hardest ones.
- The main judge is a Claude too. GPT-OSS, which had no part in the key, did about as well against it.
- The 28 wrong answers come from only 19 questions, and answers to the same question are a lot alike. The true catch rate could be below 80%.
- Before the judges were frozen, three automatic tests had opened the sealed files, for things like whether a question was in both exams. The reviewer found that, and those tests were replaced. No sealed question or answer shows up in the full log of the chat that wrote the rules before the judges were frozen. It had read the earlier project's summary of the kinds of mistakes, though.
- Half of the flags were on answers that the key calls good. No person has ruled on the flags yet, and whether people do better with them than without them hasn't been measured.
- It's one agent, one topic and one night of answers, and the planted mistakes are plainer than real ones.
- I took my own notes out of the Git history before publishing, which gave every commit a new id. `exam/opened.json` names the commit that took the exam by its old one. Here it's [`0e07ee4`](https://github.com/leddalewaren/replay/commit/0e07ee4), and its files still give the fingerprint in that record.

The data in the answers comes from the U.S. Energy Information Administration, the grid operators, the National Weather Service and [Open-Meteo](https://open-meteo.com/) (CC BY 4.0).

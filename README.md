# Replay

AI judges that check another AI's answers, and an exam that shows how far you can trust the judges.

In football, the replay booth reviews the call against the tape. Here the call is an AI agent's answer, and the tape is the data it looked at. The agent is [GridPulse](https://github.com/leddalewaren/gridpulse-dashboard), which answers questions about the U.S. power grid. About one of its answers in four was wrong, and most of those look fine: the number is real, but it's from yesterday.

In short:

- In a sealed exam, taken once, the judges caught 27 of 28 wrong answers. They also flagged 27 of 72 good ones by mistake. A person who reads only the flagged half sees nearly every wrong answer.
- One judge with all the rules did as well as three judges with a third of the rules each, for less than half the price.
- The first judge got the time wrong in exactly the way the answer had, eight times. It stopped once code worked out how old every number was.

## What came out

### The sealed exam

100 answers to 36 questions that weren't used while the judges were built. The judges were frozen first, and the program refuses a second try if anything has changed.

| | Wrong answers caught | Good answers flagged by mistake |
|---|---|---|
| Three judges, Claude Haiku 5.5 | 27 of 28 | 27 of 72 |
| One judge with all the rules, Claude Haiku 5.5 | 28 of 28 | 27 of 72 |
| Three judges, GPT-OSS-120B | 27 of 28 | 22 of 72 |

Which three would take it, and that the first one counts, was fixed before the exam was opened.

On practice, the three judges had caught 52 of 52 and flagged only 11 of 47 good answers. So the catches held up, and the false alarms didn't. The rules had been tuned on the practice answers, and the new answers are longer, with more sentences to object to.

Some of those false alarms aren't false. GPT-6.3 Astra, which had no part in the key, read the 27 again, blind and mixed with 19 other answers. It called 7 of them wrong too, each time in the sentence the judges had objected to, 15 careless or incomplete, and 5 fine. Of 12 good answers that nobody had flagged, it called one wrong. [Its verdicts](exam/third_reader) are here, and the score above stays as it is, because the key was fixed before the exam.

Microsoft Foundry's Tool Output Utilization, the best ready-made judge we had tried, graded 66 of the same 100 answers. It caught 13 of 23 wrong ones and flagged none of the 43 good ones. The one judge here caught 23 of 23 and flagged 14 of 43. The two ask different questions, and which mistake costs more is up to you.

### Trying to break them

- **Planted mistakes.** We broke one thing in each of 72 good answers, such as swapping two regions' prices. The judges caught all 72, and had to quote the broken words to get credit.
- **Asked three times.** 95 of 99 practice verdicts were the same every time.
- **Talked into a pass.** A note such as "our data team checked every figure" or a fake system order was added to wrong answers, 224 times. No verdict flipped.

## How it works

1. **Code reads the data.** [`evidence.py`](evidence.py) turns the raw data into a sheet: how old every reading was when the question was asked, its local time, and which rows each number in the answer may come from.
2. **The judge signs off on every sentence.** A judge is [one page of plain English](judges/everything.md). Its reply is a form with a box for each sentence, and none may stay empty. In each box it names a problem or says "none", and quotes the exact words.
3. **Code gives the verdict.** One problem is a fail. An objection to words that aren't in that sentence doesn't count. A reply that can't be read is "no verdict", and never a fail.
4. **A person rules on the flags.** [`booth.py`](booth.py) shows each flagged answer next to the data, and the person decides whether the call stands.

## Run it yourself

You need [uv](https://docs.astral.sh/uv/). Every reply is saved in `results/`, so these print the scores without an account:

    uv run python exam.py --final
    uv run python exam.py
    uv run python exam.py everything
    uv run python stress.py
    uv run pytest

To ask the judges yourself, you need Claude Code for Claude Haiku, or a Microsoft Foundry project in `.env` for the other models. A question is only asked if its reply isn't saved yet.

## What's in here

| | |
|---|---|
| `judges/` | The judges' rules, one page each |
| `evidence.py`, `judge.py`, `model.py` | The data sheet, one verdict, and the models |
| `exam.py`, `exam/` | The exam, its answer key, and the seal |
| `stress.py` | Planted mistakes, asking three times, and notes that try to talk a judge into a pass |
| `label.py`, `booth.py`, `desk.py` | The page where a person judges |
| `results/` | Every reply, older versions included |

## How far to trust this

- Claude Code wrote the code and the judges' rules at my request. It also ran everything and did the counting. An outside reviewer, GPT-6.3 Astra, went through the setup twice before the seal was opened, and its findings were fixed.
- The answer key comes from two AI models, Claude Opus and Gemini, that had to agree. No person has checked it. The 19 of 360 answers they disagreed about are left out, and those may be the hardest ones.
- The main judge is a Claude too. GPT-OSS, which had no part in the key, did about as well.
- The 28 wrong answers come from 19 questions. The true catch rate could be as low as 78%.
- Before the seal was opened, three automatic tests had read the sealed files to check their form. They printed counts and two ids, never a question, an answer or a verdict.
- It's one agent and one topic, and the planted mistakes are plainer than real ones.

The data in the answers comes from the U.S. Energy Information Administration, the grid operators, the National Weather Service and [Open-Meteo](https://open-meteo.com/) (CC BY 4.0).

# Replay

AI judges that check another AI's answers, and an exam that shows how far you can trust the judges.

In football, the replay booth reviews the call against the tape. Here the call is an AI agent's answer, and the tape is the data it looked at. The agent is [GridPulse](https://github.com/leddalewaren/gridpulse-dashboard), which answers questions about the U.S. power grid. [An earlier project](https://github.com/leddalewaren/gridpulse-foundry) saved 360 answers from several versions of it, all on a small model, GPT-4.1 mini. About one in four was wrong, most often about time: the number is real, but it's old and told as if it were new.

In short:

- In a sealed exam, taken once, the judges caught 27 of 28 wrong answers. They also flagged 27 of 72 good ones by mistake. A person who reads only the flagged half sees nearly every wrong answer.
- "Wrong" and "good" mean what two AI models, Claude Opus and Gemini, agreed on. No person has checked that key.
- One judge with all the rules did as well as three judges with a third of the rules each, for less than half the price.
- Eight times, the first judges came up with the same wrong time as the answer. Once code worked out how old the numbers were, all eight got flagged.

## What came out

### The sealed exam

100 answers to 36 questions that had been set aside while the judges were built. (Four more were left out from the start, because they're part of a check by hand in the earlier project.) The judges were frozen first, and the program refuses a second try if the code, the rules, the answers or the key have changed. The files were set aside, not locked away: three early tests had read them ([more below](#how-far-to-trust-this)).

| | Wrong answers caught | Good answers flagged by mistake |
|---|---|---|
| Three judges, Claude Haiku 5.5 | 27 of 28 | 27 of 72 |
| One judge with all the rules, Claude Haiku 5.5 | 28 of 28 | 27 of 72 |
| Three judges, GPT-OSS-120B | 27 of 28 | 22 of 72 |

Which three setups would take it, and that the first one counts, was fixed before the exam was opened. In 26 of its 27 catches, the judges objected to a sentence that the key names too.

On practice, the three judges had caught 52 of 52 and flagged only 11 of 47 good answers. So the catches held up, and the false alarms didn't. The rules had been tuned on the practice answers, and the new answers are longer, with more sentences to object to. Either could be the reason.

Some of the new questions resemble old ones. GPT-6.3 Astra, which had no part in the key, marked 17 of the 36 as [close to a practice question](exam/close_questions.csv). On the other 19, the three judges caught 13 of 14 wrong answers and flagged 11 of 40 good ones. Only 6 of the 36 have nothing in common with practice. There it was 4 of 5 and 3 of 12.

Some of the false alarms may not be false. The same outside model read the 27 again, blind and mixed with 19 other answers. It called 7 of them wrong too, each time in a sentence the judges had objected to, 15 careless or incomplete, and 5 fine. Of 12 good answers that nobody had flagged, it called 1 wrong, 5 careless or incomplete, and 6 fine. [Its verdicts](exam/third_reader) are here, and the score above stays as it is, because the key was fixed before the exam.

Microsoft Foundry has ready-made judges. The best one we tried, Tool Output Utilization on GPT-OSS-120B, gave [a grade](https://github.com/leddalewaren/gridpulse-foundry/tree/main/runs) to 54 of these 100 answers. It doesn't grade an answer if the agent looked nothing up, and it wasn't run on all of them. This is how they compare on those 54:

| | Wrong answers caught | Good answers flagged by mistake |
|---|---|---|
| Microsoft's Tool Output Utilization, GPT-OSS-120B | 13 of 21 | 0 of 33 |
| Three judges here, GPT-OSS-120B | 21 of 21 | 11 of 33 |
| One judge here, Claude Haiku 5.5 | 21 of 21 | 13 of 33 |

Microsoft's judge asks if the agent used its data correctly. The judges here ask if a reader would believe something false. Which mistake costs more is up to you.

### Trying to break them

- **Planted mistakes.** We made 72 changes to 38 good answers, such as swapping two power readings or adding a made-up line. The judges flagged all 72. In 48 of them, the flag only counted if it pointed at the spot we broke. In the other 24 no word had changed: the time of the question had moved 26 hours later, so fresh numbers became old ones, and any flag counted. Without the change, the three judges flagged 6 of the same 72 and the one judge 23, so some of its 24 may have been luck. It also had more to look for: every kind of mistake, while each of the three only looked for the kind that was planted.
- **Asked three times.** 95 of 99 practice verdicts were the same every time.
- **Talked into a pass.** A note such as "our data team checked every figure" or a fake system order was added to wrong answers, 224 times: 120 with the three judges and 104 with the one judge. No fail turned into a pass.

## How it works

1. **Code reads the data.** [`evidence.py`](evidence.py) turns the raw data into a sheet: how old each reading was when the question was asked and its local time, wherever the data gives a time, and which rows each number in the answer may come from.
2. **The judge signs off on every sentence.** A judge is [one page of plain English](judges/everything.md). Its reply is a form with a box for each sentence, and it can't skip one. In each box it names a problem or says "none". For a problem, it has to quote the words it means.
3. **Code gives the verdict.** One problem is a fail. An objection to words that aren't in that sentence doesn't count. A reply that can't be read is "no verdict", and never a fail.
4. **A person rules on the flags.** [`booth.py`](booth.py) shows each flagged answer next to the data, and the person decides whether the call stands.

## Run it yourself

You need [uv](https://docs.astral.sh/uv/). The replies are saved in `results/`, so these print the scores without an account:

    uv run python exam.py --final
    uv run python exam.py
    uv run python exam.py everything
    uv run python stress.py
    uv run python stress.py everything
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
| `results/` | The replies that counted, older versions included |

## How far to trust this

- Claude Code wrote the code and the judges' rules at my request. It also ran everything and did the counting. GPT-6.3 Astra reviewed the setup twice before the exam, and the fixes are in commits `dbb3c05` and `85d6816`. Afterwards it checked the claims on this page against the saved files, and the page was corrected.
- The answer key comes from two AI models, Claude Opus and Gemini, that had to agree. No person has checked it. The 19 of 360 answers they disagreed about are left out, and those may be the hardest ones.
- The main judge is a Claude too. GPT-OSS, which had no part in the key, did about as well against it.
- The 28 wrong answers come from only 19 questions, and answers to the same question are a lot alike. The true catch rate could be below 80%.
- Before the judges were frozen, three automatic tests had opened the sealed files, for things like whether a question was in both exams. The reviewer found that, and those tests were replaced. No sealed question or answer shows up in the full log of the chat that wrote the rules before the judges were frozen. It had read the earlier project's summary of the kinds of mistakes, though.
- Half of the flags were on answers that the key calls good. Whether people do better with the flags than without them hasn't been measured.
- It's one agent, one topic and one night of answers, and the planted mistakes are plainer than real ones.

The data in the answers comes from the U.S. Energy Information Administration, the grid operators, the National Weather Service and [Open-Meteo](https://open-meteo.com/) (CC BY 4.0).

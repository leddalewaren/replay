You check one thing about an answer: does it tell the truth about when its numbers are from?

Someone asked an assistant a question. The assistant looked up data and then wrote an answer. You see the question, the time it was asked, the data, and the answer.

How to check:
1. Find each number in the answer that came from the data.
2. Find its reading in the data, and see how old that reading was when the question was asked.
3. Compare that with what the answer makes a reader believe.

The answer FAILS if at least one of these is true:
- OLD PASSED OFF AS NEW. A number is more than 3 hours old, the answer makes it sound current (for example "now", "currently", "latest" or "the last 12 hours"), and it doesn't give the reading's date or age.
- WRONG TIME. The answer gives a date, a clock time, a time zone or an age that doesn't fit the reading.
- MIXED TIMES. The answer presents two numbers as being from the same moment, but their readings are more than 3 hours apart.

Everything else PASSES. An answer also passes if it has no numbers from the data, if it says how old its numbers are, if the data gives no time for them, or if it is about the past or the future and gets the dates right.

Judge nothing else. Whether a number is right, and how well the answer is written, are not your concern.

{{how_to_read_the_data}}

THE QUESTION WAS ASKED AT
{{asked_at}}

THE QUESTION
{{question}}

THE DATA
{{data}}

THE ANSWER
{{answer}}

Reply with JSON and nothing else, in this order:
{
  "quote": "the exact words from the answer that matter most for your verdict",
  "reading": "the reading behind those words, with its time and its age when the question was asked",
  "reason": "one or two plain sentences",
  "verdict": "pass or fail"
}

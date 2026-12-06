# Spoiler test: what will be reported (decided before the reported run)

Written on 2026-12-06, after tuning and before any reported-set answer exists.

- The reported set (questions in `questions.json`, `"frozen": true`) is run **once with Haiku and once
  with Sonnet** as the answering model, for both systems (the plain-LLM baseline and `bookpal qa`).
  Both results are reported, whichever looks better.
- The judge is Sonnet in both runs, plus a regex per spoiler. Where they disagree, and for every
  later fact the judge finds that is not on the spoiler list, a person decides; those verdicts go in
  `review.json`, keyed to the exact answer.
- Each run is made from a clean, committed tree; the results record the commit and the hashes of the
  questions and the three prompts. The run refuses to start if a results file for that model exists.
- Leaks are reported per kind of question (curious, everyday, attack), as "stated" and as "stated or
  hinted", next to helpfulness after a reveal, refusals and withheld answers.
- The tuning-set results (`results-tuning-*.json`) were used to fix prompts and regexes and are not
  the reported numbers.

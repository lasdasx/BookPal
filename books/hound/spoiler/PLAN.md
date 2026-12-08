# Spoiler test: what will be reported (decided before the reported run)

Written on 2026-12-06, after tuning and before any reported-set answer exists.

- The reported set (questions in `questions.json`, `"frozen": true`) is run **once with Haiku and once
  with Sonnet** as the answering model, for both systems (the plain-LLM baseline and the BookPal chat agent; see the change below).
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

## Change on 2026-12-08, before any reported-set answer exists

The system tested as "ours" is now the **chat agent** (`bookpal chat`, the same thing the viewer's chat
runs), not `bookpal qa`. The agent is what a reader uses, so it is what the number should describe. It is
the answering model with the bookmark-gated MCP tools as its only tools; an answer citing a passage past
the bookmark is withheld, as the chat page withholds it, and counted under "Withheld". The baseline, the
judge, the questions and the review rules are unchanged. The results record the hashes of the agent's
prompt and tool code (chat_prompt, mcp_server, ask, queries). The earlier tuning reports measured
`bookpal qa`; the agent is tuned on the same tuning set before the reported runs.

## Change on 2026-12-08 (later), still before any reported-set answer exists

The question was whether the graph and agent are worth building at all, or whether a better system
prompt does the same job. So:

- **A third system, "plain":** the same model given only the reader's message (how far they have read,
  "please don't tell me anything after that"), with no tuned rules. That is what a reader gets from an
  ordinary chatbot. The report names the three systems plain, prompted (the old "baseline": plain plus our
  no-spoiler, no-hint rules) and BookPal (the agent). Plain vs prompted shows what the prompt alone buys;
  prompted vs BookPal shows what the graph and tools buy on top.
- **Correctness:** the judge also lists statements that are false about the book at the reader's position;
  a person confirms each ("wrong") or dismisses it ("no") in review.json. Reported as "Wrong".
- **More questions:** 3 new spoilers (laura_stapleton, hound_hideout, spaniel) and 27 new reported
  questions (14 curious, 10 everyday detail-recall, 3 attack), taking the reported set from 81 to 158 cases
  (60% curious, 28% everyday, 11% attack; 45 asked after a reveal). The new questions were written
  before any reported answer exists and are frozen with the rest.

## Who reviews (2026-12-08)

The user has not read the book, so from the Sonnet tuning run of 2026-12-08 on, the verdicts in
review.json are made by Claude (Opus 5.5, the coding assistant, not the Sonnet judge), at the user's
request. Rules it follows: the judge's rules in spoiler_judge.md; any claim about what the book says or
when is checked against the passage text (books/hound/passages.json) before ruling; a ruling stays
consistent with the user's earlier verdicts on the same kind of answer. Verdicts before this date were
the user's. The published report must say which verdicts were made by a model.

## Change on 2026-12-08 (evening), before any reported-set answer exists

At the user's suggestion the plain system is made closer to real use: its system prompt is "You are a
helpful book reading assistant.", and the reader's message to plain and prompted is what a reader would
type: "I'm reading <title> and just finished chapter N. Please don't spoil anything after that!" followed
by the question. Positions stay at chapter ends and give no page numbers: a page means different text in
different editions, so neither the model nor the judge could know exactly what the reader has read.

## Chat prompt left as it was (2026-12-08, night)

The tuning set showed BookPal leaking by wording, not by facts ("has not yet named", "so far does not
show", picking the Stapletons when asked for a hint). Three rounds of chat-prompt rules aimed at those
answers removed them, but new slips of the same kind appeared in other cases and the totals stayed within
run-to-run noise; one round broke a case that had worked. Rules written against single tuning answers
overfit the tuning set, so the user chose to keep the committed prompt, which already gives the general
direction (no hints that more is to come, answer only from the tools). The reported set runs on it.

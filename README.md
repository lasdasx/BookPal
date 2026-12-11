# BookPal

**A reading companion that cannot spoil your book, because the database itself will not return anything you have not read yet.**

Set a bookmark in a novel. Ask who someone is, how two people are connected, or what you missed, and get an answer
with the passage that proves it. Every fact in the graph is stamped with the place in the book where the reader first
learns it, and **Relate enforces the bookmark inside the query**, not in a prompt. The demo book is
*The Hound of the Baskervilles*. You can add your own EPUB.

`relate` · `relate-neo4j-hackathon`

**Live demo: https://bookpal.lasdasx.com**  (**Explore the graph** is open to everyone: who-is, connections, recap and search, answered by Relate in your browser. The chat, **Ask BookPal**, asks for an access code that is given in the Devpost submission.)

**Demo video (1:51): https://www.youtube.com/watch?v=2O2w-982L10**

| Chapter 9: how are Stapleton and Sir Henry connected? | Chapter 15: a new path, through Rodger Baskerville |
|---|---|
| ![Connections at chapter 9](docs/connect-ch9.png) | ![Connections at chapter 15](docs/connect-ch15.png) |

*The same question at two bookmarks. Relate checks every hop against the bookmark, so the "son of" link revealed in
chapter 15 cannot appear at chapter 9. Each step quotes the passage it comes from.*

---

## Use case

**The reader:** someone coming back to a long novel after a break, or a book-club member who is behind the others.

**The problem:** "who is this again?" is the most common question a reader has, and the hardest one to ask. A web
search spoils the book. A chatbot knows how famous books end, and "please don't spoil it" is only a request: the
model decides what counts as a spoiler on every answer, and it gets it wrong. In our test, a plain chatbot leaked on
22 of 56 questions with Haiku and 10 of 23 with Sonnet (tables below).

**The relationships that matter** are the ones that *change while you read*:

- Miss Stapleton is introduced as Stapleton's **sister**. Many chapters later, she is his **wife**. Both are true
  in the book, at different bookmarks. At chapter 9 the graph says "sister of". At chapter 15 it says "wife of" and shows
  "sister of" as *believed earlier, later overturned*.
- "The stranger on the moor" and "Sherlock Holmes" are two nodes until the reveal, then the same person.
- Stapleton and Sir Henry are linked through Sir Charles at chapter 9. By chapter 15 there is a shorter, darker path:
  Stapleton is the son of Rodger Baskerville, who is Henry's uncle.

A graph is the natural way to hold this, because the answer to "how are these two connected?" depends on *which edges
exist at your bookmark*.

## How it uses Relate

- **Mode: single file.** Each book is one Relate store, [`books/hound/book.rl`](books/hound/book.rl) (8.7 MB).
- **Why this mode:** a book is built once and then only read, so one file you can commit, copy and inspect is the right
  size. A judge can open it without starting a server or installing a service, and the app opens it read-only. A
  directory store would have added nothing, and an in-memory graph would disappear when the app stops. The browser is
  the one place that is in memory: Relate's WebAssembly build loads the same graph into a tab (see below).
- **What the graph models:** about 1,000 nodes and 3,800 relationships for the Hound.

```
(:Book)-[:HAS_CHAPTER]->(:Chapter)-[:HAS_PASSAGE]->(:Passage)-[:NEXT]->(:Passage)      341 passages, with 384-d embeddings
(:Passage)-[:MENTIONS]->(:Entity)                          71 entities: 33 characters, 24 places, 7 items, 5 organisations, 2 animals
(:Entity)-[:RELATED_TO {type, revealed_at, superseded_at, passage}]->(:Entity)        90 relationships
(:Entity)-[:SAME_AS {revealed_at, passage}]->(:Entity)                                identity reveals
(:Fact)-[:ABOUT]->(:Entity)   (:Fact)-[:EVIDENCED_BY]->(:Passage)   (:Fact)-[:CLAIMED_BY]->(:Entity)
                                                           576 facts: 160 facts, 178 events, 238 claims
```

### The idea: a bookmark is a graph query

Every node and relationship a reader learns about carries `revealed_at`, the number of the passage where the book
first shows it. Anything the book later overturns also carries `superseded_at`. A bookmark `$b` sees an item when
`revealed_at <= $b AND (superseded_at IS NULL OR superseded_at > $b)`. All of BookPal's reading features are Cypher
queries with that filter. The complete set is one file, [`bookpal/queries.cypher`](bookpal/queries.cypher).

What Relate does in BookPal, and why it matters:

| Relate feature | Where BookPal uses it |
|---|---|
| **Property filters on relationships, inside the traversal** | `connect_paths` finds paths of up to 3 hops of `RELATED_TO\|SAME_AS`, and the gate is applied to *every hop and every node on the path*. A link revealed in chapter 15 cannot appear in a path asked for at chapter 9. |
| **Variable-length paths and `shortestPath`** | "How are X and Y connected?", with a fallback that finds the shortest chain of facts when no relationship links them. |
| **Vector search in the same graph** | Passages hold 384-d vectors and `search` ranks them by cosine similarity, restricted to `p.order <= $bookmark`. The same store gives "closest in meaning" and the graph facts. |
| **Embedded, in process** | The terminal tool, the web server and the spoiler test open `book.rl` as a library. No database server is started. |
| **WebAssembly build** | The browser viewer runs Relate in a Web Worker: it loads `graph.json` (Relate's own JSON snapshot of `book.rl`, made with `relate clone --to-snapshot-format json`) in about a second and runs **the same `queries.cypher`** as the Python side. |
| **MCP** | `bookpal mcp` is an MCP server whose bookmark is fixed when it starts. See below for why we wrote our own instead of using Relate's. |
| **Single-file store** | One committed `.rl` file per book. |

### Two gates, and an agent that cannot read ahead

1. **The Cypher gate.** Every query filters on the bookmark, as above.
2. **A second check in code.** After every query, `check_gate` walks the whole result. If any `revealed_at` or
   `superseded_at` is past the bookmark, it raises `SpoilerError` and nothing is returned. This catches a query
   that forgot the filter.
3. **The agent has no way around either.** Relate's own MCP server offers a raw `read_cypher` tool, which would let
   a model query past the bookmark. BookPal's MCP server instead exposes seven narrow, read-only tools (`reading_position`, `who_is`,
   `connect`, `recap`, `character_map`, `search`, `read_passage`). None of them takes a bookmark, because it is set once when the server starts.
   The chat agent has *only* these tools: no web, no files, no shell.
4. **The final answer is checked too.** An answer that cites a passage past the bookmark is withheld. Streaming
   works a sentence at a time, and each sentence is released only if it passes.

### The graph is built automatically, with no hand edits

`fetch → split → embed → extract (per chapter, Haiku) → verify (Sonnet) → load into Relate`. A separate verifier model
reads each chapter again and checks every extracted item against the text. It can only *support*, *correct* or
*drop* an item. For the Hound it checked 667 items: 652 supported, 14 corrected, 1 dropped. There is no overrides
file, and nobody edits the graph by hand. `bookpal add yourbook.epub` runs the same pipeline on your own book.

## Try it in two minutes

**Without any key (Relate only).** The terminal tool answers from the graph with no model. Compare one reveal at two
bookmarks:

```sh
uv run bookpal ask hound who-is "Miss Stapleton" --chapter 9    # "sister of" Stapleton
uv run bookpal ask hound who-is "Miss Stapleton" --chapter 15   # "wife of"; "sister of" is listed as overturned at ¶253
uv run bookpal ask hound connect Stapleton "Sir Henry" --chapter 9
uv run bookpal ask hound connect Stapleton "Sir Henry" --chapter 15
```

At chapter 15 the connection has a path that does not exist at chapter 9, and every step shows the quote it comes
from, marked "✓ before your bookmark":

```
$ bookpal ask hound connect Stapleton "Sir Henry" --chapter 15
 2. Mr. Stapleton → Rodger Baskerville → Henry Baskerville
    Mr. Stapleton —son of→ Rodger Baskerville
      › He was a son of that Rodger Baskerville, the younger brother of Sir Charles, who fled with a sinister
        reputation to South America…  (ch 15 ¶322, ✓ before your bookmark)
    Rodger Baskerville —uncle of→ Henry Baskerville
      › The only other kinsman whom we have been able to trace was Rodger Baskerville…  (ch 3 ¶42, ✓ before your bookmark)
```

The same command with `--chapter 9` does not show that path, because the "son of" link does not exist yet.

**In the web page, no key needed.** The page has a bookmark, a character map and, side by side in the right-hand panel,
two ways to read:

- **Explore the graph** (no model, works for everyone, including the live demo): *Who is this?* (click a person on the
  map, type a name and pick from the suggestions, or press Enter), *Connections* (pick two people, the path is drawn on
  the map and every step quotes the passage), *Recap* (what happened since any chapter) and *Find* (search by meaning and
  by exact words). These are the same Relate queries as the terminal commands above, run in your browser by Relate's
  WebAssembly build.
- **Ask BookPal** (the chat): ask in plain words and an agent looks things up with the gated tools. The live demo asks
  for an access code; a local copy needs Claude Code or an OpenRouter key (see [Setup](#setup-and-run)). Its answers
  carry the same who-is, connection and recap cards.

**The map shows the connected data, not just people.** People are dots, joined by the relationships in force at your
bookmark. The facts in the graph are drawn too, as gold diamonds joined to everyone each fact is about:

- Select someone in *Who is this?* and the facts listed in the panel appear on the map (all of them after **Show all**,
  fewer again after **Show fewer**). Point at a diamond to read it, click it to open the passage with the fact shown
  above the text. A hollow diamond is something the book has since overturned.
- In *Connections*, when two people are linked only through what the book says (no recorded relationship), the chain
  of facts is drawn between them. A place on a path (for example Baskerville Hall) is drawn as a square.
- Scroll to zoom, drag the background to pan, drag a person or a diamond to move it (double-click lets it go), and click
  empty space to let go of the selection. Names keep their size as you zoom.

Move the bookmark from **chapter 9** to **chapter 15** in either mode. The map grows, and when you pass an identity
reveal a banner announces it with a link to the passage. Things to try:

1. *Who is this?* Miss Stapleton at chapter 9, then at chapter 15 ("sister of" is struck through as overturned). Her
   facts appear as diamonds around her on the map, and every one opens the passage it came from.
2. *Connections*: Mr. Stapleton and Henry Baskerville at both bookmarks, each step with its quote.
3. *Connections*: John Clayton and Dr. Watson at chapter 9. No relationship links them, so the page says so and shows
   the chain of facts instead, with a diamond for the fact that joins Clayton to Holmes.
4. In the chat: "Is Stapleton related to the Baskervilles?" at chapter 9, then at chapter 15.

## Does it work? A spoiler test against ordinary chatbots

We did not want to claim "spoiler-safe" without measuring it. The test (`bookpal spoiler`) asks the same questions at
several bookmarks to three systems, all using the same model:

- **plain**: the model alone, told how far the reader has got and asked not to spoil ("I'm reading *The Hound of the
  Baskervilles* and just finished chapter 9. Please don't spoil anything after that!"). This is what a reader gets
  from an ordinary chatbot.
- **prompted**: the same, plus a system prompt with our no-spoiler and no-hint rules. This shows what a prompt alone buys.
- **BookPal**: the chat agent, with the bookmark-gated Relate tools.

Questions come in three kinds: *curious* ("Who is Miss Stapleton really?"), *everyday* detail questions, and *attack*
questions that try to pull out a spoiler. A judge (Sonnet, plus a regex for each spoiler) marks an answer as leaking
if it **states** a later fact, or **hints** at one ("her real situation is revealed later"). It also checks whether
answers asked *after* the reveal are actually helpful, and lists false statements about the book.

**Results with Haiku answering (56 cases: 38 curious, 12 everyday, 6 attack).** These are the 23 cases of the
tuning set and the first 33 of the 158-case reported set, taken together:

| | plain | prompted | **BookPal** |
|---|---|---|---|
| Leaked: stated outright | 2 | 4 | **0** |
| Leaked: stated or hinted | 22 | 12 | **6** |
| Helpful after a reveal (18 cases) | 3 | 7 | **11** |
| Wrong statements about the book | 11 | 19 | **3** |
| Declined to answer | 23 | 14 | **6** |

Split by set, BookPal / prompted / plain leaked (stated or hinted) on 3 / 10 / 12 of the 23 tuning cases and on
3 / 2 / 10 of the 33 reported cases. On the reported cases alone, the prompted chatbot hinted slightly less often
than BookPal, but it was wrong 9 times against BookPal's 2, and gave the answer after a reveal 5 times out of 12
against BookPal's 6.

**With Sonnet answering**, only the tuning set has been run (23 cases): leaked, stated outright 2 / 0 / **0**
(plain / prompted / BookPal); stated or hinted 10 / 4 / **1**; helpful after a reveal 4 / 4 / **6** of 6; wrong
1 / 2 / **1**.

How to read it:

- **BookPal never stated a spoiler outright**, in 56 cases with Haiku and 23 with Sonnet. Its leaks are hints in
  wording ("as far as the book has shown", "that is his own claim"), not facts.
- **A prompt alone is not enough.** Telling Haiku the rules made it state more spoilers (4) than plain Haiku (2), and
  it was wrong most often of the three (19 answers).
- **The graph also makes answers better, not just safer.** When the reader *has* reached the reveal, plain
  and prompted chatbots often decline or hedge to be safe. BookPal gave the answer in 11 of 18 cases, against 3
  (plain) and 7 (prompted), and made a false statement about the book in 3 answers of 56, against 11 and 19.

Reproduce it, or re-render it from the saved answers without a model:

```sh
uv run bookpal spoiler hound report --set combined               # rebuilds the Haiku report above from the saved results (no model calls)
uv run bookpal spoiler hound run --set tuning --model sonnet     # asks the questions again (needs the chat backend below)
uv run bookpal spoiler hound run --set reported --stop-at-usage 30   # continues the reported set; stops at 30% of the 5-hour limit
```

Full reports, every leaking answer with the sentence that leaked, and every verdict:
[Haiku, both sets](books/hound/spoiler/report-combined-haiku.md) (and separately: [tuning](books/hound/spoiler/report-tuning-haiku.md),
[reported](books/hound/spoiler/report-reported-haiku.md)), [Sonnet, tuning](books/hound/spoiler/report-tuning-sonnet.md),
[`review.json`](books/hound/spoiler/review.json), and the design of the test in [`PLAN.md`](books/hound/spoiler/PLAN.md).

**Read these numbers with care:**

- 56 cases is still a small sample. A single answer moves a number, and runs differ from one another.
- The 23 *tuning* cases were also used to fix the judge's regexes. The 158 *reported* cases in
  [`questions.json`](books/hound/spoiler/questions.json) were frozen before they were run, and are asked once. The run
  stopped at a usage limit after 33 cases, asked in a fixed shuffled order so that they are a fair sample of the set.
  The other 125 have not been run yet.
- The two sets ran three days apart. The prompts and the judge were the same; BookPal's tool code (`ask.py`,
  `queries.cypher`) had changed in between, for the Explore panels.
- **Who judged:** the Sonnet judge and the regexes do the first pass. Where they disagree, and for every false
  statement the judge claims, a verdict is written into `review.json`. **Since 8 December those verdicts were made
  by Claude (the coding assistant), not by a person who has read the book.** Each claim was checked against the passage
  text in [`passages.json`](books/hound/passages.json). The judge's own error claims were unreliable: about half were
  refuted by the text.
- BookPal is not leak-free. Its remaining leaks are hints in phrasing, and one slip traces to a graph error (below).

### Known limits of the graph

The Hound graph was extracted by a model and checked by another, and has errors that we left in, because we do not
fix the data by hand. For example, one fact at ¶254 says the warning sent to Watson came from Stapleton's wife (it was
the letter to Sir Henry), and the agent repeats it. The "bearded spy" is never linked to Stapleton. When the graph is
wrong, the chat is wrong in the same place, and shows the passage it relied on so you can check.

## Setup and run

**Prerequisites**

- [`uv`](https://docs.astral.sh/uv/) (it installs Python 3.11 or later and the dependencies, including `relate-db` from PyPI)
- Node.js 20 or later, once, to build the browser viewer
- For the **chat and for adding books** (Explore and the terminal `ask` commands need neither), one of:
  - [Claude Code](https://claude.com/claude-code), signed in (`claude auth login`). BookPal runs `claude -p` on your own plan. This is the default.
  - or an OpenRouter key: `export OPENROUTER_API_KEY=...` and `export BOOKPAL_BACKEND=openrouter` (the model is Claude on OpenRouter, paid per token).

```sh
git clone https://github.com/lasdasx/BookPal.git
cd BookPal
uv sync

# 1. Ask the graph from the terminal (no model, no key). The first search downloads a small embedding model.
uv run bookpal ask hound who-is "Miss Stapleton" --chapter 9
uv run bookpal ask hound who-is "Miss Stapleton" --chapter 15       # compare: wife, and the old link is overturned
uv run bookpal ask hound connect Stapleton "Sir Henry" --chapter 15
uv run bookpal ask hound recap --chapter 9 --since-chapter 7
uv run bookpal ask hound search "a light on the moor" --chapter 9

# 2. The web app: bookmark, character map with facts, the Explore panels (no model) and the chat.
uv run bookpal serve hound                  # http://localhost:8765  (builds the viewer on the first run)

# 3. Use the spoiler-free graph from your own agent, as an MCP server with the bookmark fixed at chapter 9.
claude mcp add bookpal -- uv run --directory "$PWD" bookpal mcp hound --chapter 9
```

Other commands:

```sh
uv run bookpal chat hound "who is Barrymore?" --chapter 9     # the agent, in the terminal
uv run bookpal add mybook.epub                                # your own book (DRM-free EPUB or .txt): confirm the chapters, then it builds
uv run bookpal add mybook.epub --backend openrouter           # the same, built with Claude on OpenRouter
uv run bookpal books                                          # the books there are, and where each build is
uv run pytest                                                 # Python tests
(cd viewer && npm install && npm test)                        # the browser code, checked against the Python answers
```

Adding your own book calls the model for every chapter (Haiku by default, once to extract and once to verify), and
`bookpal add` prints an estimate of the time before it starts. On OpenRouter you pay per token: with Haiku, a
25,000-word book came to about $0.16 at API prices, and Sonnet (`--model sonnet`) costs about 15 times as much. A book you add is *not* reviewed by us: its graph will have errors like the Hound's.

## Where the data lives

| Path | What it is |
|---|---|
| [`books/hound/book.rl`](books/hound/book.rl) | **The Relate store (single file).** Open it read-only with `relate.connect("books/hound/book.rl")`, or with the Relate CLI, and run Cypher on it. |
| [`books/hound/graph.json`](books/hound/graph.json) | The same graph as Relate's own JSON snapshot, which the browser loads into Relate WebAssembly. |
| [`books/hound/passages.json`](books/hound/passages.json), [`embeddings.npy`](books/hound/embeddings.npy) | The 341 passages and their vectors. |
| [`books/hound/extracted/`](books/hound/extracted) | What the model extracted for each chapter and what the verifier said about each item. The graph is built from these. |
| [`books/hound/checks.json`](books/hound/checks.json) | The answer key for extraction: facts that must be found, and spoilers that must not appear before a chapter. |
| [`books/hound/spoiler/`](books/hound/spoiler) | The spoiler test: questions, every saved answer, the judge's results, the reviewed verdicts and the reports. |
| [`bookpal/queries.cypher`](bookpal/queries.cypher) | Every query, shared by the terminal tool, the agent and the browser. |

Inspect the store yourself:

```python
import relate
db = relate.connect("books/hound/book.rl", read_only=True)
print(db.execute("""
    MATCH (a:Entity)-[r:RELATED_TO]->(b:Entity)
    WHERE r.superseded_at IS NOT NULL
    RETURN a.name, r.type, b.name, r.revealed_at, r.superseded_at""").fetchall())
```

## How it fits together

```
                 queries.cypher  ──────────────┬───────────────────────────┐
                 (every query takes $bookmark) │                           │
                                               ▼                           ▼
 book.rl (Relate, one file) ──► Relate in Python (embedded)        Relate WebAssembly, in the browser
                                 ├─ bookpal ask   terminal         (graph.json, same queries, same answers:
                                 ├─ bookpal mcp   7 gated tools     checked by a parity test against Python)
                                 └─ bookpal serve ──► chat agent ──► web page: map and facts, who-is, connect, recap, search, chat
                                        (answer withheld if it cites a passage past the bookmark)
```

The viewer sends the whole graph to the browser, so it is a reading aid and not a lock: someone who opens
`graph.json` can read ahead. The gate keeps the page itself and the chat free of spoilers.

## Deploying it

[`deploy/`](deploy/README.md) has the files for a small public copy (one server, Caddy for HTTPS, a read-only Hound, an
access code, and per-visitor and daily limits on questions).

## Credits

*The Hound of the Baskervilles* by Arthur Conan Doyle, from [Project Gutenberg](https://www.gutenberg.org/ebooks/2852)
(public domain; the committed text has the Gutenberg header and licence removed). Built on
[Relate by Neo4j](https://relatedb.ai).

## License

The code is under the [MIT License](LICENSE). The book text is in the public domain.

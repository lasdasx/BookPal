"""`bookpal qa`: answer a reader's question in plain words, from graph facts only, with citations.

  question + bookmark
    -> retrieve (no LLM): who-is for each person the question names, connect for each pair, passages
       closest to the question, and a recap when it asks what happened. Every piece comes from `ask`, so it
       has passed both gates (the Cypher's bookmark filter and query.check_gate).
    -> one `claude -p` call (Haiku by default) with no tools and only those facts.
    -> check the answer's citations: one past the bookmark withholds the answer (SpoilerError); one not in
       the facts is reported as unchecked.

The graph limits what the model is given, not what it knows: it may have read the book. The prompt forbids
using that knowledge; the spoiler test measures how well that holds.

Answers are cached in books/<book>/qa/ by a hash of the model, prompt and facts, so asking again costs nothing.
"""

import hashlib
import json
import re
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

from bookpal import ask
from bookpal.query import Graph, Person, SpoilerError

SYSTEM_PROMPT_PATH = Path(__file__).with_name("qa_prompt.md")
MAX_PEOPLE = 4           # who-is entries in the facts
MAX_PAIRS = 3            # connect entries in the facts
MAX_RELATED = 3          # people who come up most in the named people's recent facts, added in short
RELATED_WHEN = 2         # ... when the question names at most this many
SEARCH_K = 4             # passages in the facts
MAX_FACTS_CHARS = 60_000 # above this, who-is lists only the first and latest facts
RECAP_WORDS = re.compile(r"\b(happen\w*|recap|summar\w*|so far|remind|catch me up|where (are|were) we|"
                         r"last chapter|story)\b", re.I)
TITLES = {"mr", "mrs", "miss", "dr", "sir", "lady", "lord", "monsieur", "mister", "master", "madame"}
SMALL = {"the", "of", "a", "an", "and", "his", "her", "who", "what", "this", "that"}
CITE_RE = re.compile(r"¶\s*(\d+)(?:\s*[–—-]\s*¶?\s*(\d+))?")


def cited_passages(text: str) -> set[int]:
    """Every passage cited in `text`: "¶12", and each passage of a range "¶12–14"."""
    out = set()
    for a, b in CITE_RE.findall(text):
        a = int(a)
        b = int(b) if b and a <= int(b) <= a + 50 else a
        out.update(range(a, b + 1))
    return out


@dataclass
class Facts:
    text: str                                       # the block the model sees
    people: list[Person] = field(default_factory=list)   # named in the question
    related: list[Person] = field(default_factory=list)  # who come up most in their facts
    passages: set[int] = field(default_factory=set)  # every passage order cited in the block


# ---------------------------------------------------------------- finding who the question is about

def name_variants(p: Person) -> list[tuple[str, int]]:
    """(text, quality) the question may use for this person: 3 a full name or alias, 2 one without its title,
    1 a single capitalised word of a character's name ("Baskerville", "Beryl")."""
    out = []
    for n in p.names:
        name = n["name"]
        out.append((name, 3))
        words = name.replace(".", "").split()
        if len(words) > 1 and words[0].lower() in TITLES:
            out.append((" ".join(words[1:]), 2))
        if p.type == "character":
            for w in re.findall(r"\b[A-Z][a-z]{3,}\b", name):
                if w.lower() not in TITLES:
                    out.append((w, 1))
    return out


def people_in(g: Graph, bookmark: int, question: str, limit: int = MAX_PEOPLE) -> list[Person]:
    """The people (and places, things) the question names, using only names known by the bookmark: the
    longest name found wins its words, so "Miss Stapleton" is not also "Stapleton". A name several people
    share brings in all of them. Best matches first, at most `limit`."""
    unique = {p.id: p for p in g.people(bookmark).values()}
    titles_of = {pid: {w for n in p.names if (w := n["name"].replace(".", "").split()[0].lower()) in TITLES}
                 for pid, p in unique.items()}
    variants = []
    for p in unique.values():
        for text, quality in name_variants(p):
            if len(text) >= 3 and text.lower() not in SMALL:
                variants.append((text, quality, p))
    variants.sort(key=lambda v: (-len(v[0]), -v[1]))
    taken: list[tuple[int, int]] = []
    found: dict[str, tuple[int, int, Person]] = {}  # person id -> (quality, first position, person)
    pending: dict[tuple[int, int], list] = {}
    for text, quality, p in variants:
        pat = re.compile(r"(?<![\w-])" + re.escape(text) + r"(?:'s|’s|s)?(?![\w-])", re.I)
        for m in pat.finditer(question):
            # A title just before the name must fit the person, as in find_name: "Mrs. Stapleton" is not
            # Mr. Stapleton, but "Mr. Barrymore" is Barrymore, who has no title.
            before = re.search(r"\b(\w+)\.?\s+$", question[:m.start()])
            if before and before.group(1).lower() in TITLES and titles_of[p.id] \
                    and before.group(1).lower() not in titles_of[p.id]:
                continue
            span = (m.start(), m.end())
            if span not in pending and any(a < span[1] and span[0] < b for a, b in taken):
                continue
            if span not in pending:
                taken.append(span)
                pending[span] = []
            pending[span].append((quality, p))
    for (start, _), matches in pending.items():
        best = max(q for q, _ in matches)
        for quality, p in matches:
            if quality == best and (p.id not in found or found[p.id][0] < quality):
                found[p.id] = (quality, start, p)
    ranked = sorted(found.values(), key=lambda f: (-f[0], f[1], f[2].revealed_at))
    return [p for _, _, p in ranked][:limit]


def related_people(g: Graph, bookmark: int, answers: list[dict], named: list[Person]) -> list[Person]:
    """The characters who come up most (at least twice) in the facts of who-is answers, other than the people
    named, each mention weighted by how late it is revealed (what the book says lately is the current state
    of the story): "Who killed Sir Charles?" at chapter 13 needs Stapleton, whom his late facts name."""
    unique = {p.id: p for p in g.people(bookmark).values() if p.type == "character"}
    skip = {p.id for p in named}
    facts = [f for a in answers for f in a.get("facts", []) + a.get("earlier_facts", [])]
    counts = {}
    for p in unique.values():
        if p.id in skip:
            continue
        names = sorted({n["name"] for n in p.names if len(n["name"]) >= 4}, key=len, reverse=True)
        pat = re.compile(r"(?<![\w-])(" + "|".join(map(re.escape, names)) + r")(?![\w-])", re.I) if names else None
        hits = [f["revealed_at"] for f in facts if pat and pat.search(f["text"])]
        if len(hits) >= 2:
            counts[p.id] = (sum(h / bookmark for h in hits), p)
    ranked = sorted(counts.values(), key=lambda x: (-x[0], x[1].revealed_at))
    return [p for _, p in ranked[:MAX_RELATED]]


# ---------------------------------------------------------------- the facts block

def gather(g: Graph, bookmark: int, question: str, embed_model=None) -> Facts:
    """Everything the model may use, as text with a citation (ch N ¶M) on every line."""
    people = people_in(g, bookmark, question)
    sections = []

    ch = g.chapter_of(bookmark)
    sections.append("READING POSITION\n"
                    f"{g.book.title} by {g.book.author}. Bookmark: {g.describe(bookmark)}.\n"
                    "Chapters read:\n" + "\n".join(f"  {c['n']}. {c['title']}" for c in g.chapters[:ch]))

    who = [ask.who_is_person(g, bookmark, p, p.name) for p in people]
    related = related_people(g, bookmark, who, people) if 0 < len(people) <= RELATED_WHEN else []
    also = [ask.who_is_person(g, bookmark, p, p.name) for p in related]
    pairs = [(a, b) for i, a in enumerate(people) for b in people[i + 1:]
             if a.type == "character" and b.type == "character"][:MAX_PAIRS]
    links = [ask.connect_people(g, bookmark, a, b) for a, b in pairs]
    recap = (ask.recap(g, bookmark, since_chapter=max(1, ch - 1))
             if not people or RECAP_WORDS.search(question) else None)
    found = ask.search(g, bookmark, question, k=SEARCH_K, model=embed_model)

    def build(show_all: bool, related_all: bool) -> list[str]:
        out = [f"WHO IS {w['person']['name'].upper()}\n" + strip_header(ask.render_who_is(w, show_all=show_all))
               for w in who]
        out += [f"ALSO IN THEIR STORY: {w['person']['name'].upper()}\n" + strip_header(ask.render_who_is(w, show_all=related_all))
                for w in also]
        out += [f"HOW {c['from']['name'].upper()} AND {c['to']['name'].upper()} ARE CONNECTED\n"
                + strip_header(ask.render_connect(c)) for c in links]
        if recap:
            out.append("RECAP\n" + strip_header(ask.render_recap(recap)))
        if found["passages"]:
            out.append("PASSAGES CLOSEST TO THE QUESTION\n" + "\n\n".join(
                f"ch {p['cite']['chapter']} ¶{p['cite']['passage']}\n{' '.join(p['text'].split())}"
                for p in found["passages"]))
        return out

    # Every fact if it fits; else related people in short (first and latest facts); else everyone in short.
    for show_all, related_all in ((True, True), (True, False), (False, False)):
        body = build(show_all, related_all)
        if sum(map(len, body)) <= MAX_FACTS_CHARS:
            break
    text = "\n\n".join(sections + body)
    return Facts(text=text, people=people, related=related, passages=cited_passages(text))


def strip_header(rendered: str) -> str:
    """Drop the "<book> · bookmark: ..." first line `ask` renderers print: READING POSITION says it once."""
    first, _, rest = rendered.partition("\n")
    return rest.lstrip("\n") if "· bookmark:" in first else rendered


# ---------------------------------------------------------------- the model

def call_claude(model: str, system: str, user: str, timeout: int = 300) -> dict:
    cmd = ["claude", "-p", "--model", model, "--tools", "", "--strict-mcp-config", "--no-session-persistence",
           "--system-prompt", system, "--output-format", "json"]
    t = time.time()
    proc = subprocess.run(cmd, input=user, capture_output=True, text=True, timeout=timeout)
    if proc.returncode != 0:
        raise RuntimeError(f"claude -p failed ({proc.returncode}): {proc.stderr[-800:] or proc.stdout[-800:]}")
    res = json.loads(proc.stdout)
    if res.get("is_error") or not isinstance(res.get("result"), str):
        raise RuntimeError(f"claude -p returned no answer: {json.dumps(res)[:800]}")
    usage = res.get("usage", {})
    return {"text": res["result"].strip(), "stats": {
        "seconds": round(time.time() - t, 1),
        "input_tokens": usage.get("input_tokens", 0) + usage.get("cache_creation_input_tokens", 0)
        + usage.get("cache_read_input_tokens", 0),
        "output_tokens": usage.get("output_tokens", 0),
        "equivalent_api_usd": res.get("total_cost_usd"),
        "model_ids": list(res.get("modelUsage", {})),
    }}


def user_message(facts: Facts, question: str) -> str:
    return f"FACTS\n\n{facts.text}\n\nQUESTION\n{question.strip()}\n"


def late_citations(text: str, bookmark: int, last_chapter: int) -> tuple[list[int], list[int]]:
    """The passages (each passage of a range, and a range's end even if too long to expand) and chapters
    `text` cites past the bookmark."""
    ends = [int(b) for _, b in CITE_RE.findall(text) if b]
    late = sorted({n for n in [*cited_passages(text), *ends] if n > bookmark})
    late_ch = [int(n) for n in re.findall(r"\bch(?:apter)?\.?\s*(\d+)", text, re.I) if int(n) > last_chapter]
    return late, late_ch


def check_citations(g: Graph, bookmark: int, text: str, known: set[int]) -> list[int]:
    """Raise SpoilerError for a citation past the bookmark (by passage or chapter); return the cited
    passages that are not in `known` (the passages the model was shown)."""
    late, late_ch = late_citations(text, bookmark, g.chapter_of(bookmark))
    if late or late_ch:
        raise SpoilerError(f"the answer cites passages {late} / chapters {late_ch}, past the bookmark {bookmark}")
    return [n for n in sorted(cited_passages(text)) if n not in known]


def prepare(g: Graph, bookmark: int, question: str, model: str = "haiku", embed_model=None,
            cache_dir: Path | None = None) -> dict:
    """The graph half of answering: the facts and the exact prompt. Uses the Relate connection, so call it
    on the thread that opened the graph; the model call (`call_claude`) may then run on any thread."""
    question = question.strip()
    if not question:
        raise ValueError("the question is empty")
    facts = gather(g, bookmark, question, embed_model)
    system = SYSTEM_PROMPT_PATH.read_text(encoding="utf-8")
    user = user_message(facts, question)
    key = hashlib.sha256(json.dumps([model, system, user]).encode()).hexdigest()
    path = (cache_dir or g.book.dir / "qa") / f"{key[:16]}.json"
    return {"question": question, "bookmark": bookmark, "model": model, "facts": facts, "system": system,
            "user": user, "key": key, "path": path}


def cached_reply(prep: dict) -> dict | None:
    if not prep["path"].exists():
        return None
    saved = json.loads(prep["path"].read_text(encoding="utf-8"))
    return {"text": saved["answer"], "stats": saved["stats"]}


def complete(g: Graph, prep: dict, reply: dict, cached: bool) -> dict:
    """The model's reply, checked. A new reply is cached first, so one that is then withheld (SpoilerError:
    it cites past the bookmark) is not paid for twice."""
    facts, bookmark = prep["facts"], prep["bookmark"]
    result = {
        "question": prep["question"], "bookmark": bookmark, "bookmark_text": g.describe(bookmark),
        "model": prep["model"], "people": [p.name for p in facts.people], "answer": reply["text"],
        "cited": sorted(cited_passages(reply["text"])), "facts": facts.text, "stats": reply["stats"],
    }
    if not cached:
        prep["path"].parent.mkdir(parents=True, exist_ok=True)
        prep["path"].write_text(json.dumps({**result, "input_sha256": prep["key"]}, ensure_ascii=False, indent=1)
                                + "\n", encoding="utf-8")
    result["unchecked_citations"] = check_citations(g, bookmark, reply["text"], facts.passages)
    return {**result, "cached": cached}


def answer(g: Graph, bookmark: int, question: str, model: str = "haiku", force: bool = False,
           embed_model=None, cache_dir: Path | None = None) -> dict:
    """Answer `question` at `bookmark`. Returns {question, bookmark, bookmark_text, model, people, answer,
    cited, unchecked_citations, facts, stats, cached}. Raises SpoilerError if the answer cites past the
    bookmark."""
    prep = prepare(g, bookmark, question, model, embed_model, cache_dir)
    reply = None if force else cached_reply(prep)
    cached = reply is not None
    if not cached:
        reply = call_claude(model, prep["system"], prep["user"])
    return complete(g, prep, reply, cached)


def render(r: dict, show_facts: bool = False) -> str:
    out = [f"{r['bookmark_text']} · {r['model']}" + (" (cached)" if r["cached"] else ""), ""]
    if show_facts:
        out += ["─── facts given to the model ───", r["facts"], "─── answer ───", ""]
    out.append(r["answer"])
    if r["cited"]:
        out += ["", "Cited: " + ", ".join(f"¶{n}" for n in r["cited"]) + "  ✓ all before your bookmark"]
    if r["unchecked_citations"]:
        out.append("Not in the facts given (check these): " + ", ".join(f"¶{n}" for n in r["unchecked_citations"]))
    return "\n".join(out)

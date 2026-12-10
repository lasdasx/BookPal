"""`bookpal ask`: spoiler-safe answers from the graph, with no LLM.

Each command returns a plain dict (printed by --json, reused by the MCP server) and has a text renderer.
Every answer is checked once more by query.check_gate before it is returned.
"""

import re

from bookpal.ingest.split import split_sentences
from bookpal.query import Graph, Person, check_gate

TITLE_RE = re.compile(r"^(mr|mrs|miss|dr|sir|lady|lord|monsieur|mister|master)\.?\s+", re.I)
QUOTE_CHARS = 240
FACTS_SHOWN = (3, 7)  # without --all: the first 3 and the latest 7


# ---------------------------------------------------------------- helpers

def resolve(g: Graph, bookmark: int, name: str) -> dict:
    """Find the person a name refers to. Returns {"person": Person | None, "candidates": [Person], "also": [Person]}:
    one best match is the answer; several equally good ones are candidates to choose from."""
    people = g.people(bookmark)
    rows = g.run("find_name", bookmark, name=name)
    if not rows:
        return {"person": None, "candidates": [], "also": []}
    best = rows[0]["score"]
    top, rest = [], []
    for r in rows:
        p = people[r["id"]]
        bucket = top if r["score"] == best else rest
        if all(p.id != q.id for q in top + rest):
            bucket.append(p)
    return {"person": top[0] if len(top) == 1 else None, "candidates": top if len(top) > 1 else [], "also": rest}


def cite(g: Graph, order: int) -> dict:
    return {"chapter": g.chapter_of(order), "passage": order, "revealed_at": order}


def cite_text(c: dict) -> str:
    return f"ch {c['chapter']} ¶{c['passage']}"


def name_patterns(people: list[Person]) -> list[list[re.Pattern]]:
    """For each person, patterns for their names and their names without a title. A name two of the people
    share ("Stapleton" for the brother and the sister) names neither of them, so it is left out."""
    names = []
    for person in people:
        mine = set()
        for n in person.names:
            mine.add(n["name"].lower())
            bare = TITLE_RE.sub("", n["name"]).lower()
            if bare != n["name"].lower() and len(bare) > 3:
                mine.add(bare)
        names.append(mine)
    shared = {n for i, a in enumerate(names) for b in names[i + 1:] for n in a & b}
    return [[re.compile(r"\b" + re.escape(n) + r"\b", re.I) for n in sorted(mine - shared, key=len, reverse=True)]
            for mine in names]


def best_quote(text: str, people: list[Person], hint: str | None = None) -> str:
    """The sentence of `text` that best supports a link between `people`: one point per person it names,
    plus one per word (4+ letters) it shares with `hint` (a relationship type or a fact's wording).
    Ties go to the earlier sentence."""
    sentences = split_sentences(" ".join(text.split()))
    if not sentences:
        return ""
    pats = name_patterns(people)
    want = set(re.findall(r"[a-z]{4,}", (hint or "").lower()))

    def score(s):
        named = sum(any(p.search(s) for p in ps) for ps in pats)
        return named + len(want & set(re.findall(r"[a-z]{4,}", s.lower())))

    s = max(sentences, key=score)
    return s if len(s) <= QUOTE_CHARS else s[: QUOTE_CHARS - 1].rsplit(" ", 1)[0] + "…"


def passage_texts(g: Graph, bookmark: int, ids: list[str]) -> dict[str, dict]:
    return {p["id"]: p for p in g.run("passages", bookmark, ids=sorted(set(ids)))} if ids else {}


def header(g: Graph, bookmark: int) -> dict:
    return {"book": g.book.title, "bookmark": bookmark, "bookmark_text": g.describe(bookmark)}


def finish(answer: dict, bookmark: int) -> dict:
    check_gate(answer, bookmark, f"answer {answer.get('command')}")
    return answer


def person_brief(p: Person) -> dict:
    return {"id": p.id, "name": p.name, "type": p.type, "revealed_at": p.revealed_at}


# ---------------------------------------------------------------- who-is

def who_is(g: Graph, bookmark: int, name: str) -> dict:
    found = resolve(g, bookmark, name)
    return who_is_person(g, bookmark, found["person"], name, found["candidates"], found["also"])


def who_is_person(g: Graph, bookmark: int, p: Person | None, query: str,
                  candidates: list[Person] = (), also: list[Person] = ()) -> dict:
    """who-is for a person already found (by `resolve`, or by qa from the question's wording)."""
    answer = {"command": "who-is", **header(g, bookmark), "query": query, "found": p is not None,
              "candidates": [person_brief(c) for c in candidates],
              "also": [person_brief(x) for x in also]}
    if not p:
        return finish(answer, bookmark)
    people = g.people(bookmark)

    relationships, earlier = [], []
    for r in g.run("relationships_of", bookmark, ids=p.members):
        a, b = people[r["from"]["id"]], people[r["to"]["id"]]
        if a.id == b.id:
            continue
        item = {"from": a.name, "to": b.name, "type": r["type"], "revealed_at": r["revealed_at"],
                "superseded_at": r["superseded_at"], "cite": cite(g, r["revealed_at"])}
        (earlier if r["superseded_at"] else relationships).append(item)

    facts, earlier_facts = [], []
    for f in g.run("facts_about", bookmark, ids=p.members):
        item = {"kind": f["kind"], "text": f["text"], "revealed_at": f["revealed_at"],
                "superseded_at": f["superseded_at"], "cite": cite(g, f["revealed_at"]),
                "claimed_by": people[f["claimed_by"]["id"]].name if f["claimed_by"] else None}
        (earlier_facts if f["superseded_at"] else facts).append(item)

    cast_names = {e["id"]: e["name"] for e in g.run("cast", bookmark)} if p.identities else {}
    identities = [{"text": f"{cast_names[i['entity']]} turned out to be {cast_names[i['same_as']]}",
                   "revealed_at": i["revealed_at"], "cite": cite(g, i["revealed_at"])} for i in p.identities]

    answer.update({
        "person": {**person_brief(p), "first_seen": cite(g, p.revealed_at),
                   "names": [n for n in p.names if n["name"] != p.name]},
        "identities": identities,
        "relationships": relationships,
        "earlier_relationships": earlier,
        "facts": facts,
        "earlier_facts": earlier_facts,
    })
    return finish(answer, bookmark)


def render_fact(f: dict) -> str:
    tag = f"claim by {f['claimed_by']}" if f["kind"] == "claim" and f["claimed_by"] else f["kind"]
    return f"  {cite_text(f['cite']):<11} [{tag}] {f['text']}"


def render_who_is(a: dict, show_all: bool = False) -> str:
    out = [f"{a['book']} · bookmark: {a['bookmark_text']}", ""]
    if not a["found"]:
        if a["candidates"]:
            out.append(f"“{a['query']}” could be several people so far:")
            out += [f"  {c['name']}" for c in a["candidates"]]
            out.append("Ask again with a fuller name.")
        else:
            out.append(f"No one called “{a['query']}” so far.")
        return "\n".join(out)
    p = a["person"]
    out.append(f"{p['name']}  ({p['type']}, first met {cite_text(p['first_seen'])})")
    if p["names"]:
        out.append("Also called: " + ", ".join(n["name"] for n in p["names"]))
    if a["also"]:
        out.append("Other matches for “" + a["query"] + "”: " + ", ".join(x["name"] for x in a["also"]))
    for i in a["identities"]:
        out.append(f"Revealed: {i['text']} ({cite_text(i['cite'])})")
    if a["relationships"]:
        out += ["", "Relationships"]
        out += [f"  {cite_text(r['cite']):<11} {r['from']} —{r['type']}→ {r['to']}" for r in a["relationships"]]
    if a["earlier_relationships"] or a["earlier_facts"]:
        out += ["", "Believed earlier, later overturned"]
        out += [f"  {cite_text(r['cite']):<11} {r['from']} —{r['type']}→ {r['to']}  (overturned at ¶{r['superseded_at']})"
                for r in a["earlier_relationships"]]
        out += [render_fact(f) + f"  (overturned at ¶{f['superseded_at']})" for f in a["earlier_facts"]]
    facts = a["facts"]
    if facts:
        first, last = FACTS_SHOWN
        if show_all or len(facts) <= first + last:
            out += ["", f"What the book has said ({len(facts)})"] + [render_fact(f) for f in facts]
        else:
            out += ["", f"What the book has said (the first {first} and latest {last} of {len(facts)}; --all for every one)"]
            out += [render_fact(f) for f in facts[:first]] + ["  …"] + [render_fact(f) for f in facts[-last:]]
    return "\n".join(out)


# ---------------------------------------------------------------- connect

def connect(g: Graph, bookmark: int, name_a: str, name_b: str, max_paths: int = 3) -> dict:
    ends = [resolve(g, bookmark, name_a), resolve(g, bookmark, name_b)]
    answer = {"command": "connect", **header(g, bookmark), "query": [name_a, name_b],
              "unresolved": [{"query": q, "candidates": [person_brief(c) for c in e["candidates"]]}
                             for q, e in zip((name_a, name_b), ends) if not e["person"]],
              "same_person": None, "paths": [], "via": None}
    if answer["unresolved"]:
        return finish(answer, bookmark)
    return connect_people(g, bookmark, ends[0]["person"], ends[1]["person"], answer, max_paths)


def connect_people(g: Graph, bookmark: int, a: Person, b: Person, answer: dict | None = None,
                   max_paths: int = 3) -> dict:
    """connect for two people already found (by `resolve`, or by qa from the question's wording)."""
    if answer is None:
        answer = {"command": "connect", **header(g, bookmark), "query": [a.name, b.name], "unresolved": [],
                  "same_person": None, "paths": [], "via": None}
    answer["from"], answer["to"] = person_brief(a), person_brief(b)
    people = g.people(bookmark)
    if a.id == b.id:
        answer["same_person"] = {"name": a.name, "identities": [{"revealed_at": i["revealed_at"],
                                                                "cite": cite(g, i["revealed_at"])} for i in a.identities]}
        return finish(answer, bookmark)

    rows = g.run("connect_paths", bookmark, from_ids=a.members, to_ids=b.members)
    paths, seen = [], set()
    for row in rows:
        hops = [h for h in row["hops"] if h["link"] == "RELATED_TO"]  # SAME_AS hops stay inside one person
        chain = [people[n["id"]].id for n in row["nodes"]]
        chain = [x for i, x in enumerate(chain) if i == 0 or x != chain[i - 1]]
        if len(chain) != len(set(chain)) or tuple(chain) in seen:
            continue
        seen.add(tuple(chain))
        paths.append((chain, hops))
        if len(paths) == max_paths:
            break

    if paths:
        texts = passage_texts(g, bookmark, [h["passage"] for _, hops in paths for h in hops])
        for chain, hops in paths:
            answer["paths"].append({"chain": [people[x].name for x in chain], "steps": [{
                "from": people[h["from"]].name, "to": people[h["to"]].name, "type": h["type"],
                "revealed_at": h["revealed_at"], "cite": cite(g, h["revealed_at"]),
                "quote": best_quote(texts[h["passage"]]["text"], [people[h["from"]], people[h["to"]]], h["type"])
                if h["passage"] in texts else "",
            } for h in hops]})
        return finish(answer, bookmark)

    # No relationship path: fall back to a chain of facts, each about the people on both sides of it.
    rows = g.run("connect_facts", bookmark, from_ids=a.members, to_ids=b.members)
    if rows:
        nodes = rows[0]["nodes"]
        fact_ids = [n["id"] for n in nodes if n["fact"]]
        evidence = {}
        for e in g.run("evidence", bookmark, ids=fact_ids):
            evidence.setdefault(e["fact"], e)
        steps = []
        for i in range(1, len(nodes) - 1, 2):
            left, fact, right = people[nodes[i - 1]["id"]], nodes[i], people[nodes[i + 1]["id"]]
            # Two people next to each other on the chain who have a recorded relationship: show that, not a fact.
            rel = recorded_link(g, bookmark, left, right)
            if rel:
                text = passage_texts(g, bookmark, [rel["passage"]]).get(rel["passage"])
                steps.append({"from": people[rel["from"]["id"]].name, "to": people[rel["to"]["id"]].name,
                              "type": rel["type"], "revealed_at": rel["revealed_at"], "cite": cite(g, rel["revealed_at"]),
                              "quote": best_quote(text["text"], [people[rel["from"]["id"]], people[rel["to"]["id"]]],
                                                  rel["type"]) if text else ""})
                continue
            ev = evidence.get(fact["id"])
            steps.append({"from": left.name, "to": right.name, "fact": fact["fact"], "revealed_at": fact["revealed_at"],
                          "cite": cite(g, ev["revealed_at"] if ev else fact["revealed_at"]),
                          "quote": best_quote(ev["text"], [left, right], fact["fact"]) if ev else ""})
        answer["via"] = "facts"
        answer["paths"] = [{"chain": [people[n["id"]].name for n in nodes[::2]], "steps": steps}]
    return finish(answer, bookmark)


def recorded_link(g: Graph, bookmark: int, left: Person, right: Person) -> dict | None:
    """The first relationship between two people that is revealed and not overturned at the bookmark, or None."""
    mine, theirs = set(left.members), set(right.members)
    for r in g.run("relationships_of", bookmark, ids=left.members):   # in the order they were revealed
        ends = (r["from"]["id"], r["to"]["id"])
        if r["superseded_at"] is None and ((ends[0] in mine and ends[1] in theirs) or (ends[1] in mine and ends[0] in theirs)):
            return r
    return None


def render_connect(a: dict) -> str:
    out = [f"{a['book']} · bookmark: {a['bookmark_text']}", ""]
    for u in a["unresolved"]:
        if u["candidates"]:
            out.append(f"“{u['query']}” could be: " + ", ".join(c["name"] for c in u["candidates"]) + ". Ask with a fuller name.")
        else:
            out.append(f"No one called “{u['query']}” so far.")
    if a["unresolved"]:
        return "\n".join(out)
    if a["same_person"]:
        s = a["same_person"]
        when = ", ".join(cite_text(i["cite"]) for i in s["identities"])
        out.append(f"“{a['query'][0]}” and “{a['query'][1]}” are the same person: {s['name']}"
                   + (f" (revealed {when})" if when else "") + ".")
        return "\n".join(out)
    title = f"How {a['from']['name']} and {a['to']['name']} are connected"
    if not a["paths"]:
        out.append(f"{title}: no connection in the book so far.")
        return "\n".join(out)
    if a["via"] == "facts":
        out.append(f"{title} (no relationship recorded so far; through what the book says):")
    else:
        out.append(f"{title}:")
    for n, path in enumerate(a["paths"], 1):
        out += ["", f" {n}. " + " → ".join(path["chain"])]
        for s in path["steps"]:
            link = f"{s['from']} … {s['to']}: {s['fact']}" if "fact" in s else f"{s['from']} —{s['type']}→ {s['to']}"
            out.append(f"    {link}")
            if s["quote"]:
                out.append(f"      › {s['quote']}  ({cite_text(s['cite'])}, ✓ before your bookmark)")
    return "\n".join(out)


# ---------------------------------------------------------------- recap

def recap(g: Graph, bookmark: int, since_chapter: int | None = None) -> dict:
    """What happened from the start of `since_chapter` (default: the bookmark's chapter) to the bookmark,
    chapter by chapter in book order: new characters, new names, identity reveals, overturned beliefs, events."""
    ch = g.chapter_of(bookmark) if since_chapter is None else since_chapter
    if not 1 <= ch <= g.chapter_of(bookmark):
        raise ValueError(f"--since-chapter must be 1-{g.chapter_of(bookmark)}, the chapters up to the bookmark")
    since = g.chapters[ch - 1]["first_passage"] - 1
    people = g.people(bookmark)
    cast_names = {e["id"]: e["name"] for e in g.run("cast", bookmark)}
    items = []

    def add(kind, text, at, **extra):
        items.append({"kind": kind, "text": text, "revealed_at": at, "cite": cite(g, at), **extra})

    for e in g.run("recap_new_characters", bookmark, since=since):
        merged = people[e["id"]].name if people[e["id"]].id != e["id"] else None
        add("new_character", e["name"] + (f" (the same person as {merged})" if merged else ""), e["revealed_at"])
    for n in g.run("recap_new_names", bookmark, since=since):
        add("new_name", f"{people[n['id']].name} is also called “{n['alias']}”", n["revealed_at"])
    for i in g.run("identities", bookmark):
        if i["revealed_at"] > since:
            add("reveal", f"{cast_names[i['entity']['id']]} turned out to be {cast_names[i['same_as']['id']]}",
                i["revealed_at"])
    for o in g.run("recap_overturned", bookmark, since=since):
        text = (f"{people[o['from']['id']].name} —{o['text']}→ {people[o['to']['id']].name}" if o["what"] == "relationship"
                else o["text"])
        add("overturned", text, o["superseded_at"], first_believed_at=o["revealed_at"], superseded_at=o["superseded_at"])
    for e in g.run("recap_events", bookmark, since=since):
        add("event", e["text"], e["revealed_at"])

    kind_order = ["new_character", "new_name", "reveal", "overturned", "event"]
    items.sort(key=lambda x: (x["revealed_at"], kind_order.index(x["kind"])))
    chapters = []
    for x in items:
        n = x["cite"]["chapter"]
        if not chapters or chapters[-1]["chapter"] != n:
            chapters.append({"chapter": n, "title": g.chapters[n - 1]["title"], "items": []})
        chapters[-1]["items"].append(x)
    answer = {"command": "recap", **header(g, bookmark), "since_chapter": ch, "chapters": chapters}
    return finish(answer, bookmark)


RECAP_LABELS = {"new_character": "New: ", "new_name": "", "reveal": "Revealed: ", "overturned": "No longer true: ",
                "event": ""}


def render_recap(a: dict) -> str:
    out = [f"{a['book']} · bookmark: {a['bookmark_text']}",
           f"Recap from the start of chapter {a['since_chapter']} to your bookmark"]
    for c in a["chapters"]:
        out += ["", f"Chapter {c['chapter']}: {c['title']}"]
        out += [f"  {cite_text(x['cite']):<11} {RECAP_LABELS[x['kind']]}{x['text']}" for x in c["items"]]
    if not a["chapters"]:
        out += ["", "Nothing recorded in this span."]
    return "\n".join(out)


# ---------------------------------------------------------------- map

def character_map(g: Graph, bookmark: int) -> dict:
    people = g.people(bookmark)
    persons = {p.id: p for p in people.values() if p.type == "character"}
    edges, seen = [], set()
    for r in g.run("map_links", bookmark):
        a, b = people[r["from"]["id"]], people[r["to"]["id"]]
        key = (a.id, b.id, r["type"])
        if a.id == b.id or key in seen:
            continue
        seen.add(key)
        edges.append({"from": a.id, "to": b.id, "type": r["type"], "revealed_at": r["revealed_at"]})
    answer = {"command": "map", **header(g, bookmark),
              "nodes": [{**person_brief(p), "members": p.members} for p in sorted(persons.values(), key=lambda p: p.revealed_at)],
              "edges": edges}
    return finish(answer, bookmark)


def render_map(a: dict) -> str:
    names = {n["id"]: n["name"] for n in a["nodes"]}
    out = [f"{a['book']} · bookmark: {a['bookmark_text']}",
           f"Characters so far: {len(a['nodes'])}, relationships between them: {len(a['edges'])}"]
    linked = set()
    for n in a["nodes"]:
        mine = [e for e in a["edges"] if e["from"] == n["id"]]
        if not mine:
            continue
        linked.add(n["id"])
        out += ["", n["name"]] + [f"  —{e['type']}→ {names[e['to']]}" for e in mine]
    rest = [n["name"] for n in a["nodes"] if n["id"] not in linked and not any(e["to"] == n["id"] for e in a["edges"])]
    if rest:
        out += ["", "No relationships recorded yet: " + ", ".join(rest)]
    return "\n".join(out)


# ---------------------------------------------------------------- search

def search(g: Graph, bookmark: int, query: str, k: int = 3, model=None, vector: list[float] | None = None) -> dict:
    """`model`: a loaded embedding model to reuse (the MCP server keeps one); loaded here if not given.
    `vector`: the query's embedding, already made (the viewer's parity test passes one)."""
    if vector is None:
        from bookpal.ingest import embed

        vector = embed.embed_query(model or embed.model(), query).tolist()
    rows = g.run("search", bookmark, vector=vector, k=k)
    answer = {"command": "search", **header(g, bookmark), "query": query,
              "passages": [{"score": round(r["score"], 3), "text": r["text"], "revealed_at": r["revealed_at"],
                            "cite": cite(g, r["revealed_at"])} for r in rows]}
    return finish(answer, bookmark)


def render_search(a: dict) -> str:
    out = [f"{a['book']} · bookmark: {a['bookmark_text']}", f"Passages closest to “{a['query']}”"]
    for p in a["passages"]:
        text = " ".join(p["text"].split())
        out += ["", f"  {cite_text(p['cite'])}  (similarity {p['score']})",
                "  " + (text if len(text) <= 500 else text[:499].rsplit(" ", 1)[0] + "…")]
    return "\n".join(out)


# ---------------------------------------------------------------- one passage

def passage(g: Graph, bookmark: int, order: int) -> dict:
    """The full text of passage `order`, or passage None if the reader has not reached it (the same answer
    for a passage past the bookmark as for one that does not exist)."""
    rows = passage_texts(g, bookmark, [f"P{order:04d}"]) if order >= 1 else {}
    row = next(iter(rows.values()), None)
    answer = {"command": "passage", **header(g, bookmark),
              "passage": {"id": row["id"], "text": row["text"], "revealed_at": row["revealed_at"],
                          "cite": cite(g, row["revealed_at"])} if row else None}
    return finish(answer, bookmark)


def render_passage(a: dict) -> str:
    p = a["passage"]
    if p is None:
        return f"{a['book']} · bookmark: {a['bookmark_text']}\nThe reader has not reached that passage."
    return (f"{a['book']} · bookmark: {a['bookmark_text']}\n{cite_text(p['cite'])}\n\n"
            + "\n\n".join(" ".join(para.split()) for para in re.split(r"\n\s*\n", p["text"]) if para.strip()))

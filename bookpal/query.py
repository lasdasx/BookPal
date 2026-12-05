"""The query layer: bookmark-gated reads of a book's graph in book.rl.

The Cypher lives in queries.cypher, shared with the browser viewer. This module runs it and adds what
Cypher alone does not do here:

  - the bookmark: a chapter or passage number turned into a passage order;
  - people: nodes joined by revealed SAME_AS links are merged into one person;
  - a second gate: every row is checked for revealed_at / superseded_at past the bookmark, and a
    SpoilerError is raised instead of returning it. The Cypher already filters; this catches a query
    that forgets to. Rows carry revealed_at for every fact, relationship, entity and passage they hold;
    a passage's text is covered through the passage's revealed_at, not checked on its own.
"""

import re
from dataclasses import dataclass, field
from pathlib import Path

import relate

from bookpal.books import Book

QUERIES_PATH = Path(__file__).with_name("queries.cypher")
GATED_KEYS = ("revealed_at", "superseded_at")


class SpoilerError(RuntimeError):
    """A query returned something revealed after the bookmark."""


def load_queries(path: Path = QUERIES_PATH) -> dict[str, str]:
    queries = {}
    for block in re.split(r"^// name: ", path.read_text(encoding="utf-8"), flags=re.M)[1:]:
        name, body = block.split("\n", 1)
        queries[name.strip()] = "\n".join(l for l in body.splitlines() if not l.lstrip().startswith("//")).strip()
    return queries


def check_gate(value, bookmark: int, where: str = "result") -> None:
    """Raise SpoilerError if any revealed_at or superseded_at anywhere in `value` is past the bookmark."""
    if isinstance(value, dict):
        for k, v in value.items():
            if k in GATED_KEYS and isinstance(v, int) and v > bookmark:
                raise SpoilerError(f"{where}: {k}={v} is past the bookmark {bookmark} in {str(value)[:200]}")
            check_gate(v, bookmark, where)
    elif isinstance(value, (list, tuple)):
        for v in value:
            check_gate(v, bookmark, where)


@dataclass
class Person:
    """One person (or place, item...) as the reader knows them at a bookmark. `members` are the graph
    nodes merged into it: more than one once a SAME_AS link is revealed."""
    id: str
    name: str
    type: str
    revealed_at: int
    members: list[str]
    names: list[dict] = field(default_factory=list)       # {name, revealed_at}: every name known by the bookmark
    identities: list[dict] = field(default_factory=list)  # the SAME_AS reveals that merged the members


class Graph:
    """A book's graph, opened read-only."""

    def __init__(self, book: Book, path: Path | None = None):
        """Open the book's book.rl, or the store at `path` (used by tests with a hand-made graph)."""
        path = path or book.dir / "book.rl"
        if not path.exists():
            raise SystemExit(f"{path} is missing: run `bookpal load {book.slug} <run>` first")
        self.book = book
        self.db = relate.connect(str(path), read_only=True)
        self.queries = load_queries()
        self.chapters = self._rows("chapters", {"bookmark": 0})
        self.last_passage = self.chapters[-1]["last_passage"]
        self._people: dict[int, dict[str, Person]] = {}

    def _rows(self, name: str, params: dict) -> list[dict]:
        return [dict(r) for r in self.db.execute(self.queries[name], params)]

    def run(self, query: str, bookmark: int, /, **params) -> list[dict]:
        """Run the named query from queries.cypher at the bookmark, and check the rows."""
        rows = self._rows(query, {"bookmark": bookmark, **params})
        check_gate(rows, bookmark, f"query {query}")
        return rows

    # ------------------------------------------------------------ bookmark

    def bookmark(self, chapter: int | None = None, passage: int | None = None) -> int:
        """The passage order for 'the end of chapter N' or 'passage N'."""
        if (chapter is None) == (passage is None):
            raise ValueError("give either a chapter or a passage")
        if chapter is not None:
            for c in self.chapters:
                if c["n"] == chapter:
                    return c["last_passage"]
            raise ValueError(f"chapter must be 1-{len(self.chapters)}")
        if not 1 <= passage <= self.last_passage:
            raise ValueError(f"passage must be 1-{self.last_passage}")
        return passage

    def chapter_of(self, order: int) -> int:
        for c in self.chapters:
            if c["first_passage"] <= order <= c["last_passage"]:
                return c["n"]
        raise ValueError(f"no chapter holds passage {order}")

    def describe(self, bookmark: int) -> str:
        ch = self.chapter_of(bookmark)
        where = (f"end of chapter {ch}" if bookmark == self.chapters[ch - 1]["last_passage"]
                 else f"chapter {ch}, passage {bookmark}")
        return f"{where} (passage {bookmark} of {self.last_passage})"

    # ------------------------------------------------------------ people

    def people(self, bookmark: int) -> dict[str, Person]:
        """Every revealed entity id -> the Person it belongs to at the bookmark. Merged members share one
        Person, named after the member the reader met first."""
        if bookmark in self._people:
            return self._people[bookmark]
        cast = {e["id"]: e for e in self.run("cast", bookmark)}
        identities = [{**i, "entity": i["entity"]["id"], "same_as": i["same_as"]["id"]}
                      for i in self.run("identities", bookmark)]

        parent = {eid: eid for eid in cast}

        def root(x):
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        for i in identities:
            parent[root(i["entity"])] = root(i["same_as"])
        groups: dict[str, list[str]] = {}
        for eid in cast:
            groups.setdefault(root(eid), []).append(eid)

        people = {}
        for members in groups.values():
            members.sort(key=lambda m: (cast[m]["revealed_at"], m))
            main = cast[members[0]]
            links = [i for i in identities if i["entity"] in members]
            # A merged member's names are known as this person's only from the reveal that links it to the
            # main member: along a chain of links, the latest reveal on the earliest-completed route.
            joined_at = {main["id"]: 0}
            changed = True
            while changed:
                changed = False
                for i in links:
                    for a, b in ((i["entity"], i["same_as"]), (i["same_as"], i["entity"])):
                        if b in joined_at:
                            at = max(joined_at[b], i["revealed_at"])
                            if at < joined_at.get(a, float("inf")):
                                joined_at[a] = at
                                changed = True
            names, seen = [], set()
            for m in members:
                e = cast[m]
                for n in [{"name": e["name"], "revealed_at": e["revealed_at"]}, *e["aliases"]]:
                    if n["name"].lower() not in seen:
                        seen.add(n["name"].lower())
                        names.append({"name": n["name"], "revealed_at": max(n["revealed_at"], joined_at.get(m, 0))})
            person = Person(id=main["id"], name=main["name"], type=main["type"], revealed_at=main["revealed_at"],
                            members=members, names=names, identities=links)
            for m in members:
                people[m] = person
        self._people[bookmark] = people
        return people

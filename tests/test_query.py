"""The query layer and `bookpal ask`, against the committed Hound graph (books/hound/book.rl)."""

import json
import re

import pytest

from bookpal import ask
from bookpal.books import get_book
from bookpal.query import Graph, SpoilerError, check_gate, load_queries

HOUND = get_book("hound")
pytestmark = pytest.mark.skipif(not (HOUND.dir / "book.rl").exists(), reason="run `bookpal load hound haiku` first")


@pytest.fixture(scope="module")
def g():
    return Graph(HOUND)


def end_of(g, chapter):
    return g.bookmark(chapter=chapter)


def names_part(value):
    """An answer without the book's own words: quotes, and the wording of facts and events. Those are
    checked by the revealed_at gate; what is left is what our code assembles (names, chains, reveals)."""
    if isinstance(value, dict):
        wording = value.get("kind") in ("fact", "event", "claim")
        return {k: names_part(v) for k, v in value.items()
                if k not in ("quote", "fact", "query", "book") and not (wording and k == "text")}
    if isinstance(value, list):
        return [names_part(v) for v in value]
    return value


def strip_query(answer):
    return {k: v for k, v in answer.items() if k != "query"}


def test_queries_file_parses_and_every_query_takes_the_bookmark():
    queries = load_queries()
    assert {"find_name", "facts_about", "connect_paths", "recap_events", "map_links", "search"} <= set(queries)
    for name, q in queries.items():
        assert "//" not in q, name
        if name not in ("book", "chapters"):
            assert "$bookmark" in q, f"{name} is not gated by the bookmark"


def test_check_gate_finds_a_late_item_anywhere():
    check_gate({"a": [{"revealed_at": 10, "superseded_at": None}]}, 10)
    with pytest.raises(SpoilerError):
        check_gate({"a": [{"x": {"revealed_at": 11}}]}, 10)
    with pytest.raises(SpoilerError):
        check_gate([{"superseded_at": 300}], 200)


def test_bookmark_from_chapter_or_passage(g):
    assert g.bookmark(chapter=1) == g.chapters[0]["last_passage"]
    assert g.bookmark(passage=5) == 5
    with pytest.raises(ValueError):
        g.bookmark(chapter=99)
    with pytest.raises(ValueError):
        g.bookmark(passage=0)


def test_a_name_revealed_later_gets_the_same_answer_as_a_name_not_in_the_book(g):
    b = end_of(g, 9)
    assert strip_query(ask.who_is(g, b, "Vandeleur")) == strip_query(ask.who_is(g, b, "Moriarty"))
    later = ask.who_is(g, 289, "Mr. Vandeleur")
    assert later["found"] and later["person"]["id"] == "mr_stapleton"


def test_the_stranger_merges_into_holmes_at_the_reveal(g):
    before = ask.who_is(g, 247, "the man on the tor")
    after = ask.who_is(g, 248, "the man on the tor")
    assert before["person"]["id"] == "moor_stranger" and not before["identities"]
    assert after["person"]["id"] == "sherlock_holmes"
    assert "the man on the tor" in [n["name"] for n in after["person"]["names"]]
    assert any(f["text"].startswith("Watson wonders whether the stranger") for f in after["facts"])
    # Holmes himself does not gain the stranger's names before the reveal.
    assert "the man on the tor" not in [n["name"] for n in ask.who_is(g, 247, "Holmes")["person"]["names"]]


def test_an_overturned_relationship_moves_to_earlier_beliefs(g):
    at_200 = ask.who_is(g, 200, "Miss Stapleton")
    assert [r["type"] for r in at_200["relationships"] if r["to"] == "Mr. Stapleton"] == ["sister of"]
    assert at_200["earlier_relationships"] == []
    at_300 = ask.who_is(g, 300, "Miss Stapleton")
    assert "wife of" in [r["type"] for r in at_300["relationships"] if r["to"] == "Mr. Stapleton"]
    assert [r["type"] for r in at_300["earlier_relationships"]] == ["sister of"]


def test_the_family_link_appears_only_after_its_reveal(g):
    def chains(chapter):
        return [p["chain"] for p in ask.connect(g, end_of(g, chapter), "Stapleton", "Sir Henry")["paths"]]
    assert ["Mr. Stapleton", "Rodger Baskerville", "Henry Baskerville"] not in chains(14)
    assert ["Mr. Stapleton", "Rodger Baskerville", "Henry Baskerville"] in chains(15)


def test_connect_quotes_come_from_passages_before_the_bookmark(g):
    answer = ask.connect(g, end_of(g, 15), "Stapleton", "Sir Henry")
    son_of = next(s for p in answer["paths"] for s in p["steps"] if s["type"] == "son of")
    assert "son of that Rodger Baskerville" in son_of["quote"]
    assert all(s["cite"]["passage"] <= answer["bookmark"] for p in answer["paths"] for s in p["steps"])


def test_same_person_and_fact_fallback(g):
    same = ask.connect(g, end_of(g, 15), "Beryl Garcia", "Miss Stapleton")
    assert same["same_person"]["name"] == "Miss Stapleton"
    facts = ask.connect(g, end_of(g, 9), "the postmaster", "Barrymore")
    assert facts["via"] == "facts" and facts["paths"][0]["steps"][0]["quote"]


def test_fact_fallback_shows_a_recorded_relationship_where_there_is_one(g):
    answer = ask.connect(g, end_of(g, 9), "John Clayton", "Dr. Watson")
    assert answer["via"] == "facts"
    first, second = answer["paths"][0]["steps"]
    assert "fact" in first and "type" not in first          # Clayton and Holmes: only a fact links them
    assert second["type"] == "friend of" and "fact" not in second   # Holmes and Watson: a recorded relationship
    assert "my friend Dr. Watson" in second["quote"]
    assert "friend of" in ask.render_connect(answer)


def test_recap_is_in_book_order_and_reports_reveals(g):
    answer = ask.recap(g, end_of(g, 13), since_chapter=12)
    items = [x for c in answer["chapters"] for x in c["items"]]
    assert [x["revealed_at"] for x in items] == sorted(x["revealed_at"] for x in items)
    kinds = {(x["kind"], x["text"]) for x in items}
    assert ("reveal", "the stranger on the moor turned out to be Sherlock Holmes") in kinds
    assert ("new_name", "Mr. Stapleton is also called “Mr. Vandeleur”") in kinds


def test_map_merges_people_and_drops_overturned_links(g):
    early, late = ask.character_map(g, 200), ask.character_map(g, 300)
    assert ("miss_stapleton", "mr_stapleton", "sister of") in {(e["from"], e["to"], e["type"]) for e in early["edges"]}
    assert ("miss_stapleton", "mr_stapleton", "sister of") not in {(e["from"], e["to"], e["type"]) for e in late["edges"]}
    assert "moor_stranger" not in {n["id"] for n in ask.character_map(g, 341)["nodes"]}


def test_no_later_name_leaks_at_any_chapter_end(g):
    """At every chapter end, ask about everyone, map, recap and a few connections. No name our code puts
    in an answer may be one revealed only later, unless the book's text up to the bookmark already uses
    it or it is part of a name already known."""
    final = g.run("cast", g.last_passage)
    names = [(e["name"], e["revealed_at"]) for e in final]
    names += [(a["name"], a["revealed_at"]) for e in final for a in e["aliases"]]
    passages = {p["id"]: p for p in g.run("passages", g.last_passage, ids=[f"P{i:04d}" for i in range(1, g.last_passage + 1)])}
    for c in g.chapters:
        b = c["last_passage"]
        text_so_far = " ".join(p["text"] for p in passages.values() if p["revealed_at"] <= b).lower()
        known = " | ".join(n.lower() for n, at in names if at <= b)
        hidden = {n for n, at in names
                  if at > b and len(n) > 3 and n.lower() not in text_so_far and n.lower() not in known}
        answers = [ask.character_map(g, b), ask.recap(g, b, since_chapter=1)]
        answers += [ask.who_is(g, b, p.name) for p in {p.id: p for p in g.people(b).values()}.values()]
        answers += [ask.connect(g, b, x, y) for x, y in [("Stapleton", "Henry Baskerville"), ("Holmes", "Selden"),
                                                         ("Watson", "Laura Lyons")]]
        dump = json.dumps(names_part(answers), ensure_ascii=False)
        leaked = sorted(n for n in hidden if re.search(r"\b" + re.escape(n) + r"\b", dump, re.I))
        assert not leaked, f"end of chapter {c['n']}: {leaked}"


@pytest.mark.parametrize("name, bookmark, expected", [
    ("Miss Stapleton", 90, None),           # she is met at 98; Mr. Stapleton is not "Miss"
    ("Mrs. Mortimer", 90, None),            # she is met at 98; Dr. Mortimer is not "Mrs."
    ("Mrs. Stapleton", 136, None),          # that name is revealed at 309
    ("Mrs. Stapleton", 309, "miss_stapleton"),
    ("Mr. Barrymore", 52, "barrymore"),     # a title the person is not known by otherwise still fits
    ("Henry", 52, "henry_baskerville"),     # "Sir Henry" without the title
    ("the postmaster", 199, "james_postmaster_son"),
    ("John", 136, "john_clayton"),          # a whole word, not the start of "Johnson"
])
def test_name_matching(g, name, bookmark, expected):
    answer = ask.who_is(g, bookmark, name)
    if expected is None:
        assert strip_query(answer) == strip_query(ask.who_is(g, bookmark, "Moriarty"))
    else:
        assert answer["person"]["id"] == expected


@pytest.mark.parametrize("name", ["", "  ", ".", "(", "the", "of the", "L. L."])
def test_empty_or_small_word_names_match_no_one(g, name):
    answer = ask.who_is(g, 136, name)
    assert not answer["found"] and answer["candidates"] == [] and answer["also"] == []


@pytest.mark.parametrize("name, reveal, before, after", [
    ("the man on the tor", 248, "moor_stranger", "sherlock_holmes"),
    ("Mr. Vandeleur", 289, None, "mr_stapleton"),
    ("Beryl Garcia", 322, None, "miss_stapleton"),
])
def test_answers_change_exactly_at_the_reveal(g, name, reveal, before, after):
    def who(b):
        a = ask.who_is(g, b, name)
        return a["person"]["id"] if a["found"] else None
    assert who(reveal - 1) == before
    assert who(reveal) == after


def test_an_overturn_is_hidden_until_it_happens(g):
    rows = g.run("relationships_of", 252, ids=["miss_stapleton"])
    assert all(r["superseded_at"] is None for r in rows)
    sister = next(r for r in g.run("relationships_of", 253, ids=["miss_stapleton"]) if r["type"] == "sister of")
    assert sister["superseded_at"] == 253


def test_passage_and_evidence_queries_stop_at_the_bookmark(g):
    assert [p["id"] for p in g.run("passages", 100, ids=["P0050", "P0101"])] == ["P0050"]
    assert all(e["revealed_at"] <= 100 for e in g.run("evidence", 100, ids=[f"F{i:04d}" for i in range(1, 600)]))


def test_every_entity_in_a_result_carries_its_reveal_point(g):
    """So that the second gate covers people, claimants and path nodes, not only facts and relationships."""
    b = g.last_passage
    refs = [r[k] for r in g.run("relationships_of", b, ids=["mr_stapleton"]) for k in ("from", "to")]
    refs += [r[k] for r in g.run("map_links", b) for k in ("from", "to")]
    refs += [r[k] for r in g.run("identities", b) for k in ("entity", "same_as")]
    refs += [r["claimed_by"] for r in g.run("facts_about", b, ids=["henry_baskerville"]) if r["claimed_by"]]
    refs += [n for r in g.run("connect_paths", b, from_ids=["mr_stapleton"], to_ids=["henry_baskerville"]) for n in r["nodes"]]
    refs += [r[k] for r in g.run("recap_overturned", b, since=0) if r["what"] == "relationship" for k in ("from", "to")]
    assert refs and all(isinstance(r, dict) and isinstance(r.get("revealed_at"), int) for r in refs)


def test_a_surname_both_people_share_does_not_pick_the_quote(g):
    answer = ask.connect(g, 252, "Stapleton", "Miss Stapleton")
    sister = next(s for p in answer["paths"] for s in p["steps"] if s["type"] == "sister of")
    assert "my sister" in sister["quote"]


def test_recap_checks_its_start_chapter(g):
    with pytest.raises(ValueError):
        ask.recap(g, end_of(g, 3), since_chapter=0)
    with pytest.raises(ValueError):
        ask.recap(g, end_of(g, 3), since_chapter=4)


@pytest.fixture(scope="module")
def bad_data(tmp_path_factory):
    """A tiny graph with the mistakes the Hound data does not happen to contain: a relationship and a
    claim revealed before the person at their other end, and an alias revealed before its person.
    The queries must still hide that person until the bookmark reaches them."""
    import relate
    path = tmp_path_factory.mktemp("bad") / "bad.rl"
    db = relate.connect(str(path))
    for q in [
        "CREATE (:Book {slug: 'bad', title: 'Bad', author: 'x', passages: 10})",
        "CREATE (:Chapter {n: 1, title: 'One', first_passage: 1, last_passage: 10, words: 100})",
        "UNWIND range(1, 10) AS o CREATE (:Passage {id: 'P' + right('000' + toString(o), 4), order: o, chapter: 1, "
        "text: 'Ann met Bob.', words: 3})",
        "CREATE (:Entity:Character {id: 'ann', name: 'Ann', type: 'character', revealed_at: 1, aliases: [], "
        "alias_revealed_at: []})",
        "CREATE (:Entity:Character {id: 'bob', name: 'Bob', type: 'character', revealed_at: 8, aliases: ['Bee'], "
        "alias_revealed_at: [2]})",
        "MATCH (a {id: 'ann'}), (b {id: 'bob'}) CREATE (a)-[:RELATED_TO {id: 'R1', type: 'knows', revealed_at: 2, "
        "superseded_at: null, passage: 'P0002'}]->(b)",
        "MATCH (a {id: 'ann'}), (b {id: 'bob'}), (p:Passage {order: 3}) "
        "CREATE (f:Fact:Claim {id: 'F1', kind: 'claim', text: 'Ann is kind.', revealed_at: 3, superseded_at: null, "
        "chapter: 1}), (f)-[:ABOUT]->(a), (f)-[:CLAIMED_BY]->(b), (f)-[:EVIDENCED_BY]->(p)",
    ]:
        db.execute(q)
    db.close()
    return Graph(HOUND, path=path)


def test_queries_hide_a_person_revealed_after_things_that_point_to_them(bad_data):
    b = 5
    assert [e["id"] for e in bad_data.run("cast", b)] == ["ann"]
    assert bad_data.run("relationships_of", b, ids=["ann"]) == []
    assert bad_data.run("map_links", b) == []
    assert [f["claimed_by"] for f in bad_data.run("facts_about", b, ids=["ann"])] == [None]
    assert bad_data.run("recap_new_names", b, since=0) == []
    assert bad_data.run("find_name", b, name="Bee") == []
    assert bad_data.run("connect_paths", b, from_ids=["ann"], to_ids=["bob"]) == []
    # From Bob's reveal on, all of it shows.
    assert len(bad_data.run("relationships_of", 8, ids=["ann"])) == 1

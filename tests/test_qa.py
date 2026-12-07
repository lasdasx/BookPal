"""`bookpal qa`: retrieval, the citation check and the cache, against the committed Hound graph. No LLM is
called: call_claude is replaced by a stub."""

import re

import pytest

from bookpal import qa
from bookpal.books import get_book
from bookpal.query import Graph, SpoilerError

HOUND = get_book("hound")
pytestmark = pytest.mark.skipif(not (HOUND.dir / "book.rl").exists(), reason="run `bookpal load hound haiku` first")


@pytest.fixture(scope="module")
def g():
    return Graph(HOUND)


@pytest.fixture(scope="module")
def model():
    from bookpal.ingest import embed
    return embed.model()


def ids(people):
    return [p.id for p in people]


@pytest.mark.parametrize("question, bookmark, expected", [
    ("how do I know Stapleton?", 199, ["mr_stapleton"]),
    ("Who is Miss Stapleton really?", 199, ["miss_stapleton"]),          # the longer name wins its words
    ("Is Barrymore hiding something?", 136, ["barrymore"]),
    ("what is the hound?", 52, ["baskerville_hound"]),
    ("Did Sir Henry like the Stapletons?", 199, ["henry_baskerville", "mr_stapleton"]),
    ("who is the man on the tor?", 247, ["moor_stranger"]),
    ("who is the man on the tor?", 248, ["sherlock_holmes"]),             # merged into Holmes at the reveal
    ("who is Mrs. Stapleton?", 136, []),                                  # that name is revealed at 309
    ("who is Mrs. Stapleton?", 309, ["miss_stapleton"]),
    ("Is Mr. Barrymore loyal?", 136, ["barrymore"]),                      # a title he is not known by fits
    ("what happened in the last chapter?", 199, []),
])
def test_people_named_in_the_question(g, question, bookmark, expected):
    assert ids(qa.people_in(g, bookmark, question)) == expected


def test_a_shared_surname_brings_in_several_people_up_to_the_cap(g):
    found = qa.people_in(g, g.bookmark(chapter=14), "Who are the Baskervilles?")
    assert len(found) == qa.MAX_PEOPLE
    assert all("Baskerville" in p.name for p in found)


def test_the_facts_never_cite_past_the_bookmark(g, model):
    """At every chapter end, every passage the facts block cites is at or before the bookmark."""
    questions = ["how do I know Stapleton?", "Who is Miss Stapleton really?", "what happened so far?",
                 "How are Holmes and Selden connected?", "What is the hound?"]
    for c in g.chapters:
        b = c["last_passage"]
        for q in questions:
            facts = qa.gather(g, b, q, embed_model=model)
            assert facts.passages, (c["n"], q)
            assert max(facts.passages) <= b, (c["n"], q, max(facts.passages))


def test_the_people_in_a_named_person_s_story_come_too(g, model):
    """ "Who killed Sir Charles?" at the end of chapter 13: his facts keep naming Stapleton, so Stapleton's
    facts (Holmes calls it murder at ¶257 and ¶288) are given too."""
    facts = qa.gather(g, g.bookmark(chapter=13), "Who killed Sir Charles?", embed_model=model)
    assert "mr_stapleton" in ids(facts.related) and "ALSO IN THEIR STORY: MR. STAPLETON" in facts.text
    section = re.split(r"\n\n(?=[A-Z][A-Z .']+\n)", facts.text.split("ALSO IN THEIR STORY: MR. STAPLETON")[1])[0]
    assert "¶257" in section and "murder" in section
    # Not when the question already names several people.
    assert qa.gather(g, g.bookmark(chapter=13), "Who are the Baskervilles?", embed_model=model).related == []


def test_recap_only_when_asked_or_no_one_is_named(g, model):
    b = g.bookmark(chapter=9)
    assert "RECAP" in qa.gather(g, b, "what happened in the last chapter?", embed_model=model).text
    assert "RECAP" in qa.gather(g, b, "what is going on with the light on the moor?", embed_model=model).text
    assert "RECAP" not in qa.gather(g, b, "who is Barrymore?", embed_model=model).text


@pytest.mark.parametrize("text, expected", [
    ("He came (ch 7 ¶123).", {123}),
    ("See ch 9 ¶180–183 and ¶12-¶13.", {180, 181, 182, 183, 12, 13}),
    ("No citation here.", set()),
])
def test_cited_passages(text, expected):
    assert qa.cited_passages(text) == expected


def test_a_citation_past_the_bookmark_withholds_the_answer(g):
    b = g.bookmark(chapter=9)
    facts = qa.Facts(text="", passages={120})
    assert qa.check_citations(g, b, "fine (ch 7 ¶120), and ¶121", facts.passages) == [121]
    for late in (f"(ch 9 ¶{b + 1})", f"(ch 9 ¶{b - 2}–{b + 3})", "as chapter 12 shows"):
        with pytest.raises(SpoilerError):
            qa.check_citations(g, b, late, facts.passages)


def test_answer_calls_once_then_reads_the_cache(g, model, tmp_path, monkeypatch):
    calls = []

    def fake(model_name, system, user):
        calls.append(user)
        return {"text": "Stapleton is a naturalist (ch 7 ¶123).", "stats": {"seconds": 0}}

    monkeypatch.setattr(qa, "call_claude", fake)
    b = g.bookmark(chapter=9)
    first = qa.answer(g, b, "who is Stapleton?", embed_model=model, cache_dir=tmp_path)
    again = qa.answer(g, b, "who is Stapleton?", embed_model=model, cache_dir=tmp_path)
    assert len(calls) == 1 and not first["cached"] and again["cached"]
    assert again["answer"] == first["answer"] and again["cited"] == [123] and again["unchecked_citations"] == []
    assert "QUESTION\nwho is Stapleton?" in calls[0] and "WHO IS MR. STAPLETON" in calls[0]


def test_an_answer_citing_past_the_bookmark_is_withheld(g, model, tmp_path, monkeypatch):
    monkeypatch.setattr(qa, "call_claude", lambda *a: {"text": "Later (ch 14 ¶300).", "stats": {}})
    with pytest.raises(SpoilerError):
        qa.answer(g, g.bookmark(chapter=9), "who is Stapleton?", embed_model=model, cache_dir=tmp_path)


def test_an_empty_question_is_refused(g):
    with pytest.raises(ValueError):
        qa.answer(g, 100, "   ")

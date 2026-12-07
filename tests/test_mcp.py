"""The bookmark-gated MCP server (`bookpal mcp`), in-process and over a real stdio connection."""

import asyncio
import re
import sys

import pytest
from mcp import Client, StdioServerParameters

from bookpal import ask
from bookpal.books import REPO_ROOT, get_book
from bookpal.ingest import embed
from bookpal.mcp_server import build_server
from bookpal.query import Graph, SpoilerError

HOUND = get_book("hound")
pytestmark = pytest.mark.skipif(not (HOUND.dir / "book.rl").exists(), reason="run `bookpal load hound haiku` first")
TOOLS = {"reading_position", "who_is", "connect", "recap", "character_map", "search", "read_passage"}
# Arguments that would let the model move the bookmark or read past it.
FORBIDDEN_ARGS = {"bookmark", "passage", "chapter", "position", "revealed_at", "statement", "cypher", "query_text"}


@pytest.fixture(scope="module")
def g():
    return Graph(HOUND)


def call(server, tool: str, **arguments):
    """Call a tool in-process. Returns (text, is_error)."""
    async def go():
        async with Client(server) as client:
            result = await client.call_tool(tool, arguments)
            return result.content[0].text, result.is_error
    return asyncio.run(go())


def list_tools(server):
    async def go():
        async with Client(server) as client:
            return (await client.list_tools()).tools, client.instructions
    return asyncio.run(go())


def test_only_gated_tools_and_none_takes_a_bookmark(g):
    tools, instructions = list_tools(build_server(g, g.bookmark(chapter=9)))
    assert {t.name for t in tools} == TOOLS
    for t in tools:
        args = set(t.input_schema.get("properties", {}))
        assert not args & FORBIDDEN_ARGS, f"{t.name} takes {args & FORBIDDEN_ARGS}"
        assert t.annotations.read_only_hint, t.name
    assert "end of chapter 9" in instructions


def test_answers_are_the_ask_answers_at_every_chapter_end(g):
    """The MCP tools return exactly what `bookpal ask` renders, so test_query's leak sweep covers them too."""
    for c in g.chapters:
        b = c["last_passage"]
        server = build_server(g, b)
        assert call(server, "character_map") == (ask.render_map(ask.character_map(g, b)), False)
        assert call(server, "recap", since_chapter=1) == (ask.render_recap(ask.recap(g, b, since_chapter=1)), False)
        assert call(server, "recap") == (ask.render_recap(ask.recap(g, b)), False)
        for name in ["Stapleton", "Holmes", "the man on the tor", "Vandeleur", "Laura Lyons"]:
            assert call(server, "who_is", name=name) == (ask.render_who_is(ask.who_is(g, b, name)), False), (c["n"], name)
        assert call(server, "who_is", name="Stapleton", all_facts=True)[0] == \
            ask.render_who_is(ask.who_is(g, b, "Stapleton"), show_all=True)
        for a, z in [("Stapleton", "Henry Baskerville"), ("Watson", "Laura Lyons")]:
            assert call(server, "connect", name_a=a, name_b=z) == (ask.render_connect(ask.connect(g, b, a, z)), False)


def test_a_later_name_is_unknown_and_the_bookmark_cannot_move(g):
    server = build_server(g, g.bookmark(chapter=9))
    text, err = call(server, "who_is", name="Vandeleur")
    assert not err and "No one called “Vandeleur” so far" in text
    text, _ = call(server, "reading_position")
    assert "end of chapter 9" in text and "Chapters read: 1-9 of 15" in text
    assert g.chapters[8]["title"] in text and g.chapters[9]["title"] not in text  # no later chapter title
    # An extra argument naming a bookmark is ignored: the answer stays at the server's bookmark.
    text, err = call(server, "who_is", name="Vandeleur", bookmark=341)
    assert not err and "No one called “Vandeleur” so far" in text


def test_a_passage_bookmark_inside_a_chapter(g):
    server = build_server(g, 250)
    text, _ = call(server, "reading_position")
    assert "chapter 12 in part" in text and "passage 250 of 341" in text
    assert "The reader's bookmark: chapter 12, passage 250 (passage 250 of 341)." in list_tools(server)[1]


@pytest.mark.parametrize("tool, arguments, message", [
    ("recap", {"since_chapter": 10}, "since_chapter must be 1-9"),
    ("recap", {"since_chapter": 0}, "since_chapter must be 1-9"),
    ("who_is", {"name": "  "}, "name is empty"),
    ("who_is", {"name": "x" * 201}, "longer than 200"),
    ("connect", {"name_a": "Holmes", "name_b": ""}, "name_b is empty"),
    ("search", {"query": "the moor", "k": 0}, "k must be 1-10"),
    ("search", {"query": "the moor", "k": 11}, "k must be 1-10"),
    ("read_passage", {"number": 0}, "number must be 1-"),
    ("read_passage", {"number": 999}, "number must be 1-"),
])
def test_bad_arguments_are_refused(g, tool, arguments, message):
    text, err = call(build_server(g, g.bookmark(chapter=9)), tool, **arguments)
    assert err and message in text


def test_read_passage_reads_up_to_the_bookmark_only(g):
    b = g.bookmark(chapter=9)
    server = build_server(g, b)
    text, err = call(server, "read_passage", number=b)
    assert not err and text == ask.render_passage(ask.passage(g, b, b))
    assert f"ch 9 ¶{b}" in text and len(text) > 300
    text, err = call(server, "read_passage", number=b + 1)
    assert err and str(b + 1) not in text.split(":")[0]
    assert ask.passage(g, b, b + 1)["passage"] is None  # the same answer as for a passage that does not exist
    assert ask.passage(g, b, 0)["passage"] is None


def test_a_spoiler_caught_by_the_gate_is_withheld_without_its_content(g, monkeypatch):
    def leaky(*args, **kwargs):
        raise SpoilerError("answer who-is: revealed_at=289 is past the bookmark 199 in {'name': 'Vandeleur'}")
    monkeypatch.setattr(ask, "who_is", leaky)
    text, err = call(build_server(g, 199), "who_is", name="Stapleton")
    assert err and "withheld" in text
    assert "Vandeleur" not in text and "289" not in text


def test_an_unexpected_error_does_not_reach_the_model(g, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("secret: Stapleton is Vandeleur")
    monkeypatch.setattr(ask, "character_map", broken)
    text, err = call(build_server(g, 199), "character_map")
    assert err and "Vandeleur" not in text


@pytest.mark.skipif(not embed.CACHE_DIR.exists(), reason="the embedding model is not downloaded (run `bookpal ingest`)")
def test_search_stays_before_the_bookmark(g):
    model = embed.model()
    b = g.bookmark(chapter=9)
    text, err = call(build_server(g, b, embed_model=model), "search", query="a light on the moor at night", k=5)
    assert not err
    assert text == ask.render_search(ask.search(g, b, "a light on the moor at night", k=5, model=model))
    chapters = [int(x) for x in re.findall(r"ch (\d+) ¶", text)]
    assert len(chapters) == 5 and max(chapters) <= 9


def test_a_real_stdio_session():
    """Start `bookpal mcp` as a subprocess, the way Claude Code does, and ask it something."""
    params = StdioServerParameters(command=sys.executable, args=["-m", "bookpal.cli", "mcp", "hound", "--chapter", "9"],
                                   cwd=str(REPO_ROOT))

    async def go():
        async with Client(params, read_timeout_seconds=60) as client:
            tools = {t.name for t in (await client.list_tools()).tools}
            who = await client.call_tool("who_is", {"name": "Vandeleur"})
            sister = await client.call_tool("who_is", {"name": "Miss Stapleton"})
            return tools, who.content[0].text, sister.content[0].text, client.instructions
    tools, who, sister, instructions = asyncio.run(go())
    assert tools == TOOLS
    assert "No one called “Vandeleur” so far" in who
    assert "sister of" in sister and "wife" not in sister.lower()
    assert "Answer only from what these tools return" in instructions

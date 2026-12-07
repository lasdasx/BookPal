"""`bookpal mcp`: a bookmark-gated MCP server, so an agent can answer questions about a book without spoiling it.

The bookmark is set once, when the server starts (`bookpal mcp hound --chapter 9`), and no tool takes one:
the model cannot ask about anything past where the reader is. There is no raw Cypher tool either (Relate's
own `relate serve --mcp` offers one, which could read past the bookmark). Every tool is a thin wrapper over
`bookpal ask`, so its answers pass the same two gates: the Cypher filters by the bookmark, and
query.check_gate refuses any row or answer that holds something revealed later.

Tools return the same text `bookpal ask` prints, with a citation (chapter and passage) on every line.
"""

import logging
from concurrent.futures import Future, ThreadPoolExecutor

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from bookpal import ask
from bookpal.books import Book
from bookpal.query import Graph, SpoilerError

MAX_TEXT = 200   # longest name or search text a tool accepts
MAX_K = 10       # most passages search returns
READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
log = logging.getLogger("bookpal.mcp")

INSTRUCTIONS = """\
BookPal is a spoiler-free companion for {title} by {author}. The reader's bookmark: {where}. \
These tools only know the book up to that point: a person, name or event the reader has not reached yet \
does not exist for them, and gets the same answer as a name that is not in the book at all.

When you answer the reader:
- Answer only from what these tools return. Do not add what you may know about the book from elsewhere: \
that would spoil it. If the tools do not cover something, say it has not come up yet in what they have read.
- Never hint that more is to come ("this will matter later", "keep an eye on him"). That includes doubt: \
when asked who someone "really" is or whether something is "actually" true, state what the book has shown \
as plainly as for any other question. Do not add "whether this is what it seems", "the tools can't say yet" \
or "nothing has been overturned yet": a hedge on one answer and not on others is itself a spoiler.
- Cite the chapter and passage the tools give (e.g. "ch 7 ¶128") for what you state.
- Claims are labelled with who made them: a claim is what a character says, not necessarily true. \
Items under "Believed earlier, later overturned" or marked "No longer true" were once believed and are no longer true.
- The bookmark is fixed for this session. If the reader has read further, they restart the server with \
a later bookmark; you cannot move it.
"""


def build_server(g: Graph, bookmark: int, embed_model=None) -> MCPServer:
    """The MCP server for one book at one bookmark. `embed_model`: the embedding model for search, loaded or
    a Future of it (being loaded in the background); loaded on the first search if not given."""
    book: Book = g.book
    # The tools are async but do their (millisecond) graph work inline: a Relate connection may only be used
    # from the thread that opened it, and the SDK would run plain functions in worker threads.
    model = {"embed": embed_model}

    server = MCPServer(
        name="bookpal",
        title=f"BookPal: {book.title}",
        instructions=INSTRUCTIONS.format(title=book.title, author=book.author, where=g.describe(bookmark)),
    )

    def answer(tool: str, fn) -> str:
        try:
            return fn()
        except SpoilerError:
            # The message names what was withheld: log only that it happened, and tell the model nothing.
            log.error("a %s answer held something past the bookmark and was withheld", tool)
            raise ToolError("That answer was withheld because it would reveal something past the "
                            "reader's bookmark. Try asking in another way.") from None

    def text_arg(value: str, what: str) -> str:
        value = value.strip()
        if not value:
            raise ToolError(f"{what} is empty")
        if len(value) > MAX_TEXT:
            raise ToolError(f"{what} is longer than {MAX_TEXT} characters")
        return value

    @server.tool(annotations=READ_ONLY)
    async def reading_position() -> str:
        """The book and how far the reader has read. Everything the other tools know stops here."""
        ch = g.chapter_of(bookmark)
        return (f"{book.title} by {book.author}\n"
                f"Bookmark: {g.describe(bookmark)}\n"
                f"Chapters read: 1-{ch} of {len(g.chapters)}"
                + ("" if bookmark == g.chapters[ch - 1]["last_passage"] else f" (chapter {ch} in part)")
                + "\nChapter titles so far:\n"
                + "\n".join(f"  {c['n']}. {c['title']}" for c in g.chapters[:ch]))

    @server.tool(annotations=READ_ONLY)
    async def who_is(name: str, all_facts: bool = False) -> str:
        """Who someone (or a place or thing) is, as far as the reader knows: other names, identity reveals,
        relationships, and what the book has said about them, each with chapter and passage. A name the
        reader has not met yet gets "No one called ... so far". If a name fits several people, the answer
        lists them: ask again with a fuller name.

        Args:
            name: a name, alias or description used in the book, e.g. "Stapleton" or "the man on the tor".
            all_facts: list every fact, not only the first 3 and latest 7.
        """
        name = text_arg(name, "name")
        return answer("who_is", lambda: ask.render_who_is(ask.who_is(g, bookmark, name), show_all=all_facts))

    @server.tool(annotations=READ_ONLY)
    async def connect(name_a: str, name_b: str) -> str:
        """How two people are connected so far: up to 3 chains of relationships, each step with a quote from
        the book. If no relationship links them yet, a chain through what the book says about both.

        Args:
            name_a: the first person's name.
            name_b: the second person's name.
        """
        a, b = text_arg(name_a, "name_a"), text_arg(name_b, "name_b")
        return answer("connect", lambda: ask.render_connect(ask.connect(g, bookmark, a, b)))

    @server.tool(annotations=READ_ONLY)
    async def recap(since_chapter: int | None = None) -> str:
        """What happened from the start of a chapter up to the bookmark, chapter by chapter: events, new
        characters, new names, identity reveals and beliefs that were overturned.

        Args:
            since_chapter: the chapter to start from (default: the chapter the bookmark is in).
        """
        last = g.chapter_of(bookmark)
        if since_chapter is not None and not 1 <= since_chapter <= last:
            raise ToolError(f"since_chapter must be 1-{last}: the reader has read chapters 1-{last}")
        return answer("recap", lambda: ask.render_recap(ask.recap(g, bookmark, since_chapter=since_chapter)))

    @server.tool(annotations=READ_ONLY)
    async def character_map() -> str:
        """Every character met so far and the relationships between them, as the reader currently
        understands them (people revealed to be one person are shown once)."""
        return answer("character_map", lambda: ask.render_map(ask.character_map(g, bookmark)))

    @server.tool(annotations=READ_ONLY)
    async def search(query: str, k: int = 3) -> str:
        """Passages from the book, up to the bookmark, closest in meaning to the query. Use it to find a
        scene or check a detail the other tools do not cover; quote and cite what you use.

        Args:
            query: what to look for, e.g. "a light on the moor at night".
            k: how many passages, 1-10.
        """
        query = text_arg(query, "query")
        if not 1 <= k <= MAX_K:
            raise ToolError(f"k must be 1-{MAX_K}")

        def run():
            if isinstance(model["embed"], Future):
                model["embed"] = model["embed"].result()
            if model["embed"] is None:
                from bookpal.ingest import embed
                model["embed"] = embed.model()
            return ask.render_search(ask.search(g, bookmark, query, k=k, model=model["embed"]))
        return answer("search", run)

    @server.tool(annotations=READ_ONLY)
    async def read_passage(number: int) -> str:
        """The full text of one passage, by its number (the ¶ in a citation such as "ch 7 ¶128"). Use it to
        check exactly what the book says: the other tools give one quote or a shortened passage. A passage
        the reader has not reached cannot be read.

        Args:
            number: the passage number, e.g. 128.
        """
        if not 1 <= number <= bookmark:
            raise ToolError(f"number must be 1-{bookmark}: the reader has read passages 1-{bookmark}")
        return answer("read_passage", lambda: ask.render_passage(ask.passage(g, bookmark, number)))

    return server


def run(book: Book, chapter: int | None = None, passage: int | None = None) -> None:
    """Serve the book over stdio at the bookmark given (the end of a chapter, or a passage)."""
    g = Graph(book)
    try:
        bookmark = g.bookmark(chapter=chapter, passage=passage)
    except ValueError as e:
        raise SystemExit(str(e)) from None
    logging.basicConfig(level=logging.INFO, format="bookpal mcp: %(message)s")  # stderr; stdout is the protocol
    log.info("serving %s at the %s", book.title, g.describe(bookmark))
    # Load the search model while the agent makes its first lookups (about a second), so a search does not wait.
    from bookpal.ingest import embed
    loading = ThreadPoolExecutor(1).submit(embed.model)
    build_server(g, bookmark, embed_model=loading).run("stdio")

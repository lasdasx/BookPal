"""`bookpal chat`: an agent that answers a reader's questions by calling the bookmark-gated tools.

  question + bookmark (+ the conversation so far)
    -> `claude -p` on the reader's own Claude plan, with the bookpal MCP server started at the bookmark as
       its only tools: no built-in tools (no file reading, no shell, no web), no other MCP servers, no
       settings, run from an empty folder so no CLAUDE.md or memory is picked up.
    -> the model calls who_is / connect / recap / search / read_passage as it sees fit. Every tool answer
       has passed both gates of the query layer, and the bookmark is fixed when the server starts.
    -> the final answer is checked like `bookpal qa`'s: a citation past the bookmark withholds it
       (SpoilerError); one not in any tool result is reported as unchecked.
    -> the answer may also be streamed as it is written (`last_chapter` given to `run`): a sentence at a
       time, each released only once it is complete and cites nothing past the bookmark. At the first
       one that does, streaming stops and the page is told to clear what it showed.

This module has two halves, because a Relate connection is tied to the thread that opened it: `run` calls
the model and touches no graph (any thread); `finish` checks the answer against the graph (the graph's
thread). Cards: for each lookup, what the viewer should show, as ids the browser resolves itself. A card
never carries the text the model typed into a tool, which could name something the reader has not reached.
"""

import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path

from bookpal import ask, qa
from bookpal.books import REPO_ROOT, Book
from bookpal.query import Graph

SYSTEM_PROMPT_PATH = Path(__file__).with_name("chat_prompt.md")
SERVER = "bookpal"
PREFIX = f"mcp__{SERVER}__"
MAX_HISTORY = 6          # earlier turns sent with a question
MAX_QUESTION = 2000      # characters
TIMEOUT = 300            # seconds for one answer
MAX_TURNS = 8            # model turns (lookups and the answer) on Bedrock
MAX_TOKENS = 1500        # longest single answer turn on Bedrock
BACKENDS = ("claude", "bedrock", "openrouter")
MAX_MENTIONED = 12       # people lit up on the map
WORKDIR = Path(tempfile.gettempdir()) / "bookpal-agent"  # empty: nothing for claude to discover here


INSTALL_HINT = "Install Claude Code (https://claude.com/claude-code), then run `claude auth login`."
LOGIN_HINT = "Claude Code is not signed in: run `claude auth login` in a terminal, then ask again."


def claude_problem() -> str | None:
    """Why the chat cannot run here, in words for the reader, or None if `claude` is installed and signed in."""
    if not shutil.which("claude"):
        return "The chat needs Claude Code, which is not installed. " + INSTALL_HINT
    try:
        proc = subprocess.run(["claude", "auth", "status", "--json"], capture_output=True, text=True, timeout=20)
        status = json.loads(proc.stdout or "{}")
    except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError):
        return None  # an older claude without `auth status`: let the first question tell
    return None if status.get("loggedIn") else LOGIN_HINT


_EMBED: Future | None = None


def embed_future() -> Future:
    """The search model, loaded once in the background and shared by every Bedrock-backed answer in this process
    (`claude -p` starts a fresh MCP server, and loads its own, for each answer)."""
    global _EMBED
    if _EMBED is None:
        from bookpal.ingest import embed
        _EMBED = ThreadPoolExecutor(1).submit(embed.model)
    return _EMBED


def default_backend() -> str:
    """`claude` (claude -p on the reader's plan) unless BOOKPAL_BACKEND says `bedrock` or `openrouter`."""
    backend = os.environ.get("BOOKPAL_BACKEND", "claude")
    if backend not in BACKENDS:
        raise SystemExit(f"BOOKPAL_BACKEND must be one of {', '.join(BACKENDS)}, not {backend!r}")
    return backend


def backend_problem(backend: str | None = None) -> str | None:
    """Why the chat cannot run here with this backend, in words for the reader, or None."""
    backend = backend or default_backend()
    if backend == "claude":
        return claude_problem()
    return provider(backend).problem()


def provider(backend: str):
    """The module that talks to the model for a hosted backend (bedrock or openrouter)."""
    if backend == "bedrock":
        from bookpal import bedrock
        return bedrock
    from bookpal import openrouter
    return openrouter


def friendly_error(detail: str) -> str:
    """A `claude -p` failure in words for the reader."""
    low = detail.lower()
    if any(w in low for w in ("/login", "not logged in", "invalid api key", "authentication", "oauth")):
        return LOGIN_HINT
    if any(w in low for w in ("usage limit", "rate limit", "limit reached", "credit")):
        return "Your Claude plan's usage limit has been reached. Try again later, or use another model with --model."
    return f"claude -p failed: {detail.strip()[:300]}"


def mcp_config(book: Book, bookmark: int) -> str:
    return json.dumps({"mcpServers": {SERVER: {
        "command": sys.executable, "args": ["-m", "bookpal.cli", "mcp", book.slug, "--passage", str(bookmark)],
        "cwd": str(REPO_ROOT)}}})


def command(book: Book, bookmark: int, model: str) -> list[str]:
    return ["claude", "-p", "--model", model,
            "--tools", "",                          # no built-in tools at all
            "--strict-mcp-config", "--mcp-config", mcp_config(book, bookmark),
            "--allowedTools", f"mcp__{SERVER}", "--permission-mode", "dontAsk",
            "--setting-sources", "", "--disable-slash-commands", "--no-session-persistence",
            "--system-prompt", SYSTEM_PROMPT_PATH.read_text(encoding="utf-8"),
            "--output-format", "stream-json", "--verbose", "--include-partial-messages"]


def user_message(question: str, history: list[dict]) -> str:
    """The question, after the last few turns of the conversation (each {question, answer})."""
    out = []
    turns = [h for h in history if h.get("question") and h.get("answer")][-MAX_HISTORY:]
    if turns:
        out.append("EARLIER IN THIS CONVERSATION")
        for h in turns:
            out += [f"Reader: {h['question'].strip()}", f"BookPal: {h['answer'].strip()}", ""]
        out.append("NEW QUESTION")
    out.append(question.strip())
    return "\n".join(out) + "\n"


# The end of a sentence or paragraph outside parentheses, where streamed text may be released.
BREAK_RE = re.compile(r"[.!?…][”’\"')\]]*(?=\s)|\n\s*\n")


def releasable(draft: str) -> int:
    """How much of `draft` is whole sentences: up to the last sentence end outside parentheses (a citation
    such as "(ch 7 ¶128, ¶130)" is never cut)."""
    depth, cut = 0, 0
    for i, ch in enumerate(draft):
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth = max(0, depth - 1)
        if depth == 0 and (m := BREAK_RE.match(draft, i)):
            cut = m.end()
    return cut


class TextGate:
    """Streams the answer a checked sentence at a time (see the module notes). Text written before a lookup
    (the model thinking aloud) is cleared from the page when the lookup starts."""

    def __init__(self, emit, bookmark: int, last_chapter: int):
        self.emit, self.bookmark, self.last_chapter = emit, bookmark, last_chapter
        self.draft, self.sent, self.blocked = "", 0, False

    def add(self, delta: str) -> None:
        if self.blocked:
            return
        self.draft += delta
        cut = releasable(self.draft)
        if cut > self.sent:
            self.release(self.draft[self.sent:cut])
            self.sent = cut

    def release(self, chunk: str) -> None:
        late, late_ch = qa.late_citations(chunk, self.bookmark, self.last_chapter)
        if late or late_ch:
            self.blocked = True
            self.emit({"type": "text_reset"})
        else:
            self.emit({"type": "text", "text": chunk})

    def reset(self) -> None:
        """A new turn or a lookup: what was written so far was not the answer."""
        if self.sent and not self.blocked:
            self.emit({"type": "text_reset"})
        self.draft, self.sent = "", 0


def result_text(content) -> str:
    if isinstance(content, str):
        return content
    return "\n".join(c.get("text", "") for c in content or [] if isinstance(c, dict))


def run(book: Book, bookmark: int, question: str, history: list[dict] | None = None, model: str = "haiku",
        on_event=None, label=None, last_chapter: int | None = None, timeout: int = TIMEOUT,
        backend: str | None = None, on_graph=None) -> dict:
    """Ask the agent. `on_event(dict)` hears {"type": "tool", "id", "name", "label"} when a lookup starts and
    {"type": "tool_done", "id", "ok"} when it returns. The model's input never goes in an event (see the
    module notes): `label(name, input)`, if given, makes a safe description of the lookup (`agent.label`).
    With `last_chapter` (the bookmark's chapter), the answer is also streamed as {"type": "text", "text"}
    events, a checked sentence at a time, and {"type": "text_reset"} tells the page to clear them.
    `backend`: "claude" (claude -p, the default), "bedrock" (Claude on AWS) or "openrouter": the last two use
    the tool loop below. With claude -p this touches no graph itself; with the others the tools run in this
    process, through `on_graph(fn)`, which must run `fn(graph)` on the graph's thread (default: open a graph
    here and run on this thread).
    Returns {text, tools: [{id, name, input, result, ok}], stats}."""
    question = question.strip()
    if not question:
        raise ValueError("the question is empty")
    if len(question) > MAX_QUESTION:
        raise ValueError(f"the question is longer than {MAX_QUESTION} characters")
    backend = backend or default_backend()
    if backend != "claude":
        return run_tools(provider(backend), book, bookmark, question, history or [], model, on_event, label,
                         last_chapter, timeout, on_graph)
    emit = on_event or (lambda e: None)
    WORKDIR.mkdir(exist_ok=True)
    t = time.time()
    try:
        proc = subprocess.Popen(command(book, bookmark, model), cwd=WORKDIR, stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, bufsize=1)
    except FileNotFoundError:
        raise RuntimeError("The chat needs Claude Code, which is not installed. " + INSTALL_HINT) from None
    proc.stdin.write(user_message(question, history or []))
    proc.stdin.close()
    tools: dict[str, dict] = {}
    final = None
    gate = TextGate(emit, bookmark, last_chapter) if last_chapter is not None else None
    try:
        for line in proc.stdout:
            if time.time() - t > timeout:
                raise TimeoutError(f"no answer after {timeout} s")
            try:
                d = json.loads(line)
            except json.JSONDecodeError:
                continue
            content = (d.get("message") or {}).get("content") or []
            if d.get("type") == "stream_event" and gate:
                e = d.get("event") or {}
                if e.get("type") == "message_start" or (e.get("type") == "content_block_start"
                                                        and (e.get("content_block") or {}).get("type") == "tool_use"):
                    gate.reset()
                elif e.get("type") == "content_block_delta" and (e.get("delta") or {}).get("type") == "text_delta":
                    gate.add(e["delta"].get("text", ""))
            elif d.get("type") == "assistant":
                for c in content:
                    if c.get("type") == "tool_use":
                        name = c["name"].removeprefix(PREFIX)
                        tools[c["id"]] = {"id": c["id"], "name": name, "input": c.get("input") or {},
                                          "result": None, "ok": False}
                        emit({"type": "tool", "id": c["id"], "name": name,
                              "label": label(name, c.get("input") or {}) if label else None})
            elif d.get("type") == "user":
                for c in content if isinstance(content, list) else []:
                    if c.get("type") == "tool_result" and c.get("tool_use_id") in tools:
                        tool = tools[c["tool_use_id"]]
                        tool["result"] = result_text(c.get("content"))
                        tool["ok"] = not c.get("is_error")
                        emit({"type": "tool_done", "id": tool["id"], "ok": tool["ok"]})
            elif d.get("type") == "result":
                final = d
        proc.wait(timeout=30)
    finally:
        if proc.poll() is None:
            proc.kill()
    if final is None or final.get("is_error") or not isinstance(final.get("result"), str):
        detail = proc.stderr.read()[-800:] or (str(final.get("result") or json.dumps(final))[:800] if final else "")
        raise RuntimeError(friendly_error(detail or f"no answer (exit code {proc.returncode})"))
    usage = final.get("usage", {})
    return {"text": final["result"].strip(), "tools": list(tools.values()), "model": model, "stats": {
        "seconds": round(time.time() - t, 1),
        "turns": final.get("num_turns"),
        "input_tokens": usage.get("input_tokens", 0) + usage.get("cache_creation_input_tokens", 0)
        + usage.get("cache_read_input_tokens", 0),
        "output_tokens": usage.get("output_tokens", 0),
        "equivalent_api_usd": final.get("total_cost_usd"),
        "model_ids": list(final.get("modelUsage", {})),
    }}


def tool_text(result) -> tuple[str, bool]:
    """(text, ok) of an MCP CallToolResult."""
    text = "\n".join(c.text for c in result.content if getattr(c, "text", None))
    return text, not getattr(result, "is_error", False)


def run_tools(llm, book: Book, bookmark: int, question: str, history: list[dict], model: str, on_event, label,
              last_chapter: int | None, timeout: int, on_graph) -> dict:
    """The same agent as `run`, with the tool loop here instead of in `claude -p`: the model is Claude behind
    `llm` (the bedrock or openrouter module: converse_stream, friendly_error, add_usage, stats_from), the tools are the MCP server's own (mcp_server.build_server, called in this process, so their
    descriptions, gates and refusals are exactly the ones `claude -p` sees), and the prompt is chat_prompt.md
    plus the server's instructions (which `claude -p` also passes to the model)."""
    from bookpal.mcp_server import build_server

    emit = on_event or (lambda e: None)
    if on_graph is None:
        g0 = Graph(book)
        on_graph = lambda fn: fn(g0)  # noqa: E731
    server = on_graph(lambda g: build_server(g, bookmark, embed_model=embed_future()))
    specs = [{"toolSpec": {"name": t.name, "description": t.description or "", "inputSchema": {"json": t.input_schema}}}
             for t in asyncio.run(server.list_tools())]
    system = SYSTEM_PROMPT_PATH.read_text(encoding="utf-8") + "\n\n" + (server.instructions or "")
    messages = [{"role": "user", "content": [{"text": user_message(question, history)}]}]
    gate = TextGate(emit, bookmark, last_chapter) if last_chapter is not None else None
    tools: dict[str, dict] = {}
    usage: dict = {}
    t = time.time()
    text = None
    for turn in range(1, MAX_TURNS + 1):
        blocks: dict[int, dict] = {}        # content block index -> {"text"} or {"toolUse": {...}, "raw": ""}
        stop = None
        if gate:
            gate.reset()
        try:
            for ev in llm.converse_stream(model, system, messages, specs, MAX_TOKENS):
                if time.time() - t > timeout:
                    raise TimeoutError(f"no answer after {timeout} s")
                if "contentBlockStart" in ev:
                    start = ev["contentBlockStart"]["start"].get("toolUse")
                    if start:
                        blocks[ev["contentBlockStart"]["contentBlockIndex"]] = {
                            "toolUse": {"toolUseId": start["toolUseId"], "name": start["name"]}, "raw": ""}
                        if gate:
                            gate.reset()
                elif "contentBlockDelta" in ev:
                    i, delta = ev["contentBlockDelta"]["contentBlockIndex"], ev["contentBlockDelta"]["delta"]
                    if "text" in delta:
                        b = blocks.setdefault(i, {"text": ""})
                        b["text"] += delta["text"]
                        if gate:
                            gate.add(delta["text"])
                    elif "toolUse" in delta and i in blocks:
                        blocks[i]["raw"] += delta["toolUse"].get("input", "")
                elif "messageStop" in ev:
                    stop = ev["messageStop"]["stopReason"]
                elif "metadata" in ev:
                    llm.add_usage(usage, ev["metadata"].get("usage", {}))
        except TimeoutError:
            raise
        except RuntimeError:
            raise
        except Exception as e:  # noqa: BLE001
            raise RuntimeError(llm.friendly_error(e)) from e

        content, calls = [], []
        for i in sorted(blocks):
            b = blocks[i]
            if "toolUse" in b:
                try:
                    args = json.loads(b["raw"]) if b["raw"].strip() else {}
                except json.JSONDecodeError:
                    args = {}
                tu = {**b["toolUse"], "input": args}
                content.append({"toolUse": tu})
                calls.append(tu)
            elif b["text"]:
                content.append({"text": b["text"]})
        if not content:
            raise RuntimeError("Bedrock returned an empty answer")
        messages.append({"role": "assistant", "content": content})
        if stop != "tool_use" or not calls:
            if stop == "max_tokens":
                raise RuntimeError("the answer was cut off: it is longer than the limit. Ask a narrower question.")
            text = "".join(b.get("text", "") for b in content).strip()
            break
        results = []
        for tu in calls:
            name, args = tu["name"], tu["input"]
            tools[tu["toolUseId"]] = {"id": tu["toolUseId"], "name": name, "input": args, "result": None, "ok": False}
            emit({"type": "tool", "id": tu["toolUseId"], "name": name, "label": label(name, args) if label else None})
            try:
                out, ok = on_graph(lambda g, name=name, args=args: tool_text(asyncio.run(server.call_tool(name, args))))
            except Exception as e:  # noqa: BLE001 - a refused or failed tool call goes back to the model, as in MCP
                out, ok = str(e) or type(e).__name__, False
            tools[tu["toolUseId"]].update(result=out, ok=ok)
            emit({"type": "tool_done", "id": tu["toolUseId"], "ok": ok})
            results.append({"toolResult": {"toolUseId": tu["toolUseId"], "content": [{"text": out}],
                                           "status": "success" if ok else "error"}})
        messages.append({"role": "user", "content": results})
    if not text:
        raise RuntimeError(f"no answer after {MAX_TURNS} turns of lookups")
    return {"text": text, "tools": list(tools.values()), "model": model,
            "stats": llm.stats_from(model, usage, time.time() - t, turn)}


def label(g: Graph, bookmark: int, name: str, args: dict) -> str:
    """What a lookup is doing, for the page while it runs. Names come from the graph at the bookmark, never
    from what the model typed: a name the reader has not met gets the plain wording."""
    def person(key):
        found = ask.resolve(g, bookmark, str(args.get(key, ""))[:200]) if str(args.get(key, "")).strip() else {}
        return found.get("person")

    if name == "who_is":
        p = person("name")
        return f"Looking up {p.name}" if p else "Looking someone up"
    if name == "connect":
        a, b = person("name_a"), person("name_b")
        return f"Tracing how {a.name} and {b.name} are connected" if a and b and a.id != b.id else "Tracing a connection"
    if name == "recap":
        last = g.chapter_of(bookmark)
        since = args.get("since_chapter")
        since = since if isinstance(since, int) and 1 <= since <= last else last
        return f"Going over chapter {last}" if since == last else f"Going over chapters {since} to {last}"
    if name == "read_passage":
        n = args.get("number")
        return f"Reading passage ¶{n}" if isinstance(n, int) and 1 <= n <= bookmark else "Reading a passage"
    return {"search": "Searching the passages", "character_map": "Checking the character map",
            "reading_position": "Checking your place in the book"}.get(name, "Looking it up")


def card(g: Graph, bookmark: int, tool: dict) -> dict | None:
    """What the viewer shows for one successful lookup, as ids and passage numbers only."""
    name, args = tool["name"], tool["input"]
    if not tool["ok"]:
        return None
    if name == "who_is":
        p = ask.resolve(g, bookmark, str(args.get("name", ""))).get("person")
        return {"card": "who_is", "id": p.id, "name": p.name} if p else None
    if name == "connect":
        a = ask.resolve(g, bookmark, str(args.get("name_a", ""))).get("person")
        b = ask.resolve(g, bookmark, str(args.get("name_b", ""))).get("person")
        return {"card": "connect", "ids": [a.id, b.id], "names": [a.name, b.name]} if a and b and a.id != b.id else None
    if name == "recap":
        since = args.get("since_chapter")
        last = g.chapter_of(bookmark)
        return {"card": "recap", "since": since if isinstance(since, int) and 1 <= since <= last else last}
    if name in ("search", "read_passage"):
        orders = sorted(n for n in qa.cited_passages(tool["result"] or "") if n <= bookmark)
        return {"card": "passages", "orders": orders} if orders else None
    return None   # reading_position, character_map: the page already shows both


def finish(g: Graph, bookmark: int, reply: dict) -> dict:
    """Check the answer against the graph. Raises SpoilerError if it cites a passage or chapter past the
    bookmark. Adds unchecked_citations, cards (deduplicated, in order) and mentioned (person ids for the map)."""
    shown = set()
    for t in reply["tools"]:
        if t["ok"]:
            shown |= qa.cited_passages(t["result"] or "")
    unchecked = qa.check_citations(g, bookmark, reply["text"], shown)
    cards, seen = [], set()
    for t in reply["tools"]:
        c = card(g, bookmark, t)
        key = json.dumps(c, sort_keys=True)
        if c and key not in seen:
            seen.add(key)
            cards.append(c)
    mentioned = [p.id for p in qa.people_in(g, bookmark, reply["text"], limit=MAX_MENTIONED)]
    return {"answer": reply["text"], "bookmark": bookmark, "bookmark_text": g.describe(bookmark),
            "model": reply["model"], "cited": sorted(qa.cited_passages(reply["text"])),
            "unchecked_citations": unchecked, "cards": cards, "mentioned": mentioned,
            "lookups": [{"name": t["name"], "ok": t["ok"]} for t in reply["tools"]], "stats": reply["stats"]}


def render(r: dict) -> str:
    out = [f"{r['bookmark_text']} · {r['model']} · {len(r['lookups'])} lookups, {r['stats']['seconds']} s", "",
           r["answer"]]
    if r["cited"]:
        out += ["", "Cited: " + ", ".join(f"¶{n}" for n in r["cited"]) + "  ✓ all before your bookmark"]
    if r["unchecked_citations"]:
        out.append("Not in any lookup (check these): " + ", ".join(f"¶{n}" for n in r["unchecked_citations"]))
    return "\n".join(out)

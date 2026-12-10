"""The chat agent (`bookpal chat`, bookpal/agent.py) and its server (`bookpal serve`), with a fake `claude`."""

import json
import os
import shutil
import stat
import threading
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from http.server import ThreadingHTTPServer

import pytest

from bookpal import agent, ask, serve
from bookpal.books import get_book
from bookpal.query import Graph, SpoilerError

HOUND = get_book("hound")
pytestmark = pytest.mark.skipif(not (HOUND.dir / "book.rl").exists(), reason="run `bookpal load hound haiku` first")

FAKE_CLAUDE = """#!/usr/bin/env python3
import json, os, sys
if sys.argv[1:3] == ["auth", "status"]:
    print(os.environ.get("FAKE_AUTH", '{"loggedIn": true}'))
    sys.exit(0)
stdin = sys.stdin.read()
with open(os.environ["FAKE_LOG"], "w") as f:
    json.dump({"argv": sys.argv[1:], "cwd": os.getcwd(), "stdin": stdin}, f)
sys.stdout.write(open(os.environ["FAKE_STREAM"]).read())
"""


@pytest.fixture(scope="module")
def g():
    return Graph(HOUND)


@pytest.fixture
def fake_claude(tmp_path, monkeypatch):
    """A `claude` on PATH that logs how it was called and prints the stream given to `fake_claude(events)`."""
    exe = tmp_path / "claude"
    exe.write_text(FAKE_CLAUDE)
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_LOG", str(tmp_path / "log.json"))
    monkeypatch.setenv("FAKE_STREAM", str(tmp_path / "stream.jsonl"))

    def set_stream(events):
        (tmp_path / "stream.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events))
        return lambda: json.loads((tmp_path / "log.json").read_text())
    return set_stream


def tool_use(tid, tool, **args):
    return {"type": "assistant", "message": {"content": [
        {"type": "tool_use", "id": tid, "name": f"mcp__bookpal__{tool}", "input": args}]}}


def tool_result(tid, text, error=False):
    return {"type": "user", "message": {"content": [
        {"type": "tool_result", "tool_use_id": tid, "content": [{"type": "text", "text": text}], "is_error": error}]}}


def result(text):
    return {"type": "result", "subtype": "success", "is_error": False, "result": text, "num_turns": 3,
            "usage": {"input_tokens": 10, "output_tokens": 5}, "total_cost_usd": 0.01,
            "modelUsage": {"claude-sonnet-5-5": {}}}


# ---------------------------------------------------------------- the command

def test_the_agent_gets_only_the_gated_tools():
    cmd = agent.command(HOUND, 176, "sonnet")
    arg = lambda flag: cmd[cmd.index(flag) + 1]  # noqa: E731
    assert cmd[:2] == ["claude", "-p"]
    assert arg("--tools") == ""                       # no built-in tools: no files, no shell, no web
    assert "--strict-mcp-config" in cmd               # no MCP server but ours
    assert arg("--allowedTools") == "mcp__bookpal"
    assert arg("--permission-mode") == "dontAsk"      # anything else is refused, never asked about
    assert arg("--setting-sources") == ""             # no user or project settings
    assert "--no-session-persistence" in cmd and "--include-partial-messages" in cmd
    assert not {"--dangerously-skip-permissions", "--add-dir", "--resume", "--continue"} & set(cmd)
    assert arg("--system-prompt") == agent.SYSTEM_PROMPT_PATH.read_text(encoding="utf-8")
    servers = json.loads(arg("--mcp-config"))["mcpServers"]
    assert list(servers) == ["bookpal"]
    assert servers["bookpal"]["args"][-4:] == ["mcp", "hound", "--passage", "176"]


def test_the_conversation_so_far_goes_before_the_question():
    history = [{"question": f"q{i}", "answer": f"a{i}"} for i in range(9)] + [{"question": "unanswered"}]
    msg = agent.user_message("  Who is Barrymore? ", history)
    assert msg.endswith("NEW QUESTION\nWho is Barrymore?\n")
    assert "Reader: q3" in msg and "Reader: q2" not in msg  # the last MAX_HISTORY turns only
    assert "unanswered" not in msg
    assert agent.user_message("Who?", []) == "Who?\n"


# ---------------------------------------------------------------- running it

def test_run_streams_lookups_and_returns_the_answer(fake_claude):
    log = fake_claude([
        {"type": "system", "subtype": "init", "tools": ["mcp__bookpal__who_is"]},
        tool_use("t1", "who_is", name="Stapleton"),
        tool_result("t1", "Mr. Stapleton ... ch 7 ¶123"),
        {"type": "assistant", "message": {"content": [{"type": "text", "text": "thinking aloud"}]}},
        result("He is a naturalist (ch 7 ¶123)."),
    ])
    events = []
    reply = agent.run(HOUND, 176, "Who is Stapleton?", history=[{"question": "q", "answer": "a"}],
                      on_event=events.append)
    assert events == [{"type": "tool", "id": "t1", "name": "who_is", "label": None},
                      {"type": "tool_done", "id": "t1", "ok": True}]
    assert "Stapleton" not in json.dumps(events)  # the model's lookup text never goes to the page
    assert reply["text"] == "He is a naturalist (ch 7 ¶123)."
    assert reply["tools"] == [{"id": "t1", "name": "who_is", "input": {"name": "Stapleton"},
                               "result": "Mr. Stapleton ... ch 7 ¶123", "ok": True}]
    assert reply["stats"]["turns"] == 3 and reply["stats"]["model_ids"] == ["claude-sonnet-5-5"]
    called = log()
    assert called["cwd"] == str(agent.WORKDIR) and not any(agent.WORKDIR.iterdir())
    assert called["stdin"].endswith("NEW QUESTION\nWho is Stapleton?\n")


@pytest.mark.parametrize("tool, args, expected", [
    ("who_is", {"name": "Stapleton"}, "Looking up Mr. Stapleton"),
    ("who_is", {"name": "Vandeleur"}, "Looking someone up"),           # not met by chapter 9: not named
    ("who_is", {"name": ""}, "Looking someone up"),
    ("connect", {"name_a": "Stapleton", "name_b": "Henry"}, "Tracing how Mr. Stapleton and Henry Baskerville are connected"),
    ("connect", {"name_a": "Stapleton", "name_b": "Vandeleur"}, "Tracing a connection"),
    ("recap", {}, "Going over chapter 9"),
    ("recap", {"since_chapter": 7}, "Going over chapters 7 to 9"),
    ("recap", {"since_chapter": 12}, "Going over chapter 9"),
    ("read_passage", {"number": 136}, "Reading passage ¶136"),
    ("read_passage", {"number": 300}, "Reading a passage"),
    ("search", {"query": "Vandeleur's school"}, "Searching the passages"),
])
def test_lookup_labels_name_only_what_the_reader_knows(g, tool, args, expected):
    assert agent.label(g, g.bookmark(chapter=9), tool, args) == expected


def delta(text):
    return {"type": "stream_event", "event": {"type": "content_block_delta", "index": 0,
                                              "delta": {"type": "text_delta", "text": text}}}


def stream_start(block="text"):
    return [{"type": "stream_event", "event": {"type": "message_start", "message": {}}},
            {"type": "stream_event", "event": {"type": "content_block_start", "index": 0,
                                               "content_block": {"type": block}}}]


def test_the_answer_streams_a_checked_sentence_at_a_time(fake_claude):
    fake_claude([*stream_start(), delta("Barrymore is the butler (ch 6 "), delta("¶110). Mr. Barry"),
                 delta("more has a black beard"), delta(" (ch 6 ¶111).\n\nHe"), result("whole answer")])
    events = []
    agent.run(HOUND, 199, "Who is Barrymore?", on_event=events.append, last_chapter=9)
    assert [e["text"] for e in events if e["type"] == "text"] == [
        "Barrymore is the butler (ch 6 ¶110). Mr.", " Barrymore has a black beard (ch 6 ¶111).\n\n"]
    assert all(e["type"] == "text" for e in events)  # "He" waits for its sentence; the result gives it


def test_streaming_stops_at_a_late_citation_and_the_page_is_cleared(fake_claude):
    fake_claude([*stream_start(), delta("He is the butler (ch 6 ¶110). Later he "),
                 delta("confesses (ch 9 ¶250). And more (ch 6 ¶110)."), result("x")])
    events = []
    agent.run(HOUND, 199, "Who is Barrymore?", on_event=events.append, last_chapter=9)
    assert events == [{"type": "text", "text": "He is the butler (ch 6 ¶110)."}, {"type": "text_reset"}]
    assert "250" not in json.dumps(events) and "confesses" not in json.dumps(events)


@pytest.mark.parametrize("late", ["See chapter 12.", "(¶190–201)."])
def test_late_chapters_and_ranges_stop_the_stream(fake_claude, late):
    fake_claude([*stream_start(), delta(late + " Next."), result("x")])
    events = []
    agent.run(HOUND, 199, "q", on_event=events.append, last_chapter=9)
    assert events == [{"type": "text_reset"}]


def test_text_before_a_lookup_is_cleared(fake_claude):
    fake_claude([*stream_start(), delta("Let me check. "), *stream_start("tool_use")[1:],
                 tool_use("t1", "recap"), tool_result("t1", "..."),
                 *stream_start(), delta("Henry met Beryl. "), result("Henry met Beryl.")])
    events = []
    agent.run(HOUND, 199, "q", on_event=events.append, last_chapter=9)
    assert [e["type"] for e in events] == ["text", "text_reset", "tool", "tool_done", "text"]


def test_no_streaming_without_last_chapter(fake_claude):
    fake_claude([*stream_start(), delta("One sentence. "), result("One sentence.")])
    events = []
    agent.run(HOUND, 199, "q", on_event=events.append)
    assert events == []


def test_setup_problems_are_explained(fake_claude, monkeypatch):
    fake_claude([])
    assert agent.claude_problem() is None
    monkeypatch.setenv("FAKE_AUTH", '{"loggedIn": false}')
    assert "claude auth login" in agent.claude_problem()
    monkeypatch.setattr(shutil, "which", lambda name: None)
    assert "not installed" in agent.claude_problem()


def test_no_claude_at_all(monkeypatch, tmp_path):
    monkeypatch.setenv("PATH", str(tmp_path))
    assert "not installed" in agent.claude_problem()
    with pytest.raises(RuntimeError, match="not installed"):
        agent.run(HOUND, 199, "Who?")


@pytest.mark.parametrize("detail, words", [
    ("Invalid API key · Please run /login", "claude auth login"),
    ("Claude AI usage limit reached|1733500000", "usage limit"),
    ("something odd", "claude -p failed: something odd"),
])
def test_claude_failures_in_plain_words(detail, words):
    assert words in agent.friendly_error(detail)


def test_a_failed_run_says_why(fake_claude):
    fake_claude([{"type": "result", "subtype": "success", "is_error": True, "result": "Invalid API key · Please run /login"}])
    with pytest.raises(RuntimeError, match="not signed in"):
        agent.run(HOUND, 199, "Who?")


def test_run_fails_without_a_result(fake_claude):
    fake_claude([tool_use("t1", "who_is", name="x")])
    with pytest.raises(RuntimeError, match="no answer"):
        agent.run(HOUND, 176, "Who?")


@pytest.mark.parametrize("question", ["", "   ", "x" * (agent.MAX_QUESTION + 1)])
def test_bad_questions_are_refused(question):
    with pytest.raises(ValueError):
        agent.run(HOUND, 176, question)


# ---------------------------------------------------------------- checking the answer

def reply(text, tools):
    return {"text": text, "model": "sonnet", "stats": {"seconds": 1.0},
            "tools": [{"id": str(i), "name": n, "input": a, "result": r, "ok": ok}
                      for i, (n, a, r, ok) in enumerate(tools)]}


def test_finish_checks_citations_and_makes_cards(g):
    b = g.bookmark(chapter=9)
    who = ask.render_who_is(ask.who_is(g, b, "Stapleton"))
    r = agent.finish(g, b, reply("Stapleton is a naturalist (ch 7 ¶123), see also ¶140.", [
        ("who_is", {"name": "Stapleton"}, who, True),
        ("who_is", {"name": "Stapleton"}, who, True),                       # the same card once
        ("who_is", {"name": "Vandeleur"}, "No one called “Vandeleur” so far", True),
        ("connect", {"name_a": "Stapleton", "name_b": "Miss Stapleton"}, "...", True),
        ("recap", {}, "...", True),
        ("search", {"query": "Vandeleur's school in the north"}, "ch 7 ¶140\nch 9 ¶170", True),
        ("read_passage", {"number": 999}, "number must be 1-", False),
        ("character_map", {}, "...", True),
    ]))
    assert r["cited"] == [123, 140]
    assert r["unchecked_citations"] == []  # ¶123 came from who_is, ¶140 from the search
    assert r["cards"] == [
        {"card": "who_is", "id": "mr_stapleton", "name": "Mr. Stapleton"},
        {"card": "connect", "ids": ["mr_stapleton", "miss_stapleton"], "names": ["Mr. Stapleton", "Miss Stapleton"]},
        {"card": "recap", "since": 9},
        {"card": "passages", "orders": [140, 170]},
    ]
    assert "Vandeleur" not in json.dumps(r["cards"])  # what the model typed never reaches a card
    assert r["mentioned"] == ["mr_stapleton"]
    assert [x["name"] for x in r["lookups"]][:3] == ["who_is", "who_is", "who_is"]


def test_a_citation_not_from_a_lookup_is_flagged(g):
    b = g.bookmark(chapter=9)
    r = agent.finish(g, b, reply("Barrymore is the butler (ch 6 ¶110).", []))
    assert r["unchecked_citations"] == [110] and r["cards"] == []


@pytest.mark.parametrize("text", ["It ends badly (ch 9 ¶200).", "See chapter 10.", "(¶190–201)"])
def test_an_answer_citing_past_the_bookmark_is_withheld(g, text):
    with pytest.raises(SpoilerError):
        agent.finish(g, g.bookmark(chapter=9), reply(text, []))


# ---------------------------------------------------------------- the server

@pytest.fixture
def server(fake_claude):
    graphs = serve.Graphs()
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), serve.make_handler("sonnet", graphs, serve.Jobs()))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}", fake_claude
    httpd.shutdown()
    httpd.server_close()
    graphs.close()


def post(url, body, headers=None):
    req = urllib.request.Request(url + "/api/chat", data=json.dumps({"book": "hound", **body}).encode(),
                                 headers=headers if headers is not None else {"Content-Type": "application/json",
                                                                              "X-BookPal": "1"}, method="POST")
    with urllib.request.urlopen(req, timeout=60) as res:
        return [json.loads(line) for line in res.read().decode().splitlines() if line.strip()]


def test_serve_streams_the_lookups_then_the_answer(server):
    url, fake = server
    with urllib.request.urlopen(url + "/api/info?book=hound") as res:
        assert json.load(res) == {"book": "hound", "title": HOUND.title, "model": "sonnet", "problem": None,
                                                            "backend": "claude", "hosted": False}
    log = fake([tool_use("t1", "recap"), tool_result("t1", "ch 9 ¶170 ..."), result("Henry met Beryl (ch 9 ¶170).")])
    events = post(url, {"bookmark": 176, "question": "What happened?", "history": []})
    assert [e["type"] for e in events] == ["tool", "tool_done", "answer"]
    assert events[0] == {"type": "tool", "id": "t1", "name": "recap", "label": "Going over chapter 9"}
    assert events[-1]["answer"] == "Henry met Beryl (ch 9 ¶170)." and events[-1]["cards"] == [{"card": "recap", "since": 9}]
    assert log()["argv"][log()["argv"].index("--mcp-config") + 1].endswith('"--passage", "176"], "cwd": "' + str(serve.REPO_ROOT) + '"}}}')


def test_serve_withholds_a_late_answer(server):
    url, fake = server
    fake([result("Later on (ch 14 ¶300).")])
    assert post(url, {"bookmark": 176, "question": "What next?"}) == [{"type": "withheld"}]


def test_serve_refuses_a_post_without_its_header(server):
    """A page on another site cannot set X-BookPal, so it cannot make the chat spend the reader's plan."""
    url, fake = server
    log = fake([result("x")])
    with pytest.raises(urllib.error.HTTPError) as e:
        post(url, {"bookmark": 9, "question": "x"}, headers={"Content-Type": "application/json"})
    assert e.value.code == 403
    with pytest.raises(FileNotFoundError):
        log()  # claude was never started


def test_serve_refuses_a_request_for_another_host(server):
    """DNS rebinding: a request naming another host is refused even though it reached 127.0.0.1."""
    url, _ = server
    req = urllib.request.Request(url + "/api/books", headers={"Host": "evil.example"})
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(req)
    assert e.value.code == 403


@pytest.mark.parametrize("body", [{"bookmark": 0, "question": "x"}, {"bookmark": 9999, "question": "x"},
                                  {"bookmark": "9", "question": "x"}, {"question": "x"},
                                  {"bookmark": 9, "question": 5}, {"book": "nope", "bookmark": 9, "question": "x"},
                                  {"book": "../hound", "bookmark": 9, "question": "x"}])
def test_serve_refuses_bad_requests(server, body):
    url, _ = server
    with pytest.raises(urllib.error.HTTPError) as e:
        post(url, body)
    assert e.value.code == 400

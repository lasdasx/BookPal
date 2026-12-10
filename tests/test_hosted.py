"""A public copy of one book (`bookpal serve hound --public-host ...`): read-only, access code, limits."""

import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from bookpal import agent, openrouter, serve
from bookpal.books import get_book

HOUND = get_book("hound")
pytestmark = pytest.mark.skipif(not (HOUND.dir / "book.rl").exists(), reason="run `bookpal load hound haiku` first")
HOST = "bookpal.example.org"


def text_turn(text):
    return [{"messageStart": {"role": "assistant"}},
            {"contentBlockDelta": {"contentBlockIndex": 0, "delta": {"text": text}}},
            {"messageStop": {"stopReason": "end_turn"}},
            {"metadata": {"usage": {"inputTokens": 10, "outputTokens": 5}}}]


@pytest.fixture
def hosted_server(monkeypatch):
    monkeypatch.setattr(agent, "backend_problem", lambda backend=None: None)
    monkeypatch.setattr(openrouter, "converse_stream", lambda *a, **k: iter(text_turn("Barrymore is the butler. ")))
    made = []

    def start(**limits):
        hosted = serve.Hosted("hound", [HOST], code="open-sesame", **limits)
        graphs = serve.Graphs()
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), serve.make_handler("sonnet", graphs, serve.Jobs(),
                                                                         backend="openrouter", hosted=hosted))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        made.append((httpd, graphs))
        return f"http://127.0.0.1:{httpd.server_address[1]}", hosted
    yield start
    for httpd, graphs in made:
        httpd.shutdown()
        httpd.server_close()
        graphs.close()


def call(url, path, body=None, host=HOST, code=None, forwarded=None, method=None):
    headers = {"Host": host}
    if body is not None:
        headers |= {"Content-Type": "application/json", "X-BookPal": "1"}
    if code:
        headers["X-Access-Code"] = code
    if forwarded:
        headers["X-Forwarded-For"] = forwarded
    req = urllib.request.Request(url + path, data=json.dumps(body).encode() if body is not None else None,
                                 headers=headers, method=method)
    try:
        with urllib.request.urlopen(req) as res:
            return res.status, res.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


CHAT = {"book": "hound", "bookmark": 144, "question": "Who is Barrymore?"}


def test_info_says_the_copy_is_hosted_and_checks_the_code(hosted_server):
    url, _ = hosted_server()
    status, body = call(url, "/api/info?book=hound")
    info = json.loads(body)
    assert status == 200 and info["hosted"] and info["needs_code"] and not info["code_ok"] and info["backend"] == "openrouter"
    assert json.loads(call(url, "/api/info?book=hound", code="open-sesame")[1])["code_ok"] is True
    assert json.loads(call(url, "/api/info?book=hound", code="nope")[1])["code_ok"] is False


def test_only_the_named_host_and_localhost_are_answered(hosted_server):
    url, _ = hosted_server()
    assert call(url, "/api/info?book=hound", host="evil.example.com")[0] == 403
    assert call(url, "/api/info?book=hound", host="localhost:8765")[0] == 200


def test_the_chat_needs_the_code(hosted_server):
    url, _ = hosted_server()
    assert call(url, "/api/chat", CHAT)[0] == 401
    assert call(url, "/api/chat", CHAT, code="wrong")[0] == 401
    status, body = call(url, "/api/chat", CHAT, code="open-sesame")
    events = [json.loads(line) for line in body.splitlines()]
    assert status == 200 and events[-1]["type"] == "answer" and events[-1]["answer"] == "Barrymore is the butler."


def test_a_public_copy_is_read_only_and_shows_one_book(hosted_server):
    url, _ = hosted_server()
    for path in ("/api/books", "/api/books/hound/build", "/api/books/hound/remove", "/api/books/hound/stop"):
        assert call(url, path, {})[0] == 403, path
    books = json.loads(call(url, "/api/books")[1])
    assert books["hosted"] and [b["slug"] for b in books["books"]] == ["hound"]
    assert call(url, "/api/books/other")[0] == 404


def test_each_address_gets_a_few_questions_an_hour(hosted_server):
    url, _ = hosted_server(per_ip=2)
    for _ in range(2):
        assert call(url, "/api/chat", CHAT, code="open-sesame", forwarded="9.9.9.9")[0] == 200
    status, body = call(url, "/api/chat", CHAT, code="open-sesame", forwarded="9.9.9.9")
    assert status == 429 and "2 questions" in json.loads(body)["error"]
    assert call(url, "/api/chat", CHAT, code="open-sesame", forwarded="8.8.8.8")[0] == 200
    # only the proxy's entry counts: a visitor cannot dodge the limit by writing their own X-Forwarded-For
    assert call(url, "/api/chat", CHAT, code="open-sesame", forwarded="1.2.3.4, 9.9.9.9")[0] == 429


def test_the_daily_cap_stops_everyone():
    h = serve.Hosted("hound", [HOST], per_ip=100, daily=3)
    assert [h.admit(f"ip{i}", now=1_000_000) for i in range(3)] == [None] * 3
    status, why = h.admit("ip9", now=1_000_000)
    assert status == 429 and "today" in why
    assert h.admit("ip9", now=1_000_000 + 86_400) is None            # a new day starts again


def test_a_busy_server_refuses_politely():
    h = serve.Hosted("hound", [HOST], concurrent=1)
    assert h.slots.acquire(blocking=False) and not h.slots.acquire(blocking=False)


def test_without_a_configured_code_anyone_may_ask():
    assert serve.Hosted("hound", [HOST]).code_ok(None)
    assert not serve.Hosted("hound", [HOST], code="x").code_ok(None)

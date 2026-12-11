"""The OpenRouter backend (bookpal/openrouter.py), with a scripted HTTP response instead of the network."""

import io
import json
import urllib.error

import pytest

from bookpal import agent, openrouter
from bookpal.books import get_book
from bookpal.query import Graph

HOUND = get_book("hound")
needs_book = pytest.mark.skipif(not (HOUND.dir / "book.rl").exists(), reason="run `bookpal load hound haiku` first")


class Response(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def sse(*chunks):
    lines = [f"data: {json.dumps(c)}\n\n" for c in chunks] + ["data: [DONE]\n\n"]
    return Response("".join(lines).encode())


def delta(**d):
    return {"choices": [{"delta": d, "finish_reason": None}]}


def finish(reason, **usage):
    return [{"choices": [{"delta": {}, "finish_reason": reason}]}, {"choices": [], "usage": usage}]


USAGE = {"prompt_tokens": 150, "completion_tokens": 12, "cost": 0.0004, "prompt_tokens_details": {"cached_tokens": 50}}


@pytest.fixture(autouse=True)
def key(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")


@pytest.fixture
def served(monkeypatch):
    """`served(responses)`: what OpenRouter answers to the next requests. Returns the request bodies sent."""
    sent = []

    def install(responses):
        it = iter(responses)

        def fake(body, stream=False, timeout=120):
            sent.append({**body, "_timeout": timeout})
            reply = next(it)
            if isinstance(reply, Exception):
                raise reply
            return reply
        monkeypatch.setattr(openrouter, "request", fake)
        return sent
    return install


def test_aliases_and_key(monkeypatch):
    assert openrouter.model_id("sonnet") == "anthropic/claude-sonnet-5.5"
    assert openrouter.model_id("haiku") == "anthropic/claude-haiku-5.5"
    assert openrouter.model_id("google/gemini-x") == "google/gemini-x"
    assert openrouter.model_id("free").endswith(":free")
    monkeypatch.setenv("BOOKPAL_OPENROUTER_SONNET", "anthropic/claude-sonnet-4.6")
    assert openrouter.model_id("sonnet") == "anthropic/claude-sonnet-4.6"
    assert openrouter.problem() is None
    monkeypatch.delenv("OPENROUTER_API_KEY")
    assert "OPENROUTER_API_KEY" in openrouter.problem()


def test_messages_become_openai_messages():
    messages = [{"role": "user", "content": [{"text": "Who is X?"}]},
                {"role": "assistant", "content": [{"text": "Checking."}, {"toolUse": {"toolUseId": "t1", "name": "who_is", "input": {"name": "X"}}}]},
                {"role": "user", "content": [{"toolResult": {"toolUseId": "t1", "content": [{"text": "X is Y"}], "status": "success"}}]}]
    out = openrouter.to_openai_messages("be good", messages)
    assert out[0]["role"] == "system" and out[0]["content"][0]["cache_control"] == {"type": "ephemeral"}
    assert out[1] == {"role": "user", "content": "Who is X?"}
    assert out[2]["tool_calls"][0] == {"id": "t1", "type": "function", "function": {"name": "who_is", "arguments": '{"name": "X"}'}}
    assert out[3] == {"role": "tool", "tool_call_id": "t1", "content": "X is Y"}


def test_a_streamed_turn_becomes_loop_events(served):
    served([sse(delta(content="Hello "), delta(content="there."), *finish("stop", **USAGE))])
    spec = {"toolSpec": {"name": "who_is", "description": "d", "inputSchema": {"json": {"type": "object"}}}}
    events = list(openrouter.converse_stream("sonnet", "sys", [{"role": "user", "content": [{"text": "hi"}]}], [spec], 100))
    kinds = [next(iter(e)) for e in events]
    assert kinds == ["messageStart", "contentBlockDelta", "contentBlockDelta", "messageStop", "metadata"]
    assert events[3]["messageStop"]["stopReason"] == "end_turn"
    assert events[4]["metadata"]["usage"] == {"inputTokens": 100, "outputTokens": 12, "cacheReadInputTokens": 50,
                                              "cacheWriteInputTokens": 0, "cost": 0.0004}


def test_tool_calls_stream_as_tool_blocks_even_if_the_provider_says_stop(served):
    served([sse(delta(tool_calls=[{"index": 0, "id": "c1", "function": {"name": "who_is", "arguments": '{"na'}}]),
                delta(tool_calls=[{"index": 0, "function": {"arguments": 'me": "X"}'}}]), *finish("stop", **USAGE))])
    events = list(openrouter.converse_stream("sonnet", "sys", [{"role": "user", "content": [{"text": "hi"}]}], [], 100))
    assert events[1]["contentBlockStart"]["start"]["toolUse"] == {"toolUseId": "c1", "name": "who_is"}
    assert "".join(e["contentBlockDelta"]["delta"]["toolUse"]["input"] for e in events if "contentBlockDelta" in e) == '{"name": "X"}'
    assert [e["messageStop"]["stopReason"] for e in events if "messageStop" in e] == ["tool_use"]


def test_complete_and_complete_json(served):
    sent = served([Response(json.dumps({"choices": [{"message": {"content": " Hi. "}}], "usage": USAGE}).encode()),
                   Response(json.dumps({"choices": [{"message": {"tool_calls": [{"function": {"arguments": '{"ok": true}'}}]}}],
                                        "usage": USAGE}).encode())])
    out = openrouter.complete("haiku", "sys", "user")
    assert out["text"] == "Hi." and out["stats"]["equivalent_api_usd"] == 0.0004 and out["stats"]["input_tokens"] == 150
    schema = {"type": "object", "properties": {"ok": {"type": "boolean"}}}
    assert openrouter.complete_json("sonnet", "sys", schema, "user")["output"] == {"ok": True}
    assert sent[1]["tool_choice"] == {"type": "function", "function": {"name": "answer"}}
    assert sent[1]["tools"][0]["function"]["parameters"] == schema


def http_error(code, message=""):
    return urllib.error.HTTPError("u", code, "x", {}, io.BytesIO(json.dumps({"error": {"message": message}}).encode()))


def answer(args):
    return Response(json.dumps({"choices": [{"message": {"tool_calls": [{"function": {"arguments": args}}]}}],
                                "usage": USAGE}).encode())


def test_a_model_that_refuses_a_forced_tool_is_asked_again_without_forcing(served):
    sent = served([http_error(400, "tool_choice: type tool is not supported for this model"), answer('{"ok": true}')])
    out = openrouter.complete_json("sonnet", "sys", {"type": "object"}, "user")
    assert out["output"] == {"ok": True}
    assert sent[0]["tool_choice"] == {"type": "function", "function": {"name": "answer"}}
    assert sent[1]["tool_choice"] == "auto"
    assert "`answer` tool" in sent[1]["messages"][0]["content"][0]["text"]


def test_other_failures_are_not_retried_without_forcing(served):
    sent = served([http_error(402)])
    with pytest.raises(RuntimeError, match="credit"):
        openrouter.complete_json("sonnet", "sys", {"type": "object"}, "user")
    assert len(sent) == 1


def test_extraction_can_run_on_openrouter(served):
    from bookpal.extract import extract

    sent = served([answer('{"facts": []}')])
    out = extract.call_model("openrouter", "haiku", "sys", {"type": "object"}, "chapter", effort="low")
    assert out["output"] == {"facts": []} and extract.cost_note(out["stats"]) == " (~$0.000)"
    assert sent[0]["model"] == "anthropic/claude-haiku-5.5"
    assert sent[0]["max_tokens"] == extract.OPENROUTER_MAX_TOKENS and sent[0]["_timeout"] == extract.OPENROUTER_TIMEOUT


def test_errors_are_put_in_words():
    def err(code, message=""):
        return urllib.error.HTTPError("u", code, "x", {}, io.BytesIO(json.dumps({"error": {"message": message}}).encode()))
    assert "API key" in openrouter.friendly_error(err(401, "no auth"))
    assert "credit" in openrouter.friendly_error(err(402))
    assert "busy" in openrouter.friendly_error(err(429))


@needs_book
def test_the_agent_loop_runs_on_openrouter(served):
    g = Graph(HOUND)
    bookmark = g.bookmark(chapter=9)
    sent = served([sse(delta(tool_calls=[{"index": 0, "id": "c1", "function": {"name": "who_is", "arguments": '{"name": "Barrymore"}'}}]),
                       *finish("tool_calls", **USAGE)),
                   sse(delta(content="Barrymore is the butler at Baskerville Hall."), *finish("stop", **USAGE))])
    events = []
    reply = agent.run(HOUND, bookmark, "Who is Barrymore?", backend="openrouter", on_graph=lambda fn: fn(g),
                      on_event=events.append, label=lambda name, a: agent.label(g, bookmark, name, a),
                      last_chapter=g.chapter_of(bookmark))
    assert reply["text"] == "Barrymore is the butler at Baskerville Hall."
    assert reply["tools"][0]["ok"] and "Barrymore" in reply["tools"][0]["result"]
    assert [m["role"] for m in sent[1]["messages"]][-2:] == ["assistant", "tool"]
    assert reply["stats"]["equivalent_api_usd"] == pytest.approx(0.0008) and reply["stats"]["turns"] == 2
    assert agent.finish(g, bookmark, reply)["cards"][0]["card"] == "who_is"

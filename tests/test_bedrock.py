"""The Bedrock backend (bookpal/bedrock.py, agent.run_bedrock), with a scripted model instead of AWS."""

import json
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from bookpal import agent, bedrock
from bookpal.books import get_book
from bookpal.query import Graph, SpoilerError

HOUND = get_book("hound")
pytestmark = pytest.mark.skipif(not (HOUND.dir / "book.rl").exists(), reason="run `bookpal load hound haiku` first")


@pytest.fixture(scope="module")
def g():
    return Graph(HOUND)


def text_turn(text, stop="end_turn"):
    mid = len(text) // 2
    return [{"messageStart": {"role": "assistant"}},
            {"contentBlockDelta": {"contentBlockIndex": 0, "delta": {"text": text[:mid]}}},
            {"contentBlockDelta": {"contentBlockIndex": 0, "delta": {"text": text[mid:]}}},
            {"contentBlockStop": {"contentBlockIndex": 0}},
            {"messageStop": {"stopReason": stop}},
            {"metadata": {"usage": {"inputTokens": 100, "outputTokens": 20}}}]


def tool_turn(tid, name, args, before=""):
    raw = json.dumps(args)
    ev = [{"messageStart": {"role": "assistant"}}]
    if before:
        ev.append({"contentBlockDelta": {"contentBlockIndex": 0, "delta": {"text": before}}})
    ev += [{"contentBlockStart": {"contentBlockIndex": 1, "start": {"toolUse": {"toolUseId": tid, "name": name}}}},
           {"contentBlockDelta": {"contentBlockIndex": 1, "delta": {"toolUse": {"input": raw[:5]}}}},
           {"contentBlockDelta": {"contentBlockIndex": 1, "delta": {"toolUse": {"input": raw[5:]}}}},
           {"contentBlockStop": {"contentBlockIndex": 1}},
           {"messageStop": {"stopReason": "tool_use"}},
           {"metadata": {"usage": {"inputTokens": 100, "outputTokens": 10, "cacheReadInputTokens": 50}}}]
    return ev


@pytest.fixture
def scripted(monkeypatch):
    """`scripted(turns)`: the model's next turns, each a list of Bedrock stream events. Returns the calls made."""
    calls = []

    def install(turns):
        it = iter(turns)

        def fake(model, system, messages, tools, max_tokens):
            calls.append({"model": model, "system": system, "messages": json.loads(json.dumps(messages)),
                          "tools": [t["toolSpec"]["name"] for t in tools], "thread": threading.current_thread().name})
            return iter(next(it))
        monkeypatch.setattr(bedrock, "converse_stream", fake)
        return calls
    return install


def ask(g, bookmark, question, **kw):
    events = []
    reply = agent.run(HOUND, bookmark, question, backend="bedrock", on_graph=lambda fn: fn(g), on_event=events.append,
                      label=lambda name, args: agent.label(g, bookmark, name, args), **kw)
    return reply, events


def test_tool_loop_calls_the_gated_tools_and_returns_the_answer(g, scripted):
    bookmark = g.bookmark(chapter=9)
    calls = scripted([tool_turn("t1", "who_is", {"name": "Barrymore"}, before="Let me look. "),
                      text_turn("Barrymore is the butler at Baskerville Hall.")])
    reply, events = ask(g, bookmark, "Who is Barrymore?", last_chapter=g.chapter_of(bookmark))
    assert reply["text"] == "Barrymore is the butler at Baskerville Hall."
    [tool] = reply["tools"]
    assert (tool["name"], tool["input"], tool["ok"]) == ("who_is", {"name": "Barrymore"}, True)
    assert "Barrymore" in tool["result"] and "¶" in tool["result"]
    assert [e["type"] for e in events if e["type"] in ("tool", "tool_done")] == ["tool", "tool_done"]
    assert next(e for e in events if e["type"] == "tool")["label"] == "Looking up Barrymore"
    assert any(e["type"] == "text_reset" for e in events)          # the text before the lookup was cleared
    last_reset = max(i for i, e in enumerate(events) if e["type"] == "text_reset")
    assert not any(e["type"] == "text" for e in events[last_reset + 1:])   # a lone last sentence rides in the answer
    # the model saw the seven tools, the book prompt and the tool result
    assert "who_is" in calls[0]["tools"] and "read_passage" in calls[0]["tools"]
    assert "BookPal is a spoiler-free companion" in calls[0]["system"]
    assert calls[1]["messages"][-1]["content"][0]["toolResult"]["status"] == "success"
    assert reply["stats"]["turns"] == 2 and reply["stats"]["input_tokens"] == 100 + 100 + 50
    assert agent.finish(g, bookmark, reply)["cards"][0]["card"] == "who_is"


def test_a_refused_tool_call_goes_back_to_the_model(g, scripted):
    bookmark = g.bookmark(chapter=3)
    calls = scripted([tool_turn("t1", "read_passage", {"number": bookmark + 50}),
                      text_turn("I can only read what you have read.")])
    reply, _ = ask(g, bookmark, "Read passage far ahead")
    assert reply["tools"][0]["ok"] is False
    assert calls[1]["messages"][-1]["content"][0]["toolResult"]["status"] == "error"
    assert reply["text"].startswith("I can only")


def test_tools_run_on_the_graph_thread(g, scripted):  # a Relate connection works only on its own thread
    bookmark = g.bookmark(chapter=3)
    scripted([tool_turn("t1", "recap", {}), text_turn("Done.")])
    holder = {}
    pool = ThreadPoolExecutor(1, thread_name_prefix="graph", initializer=lambda: holder.update(g=Graph(HOUND)))
    seen = []

    def on_graph(fn):
        return pool.submit(lambda: (seen.append(threading.current_thread().name), fn(holder["g"]))[1]).result()
    reply = agent.run(HOUND, bookmark, "recap", backend="bedrock", on_graph=on_graph)
    assert reply["tools"][0]["ok"] and seen and all(n.startswith("graph") for n in seen)


def test_a_citation_past_the_bookmark_is_withheld(g, scripted):
    bookmark = g.bookmark(chapter=3)
    scripted([text_turn(f"It happens later (ch 12 ¶{bookmark + 10}).")])
    reply, events = ask(g, bookmark, "What happens?", last_chapter=g.chapter_of(bookmark))
    assert not any(e["type"] == "text" for e in events)             # the gate held every sentence back
    with pytest.raises(SpoilerError):
        agent.finish(g, bookmark, reply)


def test_gives_up_after_the_turn_limit(g, scripted):
    bookmark = g.bookmark(chapter=3)
    scripted([tool_turn(f"t{i}", "recap", {}) for i in range(agent.MAX_TURNS)])
    with pytest.raises(RuntimeError, match="no answer after"):
        ask(g, bookmark, "recap again and again")


def test_an_answer_cut_off_by_the_token_limit_is_an_error(g, scripted):
    bookmark = g.bookmark(chapter=3)
    scripted([text_turn("A very long answer that", stop="max_tokens")])
    with pytest.raises(RuntimeError, match="cut off"):
        ask(g, bookmark, "tell me everything")


def test_complete_json_reads_the_forced_tool_call(monkeypatch):
    class Fake:
        def converse(self, **kw):
            self.kw = kw
            return {"output": {"message": {"content": [{"toolUse": {"toolUseId": "x", "name": "answer",
                                                                     "input": {"ok": True}}}]}},
                    "usage": {"inputTokens": 1000, "outputTokens": 100}, "stopReason": "tool_use"}
    fake = Fake()
    monkeypatch.setattr(bedrock, "client", lambda: fake)
    schema = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"]}
    out = bedrock.complete_json("sonnet", "sys", schema, "user")
    assert out["output"] == {"ok": True}
    assert fake.kw["toolConfig"]["toolChoice"] == {"tool": {"name": "answer"}}
    assert fake.kw["toolConfig"]["tools"][0]["toolSpec"]["inputSchema"] == {"json": schema}
    assert out["stats"]["equivalent_api_usd"] == pytest.approx((1000 * 3 + 100 * 15) / 1e6)


def test_complete_returns_text_and_stats(monkeypatch):
    class Fake:
        def converse(self, **kw):
            return {"output": {"message": {"content": [{"text": " Hello. "}]}}, "usage": {"inputTokens": 10, "outputTokens": 2}}
    monkeypatch.setattr(bedrock, "client", lambda: Fake())
    out = bedrock.complete("haiku", "sys", "user")
    assert out["text"] == "Hello." and out["stats"]["output_tokens"] == 2


def test_model_aliases(monkeypatch):
    monkeypatch.setenv("BOOKPAL_BEDROCK_SONNET", "eu.anthropic.test-sonnet")
    assert bedrock.model_id("sonnet") == "eu.anthropic.test-sonnet"
    assert bedrock.model_id("eu.anthropic.other-model-v1:0") == "eu.anthropic.other-model-v1:0"
    assert bedrock.model_id("haiku").startswith("eu.anthropic.")

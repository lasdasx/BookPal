"""Claude on OpenRouter: the hosted model backend, beside `claude -p`.

OpenRouter is one HTTPS endpoint (OpenAI-style chat completions) with one API key, and a spending limit you set on
the key. It has the same three calls as `claude -p` has in qa.py and extract.py and returns the same shapes, so everything
above this module (the agent's tool loop, the spoiler test) works with either:

  complete(model, system, user)               a plain answer              (like qa.call_claude)
  complete_json(model, system, schema, user)  an answer in a JSON schema  (like extract.call_claude)
  converse_stream(...)                        the streaming call the agent's tool loop uses

The tool loop speaks a Converse-style message and event format; `converse_stream` here turns it into OpenRouter's
request and OpenRouter's streamed chunks back into those events. The key comes from OPENROUTER_API_KEY.
"""

import json
import os
import time
import urllib.error
import urllib.request

URL = "https://openrouter.ai/api/v1/chat/completions"
TITLE = "BookPal"
# "free" costs nothing (about 50 questions a day without credit on the account): for setting things up, not for the numbers
MODELS = {"haiku": "anthropic/claude-haiku-5.5", "sonnet": "anthropic/claude-sonnet-5.5",
          "free": "nvidia/nemotron-3-ultra-550b-a55b:free"}


def model_id(model: str) -> str:
    """The OpenRouter model id for an alias, or `model` itself if it already looks like one ("vendor/name")."""
    if "/" in model:
        return model
    return os.environ.get(f"BOOKPAL_OPENROUTER_{model.upper()}") or MODELS.get(model, model)


def problem() -> str | None:
    """Why OpenRouter cannot be used here, in words for the reader, or None if a key is set."""
    if not os.environ.get("OPENROUTER_API_KEY"):
        return "BookPal on OpenRouter needs an API key: set OPENROUTER_API_KEY (https://openrouter.ai/keys)."
    return None


def friendly_error(e: Exception) -> str:
    """An OpenRouter failure in words for the reader."""
    if isinstance(e, urllib.error.HTTPError):
        body = ""
        try:
            body = (json.loads(e.read().decode()).get("error") or {}).get("message", "")
        except Exception:  # noqa: BLE001
            pass
        if e.code in (401, 403):
            return f"OpenRouter refused the API key: check OPENROUTER_API_KEY. {body[:150]}"
        if e.code == 402:
            return f"The OpenRouter account has no credit left for this request. {body[:200]}".strip()
        if e.code == 429:
            return "OpenRouter is busy or over its rate limit right now. Try again in a minute."
        return f"OpenRouter failed ({e.code}): {body[:200]}"
    return f"OpenRouter failed: {str(e)[:300]}"


def stats_from(model: str, usage: dict, seconds: float, turns: int | None = None) -> dict:
    """The stats dict both backends return. `usage` is summed over turns by add_usage."""
    fresh, out = usage.get("inputTokens", 0), usage.get("outputTokens", 0)
    read, write = usage.get("cacheReadInputTokens", 0), usage.get("cacheWriteInputTokens", 0)
    return {"seconds": round(seconds, 1), "turns": turns, "input_tokens": fresh + read + write, "output_tokens": out,
            "equivalent_api_usd": round(usage["cost"], 6) if "cost" in usage else None, "model_ids": [model_id(model)]}


def add_usage(total: dict, usage: dict) -> None:
    for k in ("inputTokens", "outputTokens", "cacheReadInputTokens", "cacheWriteInputTokens", "cost"):
        if usage.get(k) is not None:
            total[k] = total.get(k, 0) + usage[k]


def to_usage(u: dict) -> dict:
    """OpenRouter's usage block as Converse-style usage (what add_usage sums)."""
    details = u.get("prompt_tokens_details") or {}
    read, write = details.get("cached_tokens") or 0, details.get("cache_write_tokens") or 0
    out = {"inputTokens": max(0, (u.get("prompt_tokens") or 0) - read - write), "outputTokens": u.get("completion_tokens") or 0,
           "cacheReadInputTokens": read, "cacheWriteInputTokens": write}
    if u.get("cost") is not None:
        out["cost"] = u["cost"]
    return out


def request(body: dict, stream: bool = False, timeout: int = 120):
    """POST `body`; the response (a file-like object), or an HTTPError. Retried on 429 and 5xx."""
    key = os.environ.get("OPENROUTER_API_KEY", "")
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json", "X-Title": TITLE,
               "HTTP-Referer": os.environ.get("BOOKPAL_SITE", "https://github.com/lasdasx/BookPal")}
    for attempt in range(3):
        req = urllib.request.Request(URL, data=json.dumps(body).encode(), headers=headers, method="POST")
        try:
            return urllib.request.urlopen(req, timeout=timeout)
        except urllib.error.HTTPError as e:
            if e.code not in (429, 500, 502, 503, 504) or attempt == 2:
                raise
            time.sleep(2 ** attempt)
        except urllib.error.URLError:
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)


def system_message(system: str) -> dict:
    """The system prompt, marked cacheable (Anthropic models cache it; the others ignore the mark)."""
    return {"role": "system", "content": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]}


def complete(model: str, system: str, user: str, max_tokens: int = 4000) -> dict:
    """A plain answer: {text, stats}, like qa.call_claude."""
    t = time.time()
    try:
        with request({"model": model_id(model), "messages": [system_message(system), {"role": "user", "content": user}],
                      "max_tokens": max_tokens}) as res:
            data = json.load(res)
    except Exception as e:  # noqa: BLE001
        raise RuntimeError(friendly_error(e)) from e
    text = ((data.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
    if not text.strip():
        raise RuntimeError(f"OpenRouter returned no answer: {json.dumps(data)[:300]}")
    usage = {}
    add_usage(usage, to_usage(data.get("usage") or {}))
    return {"text": text.strip(), "stats": stats_from(model, usage, time.time() - t)}


ANSWER_WITH_TOOL = "\n\nGive your whole answer by calling the `answer` tool once, and write nothing else."


def complete_json(model: str, system: str, schema: dict, user: str, max_tokens: int = 4000,
                  timeout: int = 120) -> dict:
    """An answer in `schema`: {output, stats}, like extract.call_claude, through one tool call. The call is forced
    where the model allows it; the newest Claude models refuse a forced tool choice (HTTP 400), so then it is asked
    again with the choice left to the model and the prompt telling it to use the tool."""
    t = time.time()
    tool = {"type": "function", "function": {"name": "answer", "description": "Give your answer in this form.",
                                             "parameters": schema}}
    forced = {"type": "function", "function": {"name": "answer"}}
    data = None
    for choice in (forced, "auto"):
        prompt = system if choice is forced else system + ANSWER_WITH_TOOL
        try:
            with request({"model": model_id(model), "messages": [system_message(prompt), {"role": "user", "content": user}],
                          "tools": [tool], "tool_choice": choice, "max_tokens": max_tokens}, timeout=timeout) as res:
                data = json.load(res)
            break
        except urllib.error.HTTPError as e:
            if choice is forced and e.code == 400:
                continue
            raise RuntimeError(friendly_error(e)) from e
        except Exception as e:  # noqa: BLE001
            raise RuntimeError(friendly_error(e)) from e
    calls = ((data.get("choices") or [{}])[0].get("message") or {}).get("tool_calls") or []
    for c in calls:
        try:
            out = json.loads(c["function"]["arguments"])
        except (KeyError, json.JSONDecodeError):
            continue
        if out:
            usage = {}
            add_usage(usage, to_usage(data.get("usage") or {}))
            return {"output": out, "stats": stats_from(model, usage, time.time() - t)}
    raise RuntimeError(f"no structured output from OpenRouter: {json.dumps(data)[:300]}")


def to_openai_messages(system: str, messages: list[dict]) -> list[dict]:
    """The loop's Converse-style messages as OpenAI-style ones."""
    out = [system_message(system)]
    for m in messages:
        if m["role"] == "assistant":
            text = "".join(b.get("text", "") for b in m["content"])
            calls = [{"id": b["toolUse"]["toolUseId"], "type": "function",
                      "function": {"name": b["toolUse"]["name"], "arguments": json.dumps(b["toolUse"]["input"])}}
                     for b in m["content"] if "toolUse" in b]
            msg = {"role": "assistant", "content": text or None}
            if calls:
                msg["tool_calls"] = calls
            out.append(msg)
        else:
            for b in m["content"]:
                if "toolResult" in b:
                    r = b["toolResult"]
                    out.append({"role": "tool", "tool_call_id": r["toolUseId"],
                                "content": "".join(c.get("text", "") for c in r["content"])})
                elif "text" in b:
                    out.append({"role": "user", "content": b["text"]})
    return out


def converse_stream(model: str, system: str, messages: list[dict], tools: list[dict], max_tokens: int):
    """One streaming turn of the tool loop, as Converse-style events (messageStart, contentBlockStart/Delta,
    messageStop, metadata). `tools` are toolSpec dicts; text is content block 0, tool call n is block n+1."""
    body = {"model": model_id(model), "messages": to_openai_messages(system, messages), "max_tokens": max_tokens,
            "stream": True, "usage": {"include": True},
            "tools": [{"type": "function", "function": {"name": t["toolSpec"]["name"],
                                                         "description": t["toolSpec"]["description"],
                                                         "parameters": t["toolSpec"]["inputSchema"]["json"]}} for t in tools]}
    try:
        res = request(body, stream=True)
    except Exception as e:  # noqa: BLE001
        raise RuntimeError(friendly_error(e)) from e

    def events():
        started, stop, usage, seen = False, None, None, set()
        with res:
            for raw in res:
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                payload = line[5:].strip()
                if payload == "[DONE]":
                    break
                chunk = json.loads(payload)
                if chunk.get("error"):
                    raise RuntimeError(f"OpenRouter failed: {str(chunk['error'].get('message', chunk['error']))[:300]}")
                if chunk.get("usage"):
                    usage = chunk["usage"]
                for choice in chunk.get("choices") or []:
                    if not started:
                        started = True
                        yield {"messageStart": {"role": "assistant"}}
                    delta = choice.get("delta") or {}
                    if delta.get("content"):
                        yield {"contentBlockDelta": {"contentBlockIndex": 0, "delta": {"text": delta["content"]}}}
                    for tc in delta.get("tool_calls") or []:
                        i = 1 + tc.get("index", 0)
                        fn = tc.get("function") or {}
                        if i not in seen:
                            seen.add(i)
                            yield {"contentBlockStart": {"contentBlockIndex": i, "start": {"toolUse": {
                                "toolUseId": tc.get("id") or f"call_{i}", "name": fn.get("name", "")}}}}
                        if fn.get("arguments"):
                            yield {"contentBlockDelta": {"contentBlockIndex": i, "delta": {"toolUse": {"input": fn["arguments"]}}}}
                    if choice.get("finish_reason"):
                        stop = choice["finish_reason"]
        if not started:
            raise RuntimeError("OpenRouter returned an empty answer")
        # some providers say "stop" even when the model called tools
        yield {"messageStop": {"stopReason": "tool_use" if seen else {"length": "max_tokens"}.get(stop, "end_turn")}}
        if usage:
            yield {"metadata": {"usage": to_usage(usage)}}

    return events()

"""Claude on Amazon Bedrock: the second model backend, beside `claude -p`.

`claude -p` runs on the reader's own Claude plan; this runs on an AWS account (its credentials, region and
credits), which is how a hosted copy of BookPal can answer judges who have no Claude Code. Three calls:

  complete(model, system, user)               a plain answer              (like qa.call_claude)
  complete_json(model, system, schema, user)  an answer in a JSON schema  (like extract.call_claude)
  converse_stream(...)                        the streaming call the chat agent's tool loop uses

Each returns the same shapes as its `claude -p` twin, stats included, so callers do not care which backend
answered. Nothing here knows about books or spoilers.

Models are aliases ("haiku", "sonnet") mapped to inference-profile ids, because Bedrock serves Claude in
Europe only through those. Override one with BOOKPAL_BEDROCK_HAIKU / BOOKPAL_BEDROCK_SONNET, or pass a full
id. Region and credentials are boto3's usual (AWS_PROFILE, AWS_REGION, an instance role, ...).
"""

import json
import os
import time

REGION_DEFAULT = "eu-central-1"

# Alias -> inference profile id, as `aws bedrock list-inference-profiles --region eu-central-1` lists them
# (the EU profiles keep the data in Europe); the environment variable wins.
MODELS = {
    "haiku": "eu.anthropic.claude-haiku-5-5",
    "sonnet": "eu.anthropic.claude-sonnet-5-5",
}

# US dollars per million tokens (input, output): an estimate for the stats, not a bill. Cache reads count a
# tenth of the input price and cache writes a quarter more.
PRICES = {"haiku": (1.0, 5.0), "sonnet": (3.0, 15.0)}

_client = None


def model_id(model: str) -> str:
    """The inference-profile id for an alias, or `model` itself if it is already an id."""
    if "." in model or model.startswith(("arn:", "anthropic")):
        return model
    return os.environ.get(f"BOOKPAL_BEDROCK_{model.upper()}") or MODELS.get(model, model)


def region() -> str:
    return os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION") or REGION_DEFAULT


def client():
    """The bedrock-runtime client (one per process; boto3 clients are thread-safe)."""
    global _client
    if _client is None:
        import boto3
        from botocore.config import Config
        _client = boto3.Session(region_name=region()).client(
            "bedrock-runtime", config=Config(read_timeout=120, connect_timeout=10, retries={"max_attempts": 3, "mode": "standard"}))
    return _client


def problem() -> str | None:
    """Why Bedrock cannot be used here, in words for the reader, or None if credentials are found."""
    try:
        import boto3
        creds = boto3.Session(region_name=region()).get_credentials()
    except Exception as e:  # noqa: BLE001
        return f"The chat needs AWS credentials, and boto3 failed: {e}"
    if creds is None:
        return ("The chat needs AWS credentials for Amazon Bedrock: set AWS_PROFILE (or run `aws login`) or give "
                "the server an instance role.")
    return None


def friendly_error(e: Exception) -> str:
    """A Bedrock failure in words for the reader."""
    code = (getattr(e, "response", None) or {}).get("Error", {}).get("Code", "")
    text = str(e)
    if code in ("ExpiredTokenException", "UnrecognizedClientException", "InvalidSignatureException") \
            or "NoCredentialsError" in type(e).__name__:
        return "The AWS credentials are missing or expired: sign in again (`aws login`) and retry."
    if code == "AccessDeniedException":
        return ("AWS refused the call: the account has no access to this Claude model in this region "
                f"({region()}), or the role may not invoke it. {text[:200]}")
    if code in ("ThrottlingException", "ServiceQuotaExceededException", "TooManyRequestsException"):
        return "Bedrock is busy or over its quota right now. Try again in a minute."
    if code == "ResourceNotFoundException" or code == "ValidationException" and "model" in text.lower():
        return f"Bedrock does not know this model id in {region()}: check BOOKPAL_BEDROCK_* ({text[:200]})"
    return f"Bedrock failed: {text[:300]}"


def cost(model: str, input_tokens: int, output_tokens: int, cache_read: int = 0, cache_write: int = 0) -> float | None:
    key = next((k for k in PRICES if k in model.lower()), None)
    if key is None:
        return None
    pin, pout = PRICES[key]
    return round((input_tokens * pin + cache_read * pin * 0.1 + cache_write * pin * 1.25 + output_tokens * pout) / 1e6, 6)


def stats_from(model: str, usage: dict, seconds: float, turns: int | None = None) -> dict:
    """The stats dict both backends return, from Bedrock's usage block (summed over turns by the caller)."""
    fresh, out = usage.get("inputTokens", 0), usage.get("outputTokens", 0)
    read, write = usage.get("cacheReadInputTokens", 0), usage.get("cacheWriteInputTokens", 0)
    return {"seconds": round(seconds, 1), "turns": turns, "input_tokens": fresh + read + write, "output_tokens": out,
            "equivalent_api_usd": cost(model, fresh, out, read, write), "model_ids": [model_id(model)]}


def add_usage(total: dict, usage: dict) -> None:
    for k in ("inputTokens", "outputTokens", "cacheReadInputTokens", "cacheWriteInputTokens"):
        total[k] = total.get(k, 0) + (usage.get(k) or 0)


def complete(model: str, system: str, user: str, max_tokens: int = 4000) -> dict:
    """A plain answer: {text, stats}, like qa.call_claude."""
    t = time.time()
    try:
        res = client().converse(modelId=model_id(model), system=[{"text": system}],
                                messages=[{"role": "user", "content": [{"text": user}]}],
                                inferenceConfig={"maxTokens": max_tokens})
    except Exception as e:  # noqa: BLE001
        raise RuntimeError(friendly_error(e)) from e
    blocks = res["output"]["message"]["content"]
    text = "".join(b.get("text", "") for b in blocks).strip()
    if not text:
        raise RuntimeError(f"Bedrock returned no answer: {json.dumps(res.get('stopReason'))}")
    return {"text": text, "stats": stats_from(model, res.get("usage", {}), time.time() - t)}


def complete_json(model: str, system: str, schema: dict, user: str, max_tokens: int = 4000) -> dict:
    """An answer in `schema`: {output, stats}, like extract.call_claude. The schema becomes the input of one
    forced tool call, which is how Bedrock returns structured output."""
    t = time.time()
    tool = {"toolSpec": {"name": "answer", "description": "Give your answer in this form.",
                         "inputSchema": {"json": schema}}}
    try:
        res = client().converse(modelId=model_id(model), system=[{"text": system}],
                                messages=[{"role": "user", "content": [{"text": user}]}],
                                toolConfig={"tools": [tool], "toolChoice": {"tool": {"name": "answer"}}},
                                inferenceConfig={"maxTokens": max_tokens})
    except Exception as e:  # noqa: BLE001
        raise RuntimeError(friendly_error(e)) from e
    for b in res["output"]["message"]["content"]:
        if "toolUse" in b and b["toolUse"].get("input"):
            return {"output": b["toolUse"]["input"], "stats": stats_from(model, res.get("usage", {}), time.time() - t)}
    raise RuntimeError(f"no structured output from Bedrock: {json.dumps(res.get('stopReason'))}")


def converse_stream(model: str, system: str, messages: list[dict], tools: list[dict], max_tokens: int):
    """One streaming turn of the tool loop: the Bedrock event iterator. `tools` are toolSpec dicts. The system
    prompt and the tool list are cached (a cache point after the system prompt)."""
    try:
        return client().converse_stream(
            modelId=model_id(model), system=[{"text": system}, {"cachePoint": {"type": "default"}}],
            messages=messages, toolConfig={"tools": tools}, inferenceConfig={"maxTokens": max_tokens})["stream"]
    except Exception as e:  # noqa: BLE001
        raise RuntimeError(friendly_error(e)) from e

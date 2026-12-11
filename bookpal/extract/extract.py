"""Stage 4: extract the knowledge graph chapter by chapter with `claude -p` (uses the Claude subscription), or with
Claude on OpenRouter (an API key, paid per token).

For chapter N the model sees only chapter N's passages and the registry built from chapters 1..N-1.
The output schema lists only chapter N's passage ids, so every citation lands inside the chapter.
Code, not the model, assigns ids (R0001, F0001) and revealed_at (the order of the first cited passage).

Each chapter's raw output is saved with the hash of its full input, so re-running skips chapters whose
input has not changed. Layout: books/<slug>/extracted/<model>/chNN.json and registry.json.
"""

import hashlib
import json
import re
import subprocess
import time
from copy import deepcopy
from pathlib import Path

from bookpal.books import Book

PROMPT_PATH = Path(__file__).with_name("prompt.md")
ENTITY_TYPES = ["character", "place", "animal", "item", "organisation"]
FACT_KINDS = ["fact", "event", "claim"]
ID_RE = re.compile(r"^[a-z][a-z0-9_]*$")


# ---------------------------------------------------------------- schema

def chapter_schema(passage_ids: list[str]) -> dict:
    pid = {"type": "string", "enum": passage_ids}
    pids = {"type": "array", "items": pid, "minItems": 1}
    text = {"type": "string"}

    def obj(**props):
        return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}

    def arr(item):
        return {"type": "array", "items": item}

    return obj(
        new_entities=arr(obj(id=text, type={"type": "string", "enum": ENTITY_TYPES}, name=text,
                             aliases=arr(text), passage=pid)),
        new_aliases=arr(obj(entity=text, alias=text, passage=pid)),
        same_as=arr(obj(entity=text, same_as=text, passage=pid, explanation=text)),
        mentions=arr(obj(entity=text, passages=pids)),
        relationships=arr(obj(**{"from": text, "to": text, "type": text, "passage": pid})),
        facts=arr(obj(kind={"type": "string", "enum": FACT_KINDS}, text=text, about=arr(text), passages=pids,
                      claimed_by={"type": ["string", "null"]})),
        supersedes=arr(obj(target=text, passage=pid, reason=text)),
    )


# ---------------------------------------------------------------- registry

def empty_registry() -> dict:
    return {"entities": {}, "relationships": [], "facts": [], "identities": [], "problems": [], "resolved": []}


def normalise(name: str) -> str:
    """'Mr. James Desmond' and 'mr_james_desmond' both become 'mr james desmond'."""
    return " ".join(re.sub(r"[^a-z0-9]+", " ", name.lower()).split())


def registry_text(reg: dict) -> str:
    """Compact text form of the registry for the prompt (much smaller than JSON)."""
    lines = ["ENTITIES (id | type | name | other names)"]
    for e in reg["entities"].values():
        lines.append(f"{e['id']} | {e['type']} | {e['name']} | {', '.join(e['aliases'])}")
    if reg["identities"]:
        lines.append("\nSAME PERSON OR THING")
        lines += [f"{i['entity']} = {i['same_as']}" for i in reg["identities"]]
    lines.append("\nRELATIONSHIPS IN FORCE (id: from -> to : type)")
    lines += [f"{r['id']}: {r['from']} -> {r['to']} : {r['type']}"
              for r in reg["relationships"] if r["superseded_at"] is None]
    lines.append("\nFACTS IN FORCE (id [kind, claimed by]: text)")
    for f in reg["facts"]:
        if f["superseded_at"] is None:
            tag = f["kind"] + (f", by {f['claimed_by']}" if f["claimed_by"] else "")
            lines.append(f"{f['id']} [{tag}]: {f['text']}")
    return "\n".join(lines)


def merge(reg: dict, out: dict, chapter: int, order: dict[str, int]) -> dict:
    """Apply one chapter's output to a copy of the registry. Bad items are dropped and logged, not fatal."""
    reg = deepcopy(reg)
    ents = reg["entities"]
    problem = lambda msg: reg["problems"].append({"chapter": chapter, "problem": msg})

    for e in out["new_entities"]:
        if not ID_RE.match(e["id"]):
            problem(f"bad entity id {e['id']!r}")
        elif e["id"] in ents:
            problem(f"new entity {e['id']} already exists; treated as alias update")
            ents[e["id"]]["aliases"] = sorted(set(ents[e["id"]]["aliases"]) | set(e["aliases"]))
        else:
            ents[e["id"]] = {"id": e["id"], "type": e["type"], "name": e["name"], "aliases": sorted(set(e["aliases"])),
                             "revealed_at": order[e["passage"]], "mentions": [], "alias_revealed_at": {}}

    def known(eid, what):
        """The entity id `eid` stands for, or None. An id the registry lacks is matched against every
        entity's name and aliases ('mr_james_desmond' -> the entity with alias 'Mr. James Desmond');
        it resolves only when exactly one entity matches."""
        if eid in ents:
            return eid
        matches = {e["id"] for e in ents.values()
                   if normalise(eid) in {normalise(n) for n in [e["name"], *e["aliases"]]}}
        if len(matches) == 1:
            (match,) = matches
            reg["resolved"].append({"chapter": chapter, "id": eid, "resolved_to": match, "in": what})
            return match
        problem(f"{what} refers to unknown entity {eid!r}"
                + (f" (matches several: {', '.join(sorted(matches))})" if matches else ""))
        return None

    for a in out["new_aliases"]:
        eid = known(a["entity"], "alias")
        if eid and a["alias"] not in ents[eid]["aliases"]:
            ents[eid]["aliases"].append(a["alias"])
            ents[eid]["alias_revealed_at"][a["alias"]] = order[a["passage"]]

    for m in out["mentions"]:
        if eid := known(m["entity"], "mention"):
            ents[eid]["mentions"] = sorted(set(ents[eid]["mentions"]) | {order[p] for p in m["passages"]})

    for s in out["same_as"]:
        a, b = known(s["entity"], "same_as"), known(s["same_as"], "same_as")
        if a and b and a != b:
            reg["identities"].append({**s, "entity": a, "same_as": b, "revealed_at": order[s["passage"]],
                                      "chapter": chapter})

    for r in out["relationships"]:
        a, b = known(r["from"], "relationship"), known(r["to"], "relationship")
        if a and b:
            reg["relationships"].append({"id": f"R{len(reg['relationships']) + 1:04d}", "from": a, "to": b,
                                         "type": r["type"], "passage": r["passage"], "revealed_at": order[r["passage"]],
                                         "superseded_at": None, "chapter": chapter})

    for f in out["facts"]:
        about = list(dict.fromkeys(eid for a in f["about"] if (eid := known(a, "fact"))))
        claimed_by = known(f["claimed_by"], "claimed_by") if f["claimed_by"] else None
        if f["kind"] == "claim" and not claimed_by:
            problem(f"claim without a known claimant: {f['text'][:60]!r}")
        reg["facts"].append({"id": f"F{len(reg['facts']) + 1:04d}", "kind": f["kind"], "text": f["text"], "about": about,
                             "passages": f["passages"], "revealed_at": min(order[p] for p in f["passages"]),
                             "claimed_by": claimed_by, "superseded_at": None, "chapter": chapter})

    by_id = {x["id"]: x for x in reg["relationships"] + reg["facts"]}
    for s in out["supersedes"]:
        target = by_id.get(s["target"])
        if not target:
            problem(f"supersedes unknown {s['target']!r}")
        elif order[s["passage"]] <= target["revealed_at"]:
            problem(f"{s['target']} superseded at or before it was revealed")
        else:
            target["superseded_at"] = order[s["passage"]]
            target["superseded_reason"] = s["reason"]
    return reg


# ---------------------------------------------------------------- the call

def chapter_input(book_meta: dict, chapter: dict, passages: list[dict], reg: dict) -> str:
    body = "\n\n".join(f"[{p['id']}] {p['text']}" for p in passages)
    return (f"BOOK: {book_meta['title']} by {book_meta['author']}\n"
            f"CHAPTER {chapter['n']}: {chapter['title']}\n\n"
            + (f"REGISTRY (from chapters 1-{chapter['n'] - 1})\n{registry_text(reg)}\n\n" if chapter["n"] > 1
               else "REGISTRY: empty (this is the first chapter)\n\n")
            + 
            f"CHAPTER TEXT\n{body}\n")


def call_claude(model: str, system: str, schema: dict, user: str, effort: str | None, timeout: int = 1200) -> dict:
    cmd = ["claude", "-p", "--model", model, "--tools", "", "--strict-mcp-config", "--no-session-persistence",
           "--system-prompt", system, "--json-schema", json.dumps(schema), "--output-format", "json"]
    if effort:
        cmd += ["--effort", effort]
    t = time.time()
    proc = subprocess.run(cmd, input=user, capture_output=True, text=True, timeout=timeout)
    if proc.returncode != 0:
        raise RuntimeError(f"claude -p failed ({proc.returncode}): {proc.stderr[-800:] or proc.stdout[-800:]}")
    res = json.loads(proc.stdout)
    if res.get("is_error") or not res.get("structured_output"):
        raise RuntimeError(f"no structured output: {json.dumps(res)[:800]}")
    usage = res.get("usage", {})
    return {
        "output": res["structured_output"],
        "stats": {
            "seconds": round(time.time() - t, 1),
            "input_tokens": usage.get("input_tokens", 0),
            "cache_creation_input_tokens": usage.get("cache_creation_input_tokens", 0),
            "cache_read_input_tokens": usage.get("cache_read_input_tokens", 0),
            "output_tokens": usage.get("output_tokens", 0),
            "thinking_tokens": usage.get("output_tokens_details", {}).get("thinking_tokens", 0),
            "num_turns": res.get("num_turns"),
            "equivalent_api_usd": res.get("total_cost_usd"),
            "model_ids": list(res.get("modelUsage", {})),
        },
    }


# A chapter's answer runs to about 12,000 tokens (Hound, Haiku); give it room, and time to write it.
OPENROUTER_MAX_TOKENS = 32000
OPENROUTER_TIMEOUT = 900


def call_model(backend: str, model: str, system: str, schema: dict, user: str, effort: str | None) -> dict:
    """{output, stats} from `claude -p` on the reader's plan, or from Claude on OpenRouter (which has no effort
    setting, so `effort` is not sent there)."""
    if backend == "openrouter":
        from bookpal import openrouter
        return openrouter.complete_json(model, system, schema, user, max_tokens=OPENROUTER_MAX_TOKENS,
                                        timeout=OPENROUTER_TIMEOUT)
    return call_claude(model, system, schema, user, effort)


def cost_note(stats: dict) -> str:
    """' (~$0.006)': the API price of the call (what claude -p reports, or what OpenRouter charged), or ''."""
    usd = stats.get("equivalent_api_usd")
    return "" if usd is None else f" (~${usd:.3f})"


def run(book: Book, model: str, chapters: list[int], effort: str | None = None, force: bool = False,
        progress=None, calls: bool = True, backend: str = "claude") -> dict:
    """Extract `chapters` (every chapter before the last one asked for needs an up-to-date result, since it feeds
    the registry). progress(chapter, last) is called before each chapter; calls=False raises instead of calling
    the model. `backend`: claude (claude -p) or openrouter. A saved chapter is reused whichever backend made it."""
    data = json.loads(book.passages_path.read_text(encoding="utf-8"))
    order = {p["id"]: p["order"] for p in data["passages"]}
    system = PROMPT_PATH.read_text(encoding="utf-8")
    out_dir = book.dir / "extracted" / (model + (f"-{effort}" if effort else ""))
    out_dir.mkdir(parents=True, exist_ok=True)

    reg = empty_registry()
    last = max(chapters)
    for ch in data["chapters"]:
        if ch["n"] > last:
            break
        passages = [p for p in data["passages"] if p["chapter"] == ch["n"]]
        schema = chapter_schema([p["id"] for p in passages])
        user = chapter_input(data, ch, passages, reg)
        key = hashlib.sha256(json.dumps([model, effort, system, schema, user]).encode()).hexdigest()
        path = out_dir / f"ch{ch['n']:02d}.json"
        saved = json.loads(path.read_text()) if path.exists() else None
        if progress:
            progress(ch["n"], last)

        if saved and saved["input_sha256"] == key and not force:
            result = saved
            print(f"ch {ch['n']:>2}: cached")
        elif ch["n"] not in chapters:
            raise SystemExit(f"chapter {ch['n']} is needed for the registry but has no up-to-date output; "
                             f"include it in --chapters")
        elif not calls:
            raise RuntimeError(f"chapter {ch['n']} has no up-to-date saved extraction, and model calls are off")
        else:
            print(f"ch {ch['n']:>2}: calling {model} ({len(passages)} passages, prompt ~{len(user) // 4:,} tokens)…",
                  flush=True)
            result = {"chapter": ch["n"], "model": model, "effort": effort, "input_sha256": key,
                      **call_model(backend, model, system, schema, user, effort)}
            path.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
            s = result["stats"]
            o = result["output"]
            tokens_in = s["input_tokens"] + s.get("cache_creation_input_tokens", 0) + s.get("cache_read_input_tokens", 0)
            print(f"       {s['seconds']}s, in {tokens_in:,} / out {s['output_tokens']:,} tokens{cost_note(s)}; "
                  f"{len(o['new_entities'])} entities, {len(o['relationships'])} relationships, {len(o['facts'])} facts")
        reg = merge(reg, result["output"], ch["n"], order)

    (out_dir / "registry.json").write_text(json.dumps(reg, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    if reg["problems"]:
        print(f"{len(reg['problems'])} problems (see registry.json):")
        for p in reg["problems"]:
            print(f"  ch {p['chapter']}: {p['problem']}")
    return reg

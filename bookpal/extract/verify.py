"""Stage 5: verify every extracted item against its chapter, and correct or drop it automatically.

One `claude -p` call per chapter: the chapter's passages plus every item extracted from it
(R relationships, F facts, S supersedes, E new entities that may duplicate an existing one).
Each item gets a verdict: supported, corrected (with the correction) or unsupported (dropped).
Items the verifier skips are kept and counted as unverified.

Reads  extracted/<run>/registry.json
Writes extracted/<run>/verify/chNN.json (cached by input hash) and extracted/<run>/registry.verified.json
"""

import hashlib
import json
from copy import deepcopy
from pathlib import Path

from bookpal.books import Book
from bookpal.extract.extract import FACT_KINDS, call_model, cost_note

PROMPT_PATH = Path(__file__).with_name("verify_prompt.md")
VERDICTS = ["supported", "corrected", "unsupported"]


def verify_schema(item_ids: list[str], passage_ids: list[str], entity_ids: list[str]) -> dict:
    def nullable(t, enum=None):
        s = {"type": [t, "null"]}
        if enum is not None:
            s["enum"] = enum + [None]
        return s

    def obj(**props):
        return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}

    correction = obj(
        type=nullable("string"), **{"from": nullable("string", entity_ids), "to": nullable("string", entity_ids)},
        passage=nullable("string", passage_ids),
        text=nullable("string"), kind=nullable("string", FACT_KINDS), claimed_by=nullable("string", entity_ids),
        passages={"type": ["array", "null"], "items": {"type": "string", "enum": passage_ids}},
    )
    verdict = obj(id={"type": "string", "enum": item_ids}, verdict={"type": "string", "enum": VERDICTS},
                  correction=correction, same_as=nullable("string", entity_ids), note={"type": "string"})
    return obj(verdicts={"type": "array", "items": verdict, "minItems": len(item_ids)})


def chapter_items(reg: dict, ch: int, chapter_of: dict[int, int]) -> list[tuple[str, str]]:
    """(item id, line shown to the verifier) for everything chapter `ch` produced."""
    ents = reg["entities"]
    name = lambda eid: f"{eid} ({ents[eid]['name']})" if eid in ents else eid
    pid = lambda order: f"P{order:04d}"
    items = []
    for r in reg["relationships"]:
        if r["chapter"] == ch:
            items.append((r["id"], f"{r['id']}: {name(r['from'])} -> {name(r['to'])} : {r['type']}  [cites {r['passage']}]"))
    for f in reg["facts"]:
        if f["chapter"] == ch:
            who = f", claimed by {name(f['claimed_by'])}" if f["claimed_by"] else ""
            items.append((f["id"], f"{f['id']} [{f['kind']}{who}]: {f['text']}  [cites {', '.join(f['passages'])}]"))
    for x in reg["relationships"] + reg["facts"]:
        if x["superseded_at"] and chapter_of[x["superseded_at"]] == ch:
            what = (f"relationship {name(x['from'])} -> {name(x['to'])} : {x['type']}" if "type" in x
                    else f"fact \"{x['text']}\"")
            items.append((f"S{x['id']}", f"S{x['id']}: the {what} was overturned at {pid(x['superseded_at'])} "
                                         f"because {x.get('superseded_reason', '')}"))
    if ch > 1:  # identity reveals that matter to a reader are about characters, not boots or huts
        for e in ents.values():
            if e["type"] == "character" and chapter_of[e["revealed_at"]] == ch:
                items.append((f"E{e['id']}", f"E{e['id']}: new {e['type']} {e['name']} "
                                             f"(also called {', '.join(e['aliases']) or 'nothing else'}), first at {pid(e['revealed_at'])}"))
    return items


def apply(reg: dict, verdicts: dict[str, dict], order: dict[str, int]) -> tuple[dict, dict]:
    """Apply all chapters' verdicts to a copy of the registry. Returns (verified registry, counts)."""
    reg = deepcopy(reg)
    ents = reg["entities"]
    counts = {"supported": 0, "corrected": 0, "unsupported": 0, "unverified": 0, "correction_rejected": 0}
    log = reg.setdefault("verification", [])
    drop = set()

    def known(eid):
        return eid in ents

    for x in reg["relationships"] + reg["facts"]:
        v = verdicts.get(x["id"])
        if not v:
            counts["unverified"] += 1
            continue
        counts[v["verdict"]] += 1
        c = v["correction"] or {}
        if v["verdict"] == "unsupported":
            drop.add(x["id"])
            log.append({"id": x["id"], "action": "dropped", "note": v["note"]})
        elif v["verdict"] == "corrected":
            before = {k: x.get(k) for k in ("type", "from", "to", "passage", "text", "kind", "claimed_by", "passages")}
            if "type" in x:  # relationship
                if c.get("from") and known(c["from"]): x["from"] = c["from"]
                if c.get("to") and known(c["to"]): x["to"] = c["to"]
                if c.get("type"): x["type"] = c["type"]
                if c.get("passage"): x["passage"] = c["passage"]
                x["revealed_at"] = order[x["passage"]]
            else:  # fact
                if c.get("text"): x["text"] = c["text"]
                if c.get("kind"): x["kind"] = c["kind"]
                if c.get("claimed_by") and known(c["claimed_by"]): x["claimed_by"] = c["claimed_by"]
                if x["kind"] != "claim" and not c.get("claimed_by") and c.get("kind"): x["claimed_by"] = None
                if c.get("passages"): x["passages"] = c["passages"]
                x["revealed_at"] = min(order[p] for p in x["passages"])
            after = {k: x.get(k) for k in before}
            if after == before:
                counts["correction_rejected"] += 1
            log.append({"id": x["id"], "action": "corrected", "before": before, "after": after, "note": v["note"]})

    for x in reg["relationships"] + reg["facts"]:
        v = verdicts.get(f"S{x['id']}")
        if not x["superseded_at"] or not v:
            continue
        if v["verdict"] == "unsupported" or x["id"] in drop:
            log.append({"id": f"S{x['id']}", "action": "supersede removed", "note": v["note"]})
            x["superseded_at"] = None
            x.pop("superseded_reason", None)
        elif v["verdict"] == "corrected" and (v["correction"] or {}).get("passage"):
            new_at = order[v["correction"]["passage"]]
            if new_at > x["revealed_at"]:
                log.append({"id": f"S{x['id']}", "action": "supersede moved", "from": x["superseded_at"], "to": new_at})
                x["superseded_at"] = new_at

    for eid, e in list(ents.items()):
        v = verdicts.get(f"E{eid}")
        if v and v["verdict"] in ("supported", "corrected") and v.get("same_as") and known(v["same_as"]) and v["same_as"] != eid:
            passage = (v["correction"] or {}).get("passage")
            at = order[passage] if passage else e["revealed_at"]
            reg["identities"].append({"entity": eid, "same_as": v["same_as"], "passage": f"P{at:04d}",
                                      "explanation": v["note"], "revealed_at": at, "chapter": None, "source": "verifier"})
            log.append({"id": f"E{eid}", "action": "identity added", "same_as": v["same_as"], "at": at})

    reg["relationships"] = [r for r in reg["relationships"] if r["id"] not in drop]
    reg["facts"] = [f for f in reg["facts"] if f["id"] not in drop]
    return reg, counts


def run(book: Book, run_name: str, force: bool = False, model: str | None = None,
        chapters: list[int] | None = None, progress=None, calls: bool = True, backend: str = "claude") -> dict | None:
    """Verify with `model` (default: the extraction model). With `chapters`, verify only those and report,
    without writing the verified registry. progress(chapter, last) is called before each chapter; calls=False
    raises instead of calling the model. `backend`: claude (claude -p) or openrouter."""
    run_dir = book.dir / "extracted" / run_name
    reg = json.loads((run_dir / "registry.json").read_text())
    data = json.loads(book.passages_path.read_text())
    order = {p["id"]: p["order"] for p in data["passages"]}
    chapter_of = {p["order"]: p["chapter"] for p in data["passages"]}
    system = PROMPT_PATH.read_text()
    model = model or json.loads(next(run_dir.glob("ch*.json")).read_text())["model"]
    out_dir = run_dir / f"verify-{model}"
    out_dir.mkdir(exist_ok=True)

    verdicts: dict[str, dict] = {}
    for ch in data["chapters"]:
        if chapters and ch["n"] not in chapters:
            continue
        items = chapter_items(reg, ch["n"], chapter_of)
        if not items:
            continue
        passages = [p for p in data["passages"] if p["chapter"] == ch["n"]]
        earlier = [e for e in reg["entities"].values() if chapter_of[e["revealed_at"]] < ch["n"]]
        schema = verify_schema([i for i, _ in items], [p["id"] for p in passages], sorted(reg["entities"]))
        user = (f"BOOK: {data['title']} by {data['author']}\nCHAPTER {ch['n']}: {ch['title']}\n\n"
                + ("EXISTING ENTITIES FROM EARLIER CHAPTERS (id: name, other names)\n"
                   + "\n".join(f"{e['id']}: {e['name']}, {', '.join(e['aliases'])}" for e in earlier) + "\n\n"
                   if earlier else "")
                + "ITEMS\n" + "\n".join(line for _, line in items) + "\n\n"
                + "CHAPTER TEXT\n" + "\n\n".join(f"[{p['id']}] {p['text']}" for p in passages) + "\n")
        key = hashlib.sha256(json.dumps([model, system, schema, user]).encode()).hexdigest()
        path = out_dir / f"ch{ch['n']:02d}.json"
        saved = json.loads(path.read_text()) if path.exists() else None
        if progress:
            progress(ch["n"], data["chapters"][-1]["n"])
        if saved and saved["input_sha256"] == key and not force:
            result = saved
            print(f"verify ch {ch['n']:>2}: cached")
        elif not calls:
            raise RuntimeError(f"chapter {ch['n']} has no up-to-date saved verification, and model calls are off")
        else:
            print(f"verify ch {ch['n']:>2}: {len(items)} items, calling {model}…", flush=True)
            result = {"chapter": ch["n"], "model": model, "input_sha256": key,
                      **call_model(backend, model, system, schema, user, effort=None)}
            path.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n")
            s = result["stats"]
            tally = {k: sum(v["verdict"] == k for v in result["output"]["verdicts"]) for k in VERDICTS}
            print(f"       {s['seconds']}s, out {s['output_tokens']:,} tokens{cost_note(s)}; {tally}")
        for v in result["output"]["verdicts"]:
            verdicts[v["id"]] = v

    if chapters:
        return None
    verified, counts = apply(reg, verdicts, order)
    verified["verification_counts"] = counts
    (run_dir / "registry.verified.json").write_text(json.dumps(verified, ensure_ascii=False, indent=1) + "\n")
    total = sum(counts[k] for k in ("supported", "corrected", "unsupported", "unverified"))
    print(f"verified {total} relationships and facts: " + ", ".join(f"{k} {v}" for k, v in counts.items()))
    print(f"identities: {[(i['entity'], i['same_as']) for i in verified['identities']]}")
    return verified

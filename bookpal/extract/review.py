"""Score extraction runs against books/<slug>/checks.json and compare their size and token use.

  bookpal review hound haiku sonnet-medium
  bookpal review hound haiku haiku@verified
"""

import json
import re

from bookpal.books import Book


def item_texts(reg: dict) -> dict[str, list[tuple[int, str, str]]]:
    """(revealed_at, label, searchable text) for every item, by kind."""
    # An alias added in a later chapter is revealed then, not when the entity first appeared.
    ents = []
    for e in reg["entities"].values():
        later = e.get("alias_revealed_at", {})
        early = [a for a in e["aliases"] if a not in later]
        ents.append((e["revealed_at"], e["id"], f"{e['id']} {e['name']} {' '.join(early)}"))
        ents += [(at, e["id"], f"{e['id']} {e['name']} {alias}") for alias, at in later.items()]
    rels = [(r["revealed_at"], r["id"], f"{r['from']} -> {r['to']} : {r['type']}") for r in reg["relationships"]]
    rels += [(i["revealed_at"], "same_as", f"{i['entity']} -> {i['same_as']} : same as") for i in reg["identities"]]
    facts = [(f["revealed_at"], f["id"], f"{f['kind']} {f['claimed_by'] or ''}: {f['text']}".replace(" :", ":"))
             for f in reg["facts"]]
    return {"entity": ents, "relationship": rels, "fact": facts, "any": ents + rels + facts}


def score(book: Book, run: str) -> dict:
    # "haiku" scores the raw registry; "haiku@verified" scores the verified one.
    name, _, variant = run.partition("@")
    run_dir = book.dir / "extracted" / name
    reg = json.loads((run_dir / ("registry.verified.json" if variant == "verified" else "registry.json")).read_text())
    data = json.loads(book.passages_path.read_text())
    chapter_end = {c["n"]: c["last_passage"] for c in data["chapters"]}
    outputs = sorted(run_dir.glob("ch*.json"))
    extracted_to = max(json.loads(p.read_text())["chapter"] for p in outputs)
    checks = json.loads((book.dir / "checks.json").read_text())["checks"]
    items = item_texts(reg)
    superseded = {x["id"]: x["superseded_at"] for x in reg["relationships"] + reg["facts"]}

    results = []
    for c in checks:
        chapter = c.get("by_chapter") or c.get("until_chapter")
        if c["kind"] in ("must", "must_supersede") and chapter > extracted_to:
            continue
        limit = chapter_end[min(chapter, extracted_to)]
        pattern = re.compile(c["pattern"], re.I)
        hits = [(at, label, text) for at, label, text in items[c["in"]] if at <= limit and pattern.search(text)]
        if c["kind"] == "must_supersede":
            hits = [h for h in hits if (superseded.get(h[1]) or 10**9) <= limit] or hits
            ok = any((superseded.get(h[1]) or 10**9) <= limit for h in hits)
        else:
            ok = bool(hits) if c["kind"] == "must" else not hits
        evidence = "" if (ok and c["kind"] == "must_not") else (f"{hits[0][1]} P{hits[0][0]:04d}: {hits[0][2]}" if hits else "not found")
        results.append({"id": c["id"], "kind": c["kind"], "pass": ok, "evidence": evidence})

    stats = [json.loads(p.read_text())["stats"] for p in outputs]
    return {
        "run": run, "chapters": extracted_to, "results": results,
        "entities": len(reg["entities"]), "relationships": len(reg["relationships"]), "facts": len(reg["facts"]),
        "problems": len(reg["problems"]),
        "output_tokens": sum(s["output_tokens"] for s in stats),
        "thinking_tokens": sum(s["thinking_tokens"] for s in stats),
        "input_tokens": sum(s["input_tokens"] + s["cache_creation_input_tokens"] + s["cache_read_input_tokens"] for s in stats),
        "seconds": sum(s["seconds"] for s in stats),
        "equivalent_api_usd": sum(s["equivalent_api_usd"] or 0 for s in stats),
    }


def run(book: Book, runs: list[str]) -> None:
    scores = [score(book, r) for r in runs]
    for s in scores:
        passed = sum(r["pass"] for r in s["results"])
        print(f"\n== {s['run']} (chapters 1-{s['chapters']}): {passed}/{len(s['results'])} checks pass")
        for r in s["results"]:
            if not r["pass"]:
                print(f"   FAIL {r['kind']:9} {r['id']}: {r['evidence'][:150]}")
    print(f"\n{'run':<16}{'checks':>8}{'entities':>10}{'rels':>6}{'facts':>7}{'probs':>7}"
          f"{'in tok':>9}{'out tok':>9}{'think':>8}{'secs':>7}{'~API $':>8}")
    for s in scores:
        passed = sum(r["pass"] for r in s["results"])
        print(f"{s['run']:<16}{passed:>4}/{len(s['results']):<3}{s['entities']:>10}{s['relationships']:>6}{s['facts']:>7}"
              f"{s['problems']:>7}{s['input_tokens']:>9,}{s['output_tokens']:>9,}{s['thinking_tokens']:>8,}"
              f"{s['seconds']:>7.0f}{s['equivalent_api_usd']:>8.3f}")

"""Stage 6: load the verified registry, passages and embeddings into Relate.

Writes books/<slug>/book.rl (the committed store) and books/<slug>/graph.json, Relate's own JSON
snapshot of it (made by `relate clone ... --to-snapshot-format json`), which the browser viewer loads.

Graph model. Every node and relationship that a reader learns about carries revealed_at (a passage
order); things the book later overturns also carry superseded_at. A bookmark b sees an item when
revealed_at <= b and (superseded_at IS NULL OR superseded_at > b).

  (:Book)-[:HAS_CHAPTER]->(:Chapter)-[:HAS_PASSAGE]->(:Passage)-[:NEXT]->(:Passage)
  (:Passage)-[:MENTIONS]->(:Entity)              Entity also has :Character|:Place|:Animal|:Item|:Organisation
  (:Entity)-[:RELATED_TO {type, revealed_at, superseded_at, passage}]->(:Entity)
  (:Entity)-[:SAME_AS {revealed_at, passage}]->(:Entity)
  (:Fact)-[:ABOUT]->(:Entity), (:Fact)-[:EVIDENCED_BY]->(:Passage), (:Fact)-[:CLAIMED_BY]->(:Entity)
        Fact also has :Event or :Claim by kind
  Entity aliases are parallel lists: aliases[i] is revealed at alias_revealed_at[i].
"""

import json
import shutil
import subprocess
import tempfile
from pathlib import Path

import numpy as np
import relate

from bookpal.books import REPO_ROOT, Book

RELATE_BIN = REPO_ROOT / ".tools" / "relate"
LABELS = {"character": "Character", "place": "Place", "animal": "Animal", "item": "Item", "organisation": "Organisation"}
BATCH = 200


def batched(db, query: str, rows: list[dict]) -> None:
    for i in range(0, len(rows), BATCH):
        db.execute(query, {"rows": rows[i : i + BATCH]})


def build(book: Book, registry_path: Path, rl_path: Path) -> None:
    reg = json.loads(registry_path.read_text())
    data = json.loads(book.passages_path.read_text())
    meta = json.loads(book.embeddings_meta_path.read_text())
    vectors = np.load(book.embeddings_path)
    if meta["passage_ids"] != [p["id"] for p in data["passages"]]:
        raise SystemExit("embeddings do not match passages.json; run `bookpal ingest <book> --steps embed`")
    order = {p["id"]: p["order"] for p in data["passages"]}
    by_order = {p["order"]: p["id"] for p in data["passages"]}

    if rl_path.exists():
        rl_path.unlink()
    db = relate.connect(str(rl_path))
    db.execute("CREATE INDEX passage_id IF NOT EXISTS FOR (p:Passage) ON (p.id)")
    db.execute("CREATE INDEX passage_order IF NOT EXISTS FOR (p:Passage) ON (p.`order`)")
    db.execute("CREATE INDEX entity_id IF NOT EXISTS FOR (e:Entity) ON (e.id)")
    db.execute("CREATE INDEX fact_id IF NOT EXISTS FOR (f:Fact) ON (f.id)")

    db.execute("CREATE (:Book {slug: $slug, title: $title, author: $author, passages: $n})",
               {"slug": book.slug, "title": data["title"], "author": data["author"], "n": len(data["passages"])})
    batched(db, """UNWIND $rows AS c MATCH (b:Book)
                   CREATE (b)-[:HAS_CHAPTER]->(:Chapter {n: c.n, title: c.title, first_passage: c.first_passage,
                                                         last_passage: c.last_passage, words: c.words})""",
            data["chapters"])
    batched(db, """UNWIND $rows AS p MATCH (c:Chapter {n: p.chapter})
                   CREATE (c)-[:HAS_PASSAGE]->(:Passage {id: p.id, order: p.order, chapter: p.chapter, text: p.text,
                          words: p.words, embedding: vector(p.vec, size(p.vec), FLOAT32)})""",
            [{**p, "vec": vectors[i].tolist()} for i, p in enumerate(data["passages"])])
    batched(db, """UNWIND $rows AS r MATCH (a:Passage {order: r.a}) MATCH (b:Passage {order: r.b})
                   CREATE (a)-[:NEXT]->(b)""", [{"a": i, "b": i + 1} for i in range(1, len(data["passages"]))])

    # Entities, one label per type.
    for etype, label in LABELS.items():
        rows = []
        for e in reg["entities"].values():
            if e["type"] != etype:
                continue
            later = e.get("alias_revealed_at", {})
            rows.append({"id": e["id"], "name": e["name"], "type": e["type"], "revealed_at": e["revealed_at"],
                         "aliases": e["aliases"],
                         "alias_revealed_at": [later.get(a, e["revealed_at"]) for a in e["aliases"]],
                         "mentions": e["mentions"]})
        batched(db, f"""UNWIND $rows AS e CREATE (:Entity:{label} {{id: e.id, name: e.name, type: e.type,
                        revealed_at: e.revealed_at, aliases: e.aliases, alias_revealed_at: e.alias_revealed_at}})""", rows)
        batched(db, """UNWIND $rows AS e UNWIND e.mentions AS o
                       MATCH (n:Entity {id: e.id}) MATCH (p:Passage {order: o}) CREATE (p)-[:MENTIONS]->(n)""", rows)

    batched(db, """UNWIND $rows AS r MATCH (a:Entity {id: r.from}) MATCH (b:Entity {id: r.to})
                   CREATE (a)-[:RELATED_TO {id: r.id, type: r.type, revealed_at: r.revealed_at,
                                            superseded_at: r.superseded_at, passage: r.passage}]->(b)""",
            reg["relationships"])
    batched(db, """UNWIND $rows AS i MATCH (a:Entity {id: i.entity}) MATCH (b:Entity {id: i.same_as})
                   CREATE (a)-[:SAME_AS {revealed_at: i.revealed_at, passage: i.passage}]->(b)""",
            [{**i, "passage": i["passage"] if i["passage"] in order else by_order[i["revealed_at"]]}
             for i in reg["identities"]])

    for kind, extra in (("fact", ""), ("event", ":Event"), ("claim", ":Claim")):
        rows = [f for f in reg["facts"] if f["kind"] == kind]
        batched(db, f"""UNWIND $rows AS f CREATE (:Fact{extra} {{id: f.id, kind: f.kind, text: f.text,
                        revealed_at: f.revealed_at, superseded_at: f.superseded_at, chapter: f.chapter}})""", rows)
    batched(db, """UNWIND $rows AS f UNWIND f.about AS a
                   MATCH (x:Fact {id: f.id}) MATCH (e:Entity {id: a}) CREATE (x)-[:ABOUT]->(e)""", reg["facts"])
    batched(db, """UNWIND $rows AS f UNWIND f.passages AS pid
                   MATCH (x:Fact {id: f.id}) MATCH (p:Passage {id: pid}) CREATE (x)-[:EVIDENCED_BY]->(p)""", reg["facts"])
    batched(db, """UNWIND $rows AS f MATCH (x:Fact {id: f.id}) MATCH (e:Entity {id: f.claimed_by})
                   CREATE (x)-[:CLAIMED_BY]->(e)""", [f for f in reg["facts"] if f["claimed_by"]])
    db.execute("""CREATE VECTOR INDEX passage_embedding IF NOT EXISTS FOR (p:Passage) ON (p.embedding)
                  OPTIONS {indexConfig: {`vector.dimensions`: 384, `vector.similarity_function`: 'cosine'}}""")
    db.close()


def export_snapshot(rl_path: Path, out_path: Path) -> None:
    """Relate's own JSON snapshot of the store, for the browser."""
    if not RELATE_BIN.exists():
        raise SystemExit(f"{RELATE_BIN} is missing: download the relate v1.5.0 binary there (see spikes/RESULTS.md)")
    with tempfile.TemporaryDirectory() as tmp:
        dest = Path(tmp) / "clone"
        subprocess.run([str(RELATE_BIN), "clone", str(rl_path), str(dest), "--to-snapshot-format", "json"],
                       check=True, capture_output=True, text=True)
        shutil.copyfile(dest / "graph.json", out_path)


def check(rl_path: Path) -> dict:
    """Counts and invariants on the finished store."""
    db = relate.connect(str(rl_path), read_only=True)
    one = lambda q: list(db.execute(q))[0]["n"]
    counts = {
        "passages": one("MATCH (p:Passage) RETURN count(p) AS n"),
        "entities": one("MATCH (e:Entity) RETURN count(e) AS n"),
        "facts": one("MATCH (f:Fact) RETURN count(f) AS n"),
        "related_to": one("MATCH ()-[r:RELATED_TO]->() RETURN count(r) AS n"),
        "same_as": one("MATCH ()-[r:SAME_AS]->() RETURN count(r) AS n"),
        "mentions": one("MATCH ()-[r:MENTIONS]->() RETURN count(r) AS n"),
    }
    problems = {
        "facts without evidence": one("MATCH (f:Fact) WHERE NOT (f)-[:EVIDENCED_BY]->() RETURN count(f) AS n"),
        "facts revealed before their first evidence": one(
            "MATCH (f:Fact)-[:EVIDENCED_BY]->(p:Passage) WITH f, min(p.order) AS first "
            "WHERE f.revealed_at < first RETURN count(f) AS n"),
        "relationships to entities not yet revealed": one(
            "MATCH (a:Entity)-[r:RELATED_TO]->(b:Entity) "
            "WHERE r.revealed_at < a.revealed_at OR r.revealed_at < b.revealed_at RETURN count(r) AS n"),
        "superseded at or before reveal": one(
            "MATCH ()-[r:RELATED_TO]->() WHERE r.superseded_at IS NOT NULL AND r.superseded_at <= r.revealed_at "
            "RETURN count(r) AS n"),
    }
    db.close()
    return {"counts": counts, "problems": problems}


def run(book: Book, run_name: str) -> None:
    run_dir = book.dir / "extracted" / run_name
    registry_path = run_dir / "registry.verified.json"
    if not registry_path.exists():
        raise SystemExit(f"{registry_path} is missing: run `bookpal verify {book.slug} {run_name}` first")
    rl_path, json_path = book.dir / "book.rl", book.dir / "graph.json"
    build(book, registry_path, rl_path)
    export_snapshot(rl_path, json_path)
    report = check(rl_path)
    print(f"load: {rl_path.name} ({rl_path.stat().st_size / 1e6:.1f} MB), {json_path.name} "
          f"({json_path.stat().st_size / 1e6:.1f} MB)")
    print("       " + ", ".join(f"{k} {v}" for k, v in report["counts"].items()))
    for k, v in report["problems"].items():
        print(f"  {'ok  ' if v == 0 else 'WARN'} {k}: {v}")

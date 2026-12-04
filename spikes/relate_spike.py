"""Relate spike: can Relate do what BookPal needs?

Builds a toy Hound graph in a .rl file, closes it, reopens it read-only, and runs the
bookmark-gated queries the app depends on. Each check prints PASS or FAIL with the error.

  uv run python spikes/relate_spike.py
"""

import json
import shutil
import sys
import traceback
from pathlib import Path

import numpy as np
import relate

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "spikes" / "out"
DB = OUT / "toy.rl"
results: list[tuple[str, bool, str]] = []


def check(name):
    def wrap(fn):
        try:
            detail = fn()
            results.append((name, True, detail or ""))
        except Exception as e:  # report and keep going: the point is to see everything that fails
            results.append((name, False, f"{type(e).__name__}: {e}".splitlines()[0][:300]))
            traceback.print_exc(file=sys.stderr)
        return fn
    return wrap


def rows(db, q, params=None):
    return [r.to_dict() if hasattr(r, "to_dict") else dict(r) for r in db.execute(q, params or {})]


# Bookmarks are passage orders. In the toy book:
#  P140 Stapleton appears; P150 Beryl appears as his "sister"; P390 she is revealed as his wife
#  (the sister link is superseded); P392 Stapleton = Vandeleur; P420 he is Sir Charles's nephew.
GATE = "r.revealed_at <= $b AND (r.superseded_at IS NULL OR r.superseded_at > $b)"


def build(db):
    db.execute("""
    CREATE (b:Book {slug: 'hound', title: 'The Hound of the Baskervilles'})
    CREATE (s:Character {id: 'stapleton', name: 'Stapleton', aliases: ['Jack Stapleton'], revealed_at: 140})
    CREATE (y:Character {id: 'beryl', name: 'Beryl Stapleton', aliases: ['Miss Stapleton'], revealed_at: 150})
    CREATE (v:Character {id: 'vandeleur', name: 'Vandeleur', aliases: [], revealed_at: 392})
    CREATE (c:Character {id: 'sir_charles', name: 'Sir Charles Baskerville', aliases: [], revealed_at: 5})
    CREATE (h:Character {id: 'sir_henry', name: 'Sir Henry Baskerville', aliases: [], revealed_at: 53})
    CREATE (h)-[:RELATED_TO {type: 'nephew of', revealed_at: 53}]->(c)
    CREATE (h)-[:RELATED_TO {type: 'met on the moor', revealed_at: 160}]->(s)
    CREATE (s)-[:RELATED_TO {type: 'brother of', revealed_at: 150, superseded_at: 390}]->(y)
    CREATE (s)-[:RELATED_TO {type: 'husband of', revealed_at: 390}]->(y)
    CREATE (s)-[:ALIAS_OF {revealed_at: 392}]->(v)
    CREATE (s)-[:RELATED_TO {type: 'nephew of', revealed_at: 420}]->(c)
    """)
    texts = {
        140: "A small, slim, clean-shaven, prim-faced man... 'I am Stapleton, of Merripit House.'",
        150: "I could not doubt that this was the Miss Stapleton of whom I had been told.",
        390: "The lady who has passed here as Miss Stapleton is in reality his wife.",
        420: "The fellow is a Baskerville, that is evident.",
    }
    rng = np.random.default_rng(0)
    for order, text in texts.items():
        vec = rng.standard_normal(384).astype(np.float32)
        vec /= np.linalg.norm(vec)
        db.execute(
            "CREATE (:Passage {id: $id, order: $order, chapter: $ch, text: $text, embedding: vector($vec, 384, FLOAT32)})",
            {"id": f"P{order:04d}", "order": order, "ch": order // 30 + 1, "text": text, "vec": vec.tolist()},
        )
    db.execute("""
    MATCH (p:Passage {order: 390}), (s:Character {id: 'stapleton'}), (y:Character {id: 'beryl'})
    CREATE (f:Fact {text: 'Beryl is Stapleton\\'s wife, not his sister', revealed_at: 390})
    CREATE (f)-[:ABOUT]->(s), (f)-[:ABOUT]->(y), (f)-[:EVIDENCED_BY]->(p)
    """)


def main():
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)

    @check("1. create a .rl file, write, close")
    def _():
        db = relate.connect(str(DB))
        build(db)
        db.close()
        return f"{DB.name}: {'file' if DB.is_file() else 'directory' if DB.is_dir() else 'missing'}, " \
               f"{sum(f.stat().st_size for f in OUT.rglob('*') if f.is_file()):,} bytes on disk"

    db = relate.connect(str(DB), read_only=True)

    @check("2. reopen read-only and count")
    def _():
        n = rows(db, "MATCH (n) RETURN count(n) AS n")[0]["n"]
        m = rows(db, "MATCH ()-[r]->() RETURN count(r) AS n")[0]["n"]
        return f"{n} nodes, {m} relationships"

    @check("3. list property (aliases)")
    def _():
        r = rows(db, "MATCH (c:Character) WHERE 'Miss Stapleton' IN c.aliases RETURN c.name AS name")
        assert [x["name"] for x in r] == ["Beryl Stapleton"], r
        return "IN on a list property works"

    def relationships_at(b):
        r = rows(db, f"""
            MATCH (a:Character {{id: 'stapleton'}})-[r]-(o:Character)
            WHERE {GATE}
            RETURN type(r) AS t, r.type AS rel, o.id AS other ORDER BY other, rel""", {"b": b})
        return [(x["t"], x["rel"], x["other"]) for x in r]

    @check("4. bookmark gate on relationship properties (incl. superseded_at IS NULL)")
    def _():
        at200 = relationships_at(200)
        at400 = relationships_at(400)
        assert at200 == [("RELATED_TO", "brother of", "beryl"), ("RELATED_TO", "met on the moor", "sir_henry")], at200
        assert ("RELATED_TO", "husband of", "beryl") in at400 and ("ALIAS_OF", None, "vandeleur") in at400, at400
        assert not any(rel == "brother of" for _, rel, _ in at400), "superseded link still visible"
        return f"bookmark 200 -> {len(at200)} links (sister, met), 400 -> {len(at400)} (wife, alias; no sister)"

    def path_at(b):
        r = rows(db, f"""
            MATCH p = shortestPath((a:Character {{id: 'stapleton'}})-[*..4]-(z:Character {{id: 'sir_charles'}}))
            WHERE all(r IN relationships(p) WHERE {GATE})
            RETURN [n IN nodes(p) | n.id] AS ids, [r IN relationships(p) | coalesce(r.type, type(r))] AS rels""",
                 {"b": b})
        return r[0] if r else None

    @check("5. shortestPath with the bookmark gate applied to every hop")
    def _():
        p200, p430 = path_at(200), path_at(430)
        assert p200 and p200["ids"] == ["stapleton", "sir_henry", "sir_charles"], p200
        assert p430 and p430["ids"] == ["stapleton", "sir_charles"], p430
        return f"b=200: {' - '.join(p200['ids'])} via {p200['rels']}; b=430: {' - '.join(p430['ids'])}"

    @check("6. variable-length path fallback (all paths, filter, shortest first)")
    def _():
        r = rows(db, f"""
            MATCH p = (a:Character {{id: 'stapleton'}})-[*1..3]-(z:Character {{id: 'sir_charles'}})
            WHERE all(r IN relationships(p) WHERE {GATE})
            RETURN [n IN nodes(p) | n.id] AS ids ORDER BY length(p) LIMIT 1""", {"b": 200})
        assert r and r[0]["ids"] == ["stapleton", "sir_henry", "sir_charles"], r
        return "works"

    @check("7. fact with its evidence passage (the path proof)")
    def _():
        r = rows(db, """
            MATCH (f:Fact)-[:ABOUT]->(:Character {id: 'beryl'}), (f)-[:EVIDENCED_BY]->(p:Passage)
            WHERE f.revealed_at <= $b RETURN f.text AS fact, p.id AS pid, p.text AS quote""", {"b": 400})
        assert r and r[0]["pid"] == "P0390", r
        hidden = rows(db, "MATCH (f:Fact) WHERE f.revealed_at <= $b RETURN f.text AS t", {"b": 300})
        assert hidden == [], hidden
        return f"b=400 -> {r[0]['pid']}: {r[0]['quote'][:40]}…; b=300 -> hidden"

    @check("8. vector property round-trips as relate.Vector")
    def _():
        v = rows(db, "MATCH (p:Passage {order: 390}) RETURN p.embedding AS e")[0]["e"]
        return f"{type(v).__name__}, dimension {getattr(v, 'dimension', '?')}"

    query = None

    @check("9a. cosine similarity in Cypher, gated by p.order <= $b")
    def _():
        nonlocal query
        q = rows(db, "MATCH (p:Passage {order: 390}) RETURN p.embedding AS e")[0]["e"]
        query = list(q.values) if hasattr(q, "values") else q
        for fn in ["vector.similarity.cosine", "vector_similarity_cosine", "vector.cosine"]:
            try:
                r = rows(db, f"""
                    MATCH (p:Passage) WHERE p.order <= $b
                    WITH p, {fn}(p.embedding, vector($q, 384, FLOAT32)) AS score
                    RETURN p.id AS id, score ORDER BY score DESC LIMIT 2""", {"b": 400, "q": query})
                assert r[0]["id"] == "P0390", r
                gated = rows(db, f"""
                    MATCH (p:Passage) WHERE p.order <= $b
                    WITH p, {fn}(p.embedding, vector($q, 384, FLOAT32)) AS score
                    RETURN p.id AS id ORDER BY score DESC LIMIT 1""", {"b": 300, "q": query})
                assert gated and gated[0]["id"] != "P0390", gated
                return f"{fn}() works; top at b=400 is P0390 ({r[0]['score']:.3f}); at b=300 it is excluded"
            except relate.Error as e:
                last = e
        raise last

    db.close()

    @check("9b. vector index (CREATE VECTOR INDEX)")
    def _():
        w = relate.connect(str(DB))
        try:
            w.execute("CREATE VECTOR INDEX passage_embedding IF NOT EXISTS FOR (p:Passage) ON (p.embedding) "
                      "OPTIONS {indexConfig: {`vector.dimensions`: 384, `vector.similarity_function`: 'cosine'}}")
            idx = rows(w, "SHOW INDEXES")
            return f"created; SHOW INDEXES -> {[i.get('name') for i in idx]}"
        finally:
            w.close()

    width = max(len(n) for n, _, _ in results)
    print()
    for name, ok, detail in results:
        print(f"{'PASS' if ok else 'FAIL'}  {name:<{width}}  {detail}")
    json.dump([{"check": n, "pass": ok, "detail": d} for n, ok, d in results],
              open(OUT / "results.json", "w"), indent=1)


if __name__ == "__main__":
    main()

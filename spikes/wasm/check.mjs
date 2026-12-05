// Load Relate's own JSON snapshot of a .rl file (graph.json, made by
//   relate clone book.rl DIR --to-snapshot-format json) into an in-memory RelateDb
// running in WebAssembly, then run the same bookmark-gated queries as the Python spike.
//   node spikes/wasm/check.mjs spikes/out/clone-json/graph.json
// With --scale N it instead loads a synthetic graph of N nodes / 2N relationships and times it.
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { initSync, RelateDb } from "@relate/relate-wasm";

const require = createRequire(import.meta.url);
initSync({ module: readFileSync(require.resolve("@relate/relate-wasm/relate_bg.wasm")) });

function run(db, q, params = null) {
  const res = JSON.parse(db.execute(q, params ? JSON.stringify(params) : null));
  if (res.error) throw new Error(`${res.error}\n  in: ${q.trim().slice(0, 120)}`);
  return res.rows;
}

const LABEL_OK = /^[A-Za-z_][A-Za-z0-9_]*$/;

// Relate's JSON snapshot (graph.json from `relate clone SRC DEST --to-snapshot-format json`) tags
// non-JSON values, e.g. {"__type": "vector", "coord": "FLOAT32", "dim": 384, "values": [...]}.
// Plain values pass through; tagged vectors are rebuilt with Cypher's vector().
function splitProps(properties) {
  const plain = {}, vectors = [];
  for (const [k, v] of Object.entries(properties)) {
    if (v && typeof v === "object" && !Array.isArray(v)) {
      if (v.__type !== "vector") throw new Error(`unsupported snapshot value type ${v.__type} in ${k}`);
      if (!LABEL_OK.test(k) || !LABEL_OK.test(v.coord)) throw new Error(`bad vector property ${k}`);
      vectors.push({ key: k, coord: v.coord, dim: v.dim, values: v.values });
    } else plain[k] = v;
  }
  return { plain, vectors };
}

function load(db, snap, batch = 500) {
  // Every node also gets the :N label and its snapshot id as _k, indexed, so relationships find their ends fast.
  run(db, "CREATE INDEX node_key IF NOT EXISTS FOR (n:N) ON (n._k)");
  const groups = new Map();
  for (const n of snap.nodes) {
    if (!n.labels.every((l) => LABEL_OK.test(l))) throw new Error(`bad label ${n.labels}`);
    const { plain, vectors } = splitProps(n.properties);
    const key = n.labels.join(":") + "|" + vectors.map((v) => `${v.key}:${v.coord}`).join(",");
    if (!groups.has(key)) groups.set(key, { labels: n.labels, vectorKeys: vectors.map((v) => [v.key, v.coord]), rows: [] });
    groups.get(key).rows.push({ k: n.id, props: plain, vecs: vectors.map((v) => v.values) });
  }
  for (const { labels, vectorKeys, rows } of groups.values()) {
    const setVectors = vectorKeys.map(([k, coord], i) => `, n.${k} = vector(row.vecs[${i}], size(row.vecs[${i}]), ${coord})`).join("");
    const labelText = labels.length ? ":" + labels.join(":") : "";
    for (let i = 0; i < rows.length; i += batch) {
      run(db, `UNWIND $rows AS row CREATE (n:N${labelText}) SET n = row.props, n._k = row.k${setVectors}`,
          { rows: rows.slice(i, i + batch) });
    }
  }
  const byType = new Map();
  for (const r of snap.relationships) {
    if (!LABEL_OK.test(r.type)) throw new Error(`bad type ${r.type}`);
    if (!byType.has(r.type)) byType.set(r.type, []);
    byType.get(r.type).push({ s: r.start_node, e: r.end_node, props: splitProps(r.properties).plain });
  }
  for (const [type, rows] of byType) {
    for (let i = 0; i < rows.length; i += batch) {
      run(db, `UNWIND $rows AS r MATCH (a:N {_k: r.s}) MATCH (b:N {_k: r.e})
               CREATE (a)-[x:${type}]->(b) SET x = r.props`, { rows: rows.slice(i, i + batch) });
    }
  }
}

const GATE = "r.revealed_at <= $b AND (r.superseded_at IS NULL OR r.superseded_at > $b)";
const results = [];
function check(name, fn) {
  try { results.push(["PASS", name, fn() ?? ""]); }
  catch (e) { results.push(["FAIL", name, String(e.message).split("\n")[0]]); }
}
function assert(cond, msg) { if (!cond) throw new Error(msg); }

const args = process.argv.slice(2);
if (args[0] === "--scale") {
  const n = Number(args[1]);
  const nodes = [], rels = [];
  for (let i = 0; i < n; i++) {
    const isPassage = i < 400;
    nodes.push({ id: i, labels: [isPassage ? "Passage" : "Character"],
      properties: isPassage ? { id: `P${i}`, order: i, text: "x ".repeat(150),
                                embedding: { __type: "vector", coord: "FLOAT32", dim: 384,
                                             values: Array.from({ length: 384 }, () => Math.random() - 0.5) } }
                            : { id: `c${i}`, name: `C${i}`, revealed_at: i % 400 } });
  }
  for (let i = 0; i < 2 * n; i++) {
    rels.push({ id: i, start_node: (i * 7919) % n, end_node: (i * 104729 + 1) % n, type: "RELATED_TO",
                properties: { type: "x", revealed_at: i % 400 } });
  }
  const db = new RelateDb();
  let t = performance.now();
  load(db, { nodes, relationships: rels });
  const loadMs = performance.now() - t;
  t = performance.now();
  const p = run(db, `MATCH p = shortestPath((a:Character {id: 'c401'})-[*..6]-(z:Character {id: 'c900'}))
                     WHERE all(r IN relationships(p) WHERE ${GATE}) RETURN length(p) AS len`, { b: 300 });
  const pathMs = performance.now() - t;
  t = performance.now();
  const q = Array.from({ length: 384 }, () => Math.random() - 0.5);
  run(db, `MATCH (p:Passage) WHERE p.order <= $b
           RETURN p.id AS id, vector.similarity.cosine(p.embedding, vector($q, 384, FLOAT32)) AS s
           ORDER BY s DESC LIMIT 5`, { b: 300, q });
  const vecMs = performance.now() - t;
  console.log(`scale ${n} nodes / ${2 * n} rels: load ${loadMs.toFixed(0)} ms, gated shortestPath ${pathMs.toFixed(0)} ms ` +
              `(len ${p[0]?.len ?? "none"}), gated vector top-5 ${vecMs.toFixed(0)} ms, ` +
              `heap ${(process.memoryUsage().rss / 2 ** 20).toFixed(0)} MB rss`);
  process.exit(0);
}

if (args[0] === "--time") {
  const t0 = performance.now();
  const snap = JSON.parse(readFileSync(args[1], "utf8"));
  const t1 = performance.now();
  const db = new RelateDb();
  load(db, snap);
  const t2 = performance.now();
  const n = run(db, "MATCH (n) RETURN count(n) AS n")[0].n, m = run(db, "MATCH ()-[r]->() RETURN count(r) AS n")[0].n;
  const t3 = performance.now();
  const rels = run(db, `MATCH (a:Entity)-[r:RELATED_TO]-(o:Entity) WHERE a.name CONTAINS 'Stapleton' AND ${GATE}
                        RETURN a.name AS a, r.type AS t, o.name AS o`, { b: 200 });
  const t4 = performance.now();
  console.log(`real snapshot: parse ${(t1 - t0).toFixed(0)} ms, load ${(t2 - t1).toFixed(0)} ms -> ${n} nodes, ${m} rels; ` +
              `gated query ${(t4 - t3).toFixed(0)} ms, ${rels.length} rows; rss ${(process.memoryUsage().rss / 2 ** 20).toFixed(0)} MB`);
  process.exit(0);
}

const snap = JSON.parse(readFileSync(args[0], "utf8"));
const db = new RelateDb();
check("W1. load snapshot into in-memory RelateDb", () => {
  load(db, snap);
  const n = run(db, "MATCH (n) RETURN count(n) AS n")[0].n;
  const m = run(db, "MATCH ()-[r]->() RETURN count(r) AS n")[0].n;
  assert(n === snap.nodes.length && m === snap.relationships.length, `${n}/${m} vs ${snap.nodes.length}/${snap.relationships.length}`);
  return `${n} nodes, ${m} relationships`;
});
check("W2. bookmark gate on relationships", () => {
  const at = (b) => run(db, `MATCH (:Character {id: 'stapleton'})-[r]-(o:Character) WHERE ${GATE}
                             RETURN coalesce(r.type, type(r)) AS rel ORDER BY rel`, { b }).map((x) => x.rel);
  const a200 = at(200), a400 = at(400);
  assert(JSON.stringify(a200) === JSON.stringify(["brother of", "met on the moor"]), JSON.stringify(a200));
  assert(a400.includes("husband of") && a400.includes("ALIAS_OF") && !a400.includes("brother of"), JSON.stringify(a400));
  return `200: ${a200.join(", ")} | 400: ${a400.join(", ")}`;
});
check("W3. gated shortestPath", () => {
  const p = (b) => run(db, `MATCH p = shortestPath((a:Character {id: 'stapleton'})-[*..4]-(z:Character {id: 'sir_charles'}))
                            WHERE all(r IN relationships(p) WHERE ${GATE}) RETURN [n IN nodes(p) | n.id] AS ids`, { b })[0]?.ids;
  const p200 = p(200), p430 = p(430);
  assert(JSON.stringify(p200) === '["stapleton","sir_henry","sir_charles"]', JSON.stringify(p200));
  assert(JSON.stringify(p430) === '["stapleton","sir_charles"]', JSON.stringify(p430));
  return `200: ${p200.join(" - ")} | 430: ${p430.join(" - ")}`;
});
check("W4. gated vector similarity", () => {
  const q = snap.nodes.find((n) => n.properties.order === 390).properties.embedding.values;
  const top = (b) => run(db, `MATCH (p:Passage) WHERE p.order <= $b
      RETURN p.id AS id, vector.similarity.cosine(p.embedding, vector($q, 384, FLOAT32)) AS s ORDER BY s DESC LIMIT 1`,
      { b, q })[0].id;
  assert(top(400) === "P0390" && top(300) !== "P0390", `${top(400)} / ${top(300)}`);
  return "b=400 finds P0390; b=300 excludes it";
});
for (const [status, name, detail] of results) console.log(`${status}  ${name.padEnd(45)} ${detail}`);
process.exit(results.every((r) => r[0] === "PASS") ? 0 : 1);

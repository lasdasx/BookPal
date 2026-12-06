// Load Relate's JSON snapshot of book.rl (graph.json, made by `relate clone book.rl DIR --to-snapshot-format json`)
// into an in-memory RelateDb. From spikes/wasm/check.mjs: every node also gets the :N label and its snapshot id
// as an indexed _k, so relationships find their ends fast; rows go in UNWIND batches.

const NAME_OK = /^[A-Za-z_][A-Za-z0-9_]*$/;

export function execute(db, query, params = null) {
  const res = JSON.parse(db.execute(query, params ? JSON.stringify(params) : null));
  if (res.error) throw new Error(`${res.error}\n  in: ${query.trim().slice(0, 120)}`);
  return res.rows;
}

// Plain values pass through. Vectors are tagged {"__type": "vector", coord, dim, values} in the snapshot and
// are rebuilt with Cypher's vector(), or dropped when `vectors` is false (the viewer has no embedding model).
function splitProps(properties, keepVectors) {
  const plain = {}, vectors = [];
  for (const [k, v] of Object.entries(properties)) {
    if (v && typeof v === "object" && !Array.isArray(v)) {
      if (v.__type !== "vector") throw new Error(`unsupported snapshot value type ${v.__type} in ${k}`);
      if (!NAME_OK.test(k) || !NAME_OK.test(v.coord)) throw new Error(`bad vector property ${k}`);
      if (keepVectors) vectors.push({ key: k, coord: v.coord, values: v.values });
    } else plain[k] = v;
  }
  return { plain, vectors };
}

export function loadSnapshot(db, snap, { vectors = true, batch = 500 } = {}) {
  execute(db, "CREATE INDEX node_key IF NOT EXISTS FOR (n:N) ON (n._k)");
  const groups = new Map();
  for (const n of snap.nodes) {
    if (!n.labels.every((l) => NAME_OK.test(l))) throw new Error(`bad label ${n.labels}`);
    const { plain, vectors: vs } = splitProps(n.properties, vectors);
    const key = n.labels.join(":") + "|" + vs.map((v) => `${v.key}:${v.coord}`).join(",");
    if (!groups.has(key)) groups.set(key, { labels: n.labels, vectorKeys: vs.map((v) => [v.key, v.coord]), rows: [] });
    groups.get(key).rows.push({ k: n.id, props: plain, vecs: vs.map((v) => v.values) });
  }
  for (const { labels, vectorKeys, rows } of groups.values()) {
    const setVectors = vectorKeys
      .map(([k, coord], i) => `, n.${k} = vector(row.vecs[${i}], size(row.vecs[${i}]), ${coord})`).join("");
    const labelText = labels.length ? ":" + labels.join(":") : "";
    for (let i = 0; i < rows.length; i += batch) {
      execute(db, `UNWIND $rows AS row CREATE (n:N${labelText}) SET n = row.props, n._k = row.k${setVectors}`,
        { rows: rows.slice(i, i + batch) });
    }
  }
  const byType = new Map();
  for (const r of snap.relationships) {
    if (!NAME_OK.test(r.type)) throw new Error(`bad relationship type ${r.type}`);
    if (!byType.has(r.type)) byType.set(r.type, []);
    byType.get(r.type).push({ s: r.start_node, e: r.end_node, props: splitProps(r.properties, false).plain });
  }
  for (const [type, rows] of byType) {
    for (let i = 0; i < rows.length; i += batch) {
      execute(db, `UNWIND $rows AS r MATCH (a:N {_k: r.s}) MATCH (b:N {_k: r.e})
                   CREATE (a)-[x:${type}]->(b) SET x = r.props`, { rows: rows.slice(i, i + batch) });
    }
  }
}

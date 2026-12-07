// The book's graph lives in this worker: Relate WASM, an in-memory RelateDb filled from graph.json, and the
// shared queries. The page sends {id, method, args} and gets {id, result} or {id, error}. The embedding model
// for meaning search loads here too, only when asked (warmModel); its progress goes out as {event: "model"}.
import init, { RelateDb } from "@relate/relate-wasm";
import wasmUrl from "@relate/relate-wasm/relate_bg.wasm?url";
import graphUrl from "../../books/hound/graph.json?url";
import queriesText from "../../bookpal/queries.cypher?raw";
import * as ask from "./core/ask.js";
import { Graph } from "./core/graph.js";
import { loadSnapshot } from "./core/load.js";
import { parseQueries } from "./core/queries.js";

let g;
const ready = (async () => {
  const [, snap] = await Promise.all([
    init({ module_or_path: wasmUrl }),
    fetch(graphUrl).then((r) => {
      if (!r.ok) throw new Error(`could not fetch the book's graph: HTTP ${r.status}`);
      return r.json();
    }),
  ]);
  const t = performance.now();
  const db = new RelateDb();
  loadSnapshot(db, snap);
  g = new Graph(db, parseQueries(queriesText));
  return { book: g.book, chapters: g.chapters, lastPassage: g.lastPassage, loadMs: Math.round(performance.now() - t) };
})();

// The model: {status: "idle" | "loading" | "ready" | "failed", progress, message}.
let model = { status: "idle", progress: 0 };
let extractor = null;  // a promise of the loaded model
const embed = () => import("./core/embed.js");  // transformers.js: loaded only for meaning search
const setModel = (m) => {
  model = m;
  self.postMessage({ event: "model", state: model });
};
function warmModel() {
  if (!extractor) {
    setModel({ status: "loading", progress: 0 });
    extractor = embed().then(({ loadModel }) => loadModel((progress) => setModel({ status: "loading", progress }))).then(
      (x) => { setModel({ status: "ready", progress: 1 }); return x; },
      (err) => {
        setModel({ status: "failed", progress: 0, message: String(err.message ?? err) });
        extractor = null;  // the next warmModel tries again
        throw err;
      });
    extractor.catch(() => {});  // warming alone awaits nothing: the failure is in `model`, and searches see it
  }
  return model;
}

// The names on each connection path, as person ids, so the map can light the path up.
function withPathIds(answer, bookmark) {
  const byName = new Map();
  for (const p of g.people(bookmark).values()) byName.set(p.name, p.id);
  return { ...answer, path_ids: answer.paths.map((p) => p.chain.map((n) => byName.get(n))) };
}

const methods = {
  info: () => ready,
  view: ({ bookmark }) => ({ map: ask.characterMap(g, bookmark), reveals: ask.reveals(g, bookmark).reveals }),
  whoIs: ({ bookmark, name, id }) => ask.whoIs(g, bookmark, name, { id }),
  connect: ({ bookmark, a, b, ids }) => withPathIds(ask.connect(g, bookmark, a, b, { ids }), bookmark),
  recap: ({ bookmark, since }) => ask.recap(g, bookmark, since),
  search: ({ bookmark, query }) => ask.keywordSearch(g, bookmark, query),
  warmModel,
  meaningSearch: async ({ bookmark, query, k }) => {
    warmModel();
    const { embedQuery } = await embed();
    const vector = await embedQuery(await extractor, query);
    return ask.search(g, bookmark, query, vector, k);
  },
  passage: ({ bookmark, order }) => ask.passage(g, bookmark, order),
};

self.onmessage = async ({ data: { id, method, args } }) => {
  try {
    await ready;
    self.postMessage({ id, result: await methods[method](args ?? {}) });
  } catch (err) {
    // A SpoilerError carries the late item in its message: send only its name, never its content.
    self.postMessage({ id, error: err.name === "SpoilerError" ? { name: "SpoilerError" }
                                                              : { name: err.name, message: String(err.message) } });
  }
};

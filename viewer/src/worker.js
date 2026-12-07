// The book's graph lives in this worker: Relate WASM, an in-memory RelateDb filled from the book's graph.json
// (served by `bookpal serve` at /books/<slug>/graph.json), and the shared queries. The page first sends "open"
// with the book's slug, then {id, method, args}, and gets {id, result} or {id, error}. The chat's cards and
// the map are drawn from these answers; the chat's own lookups run in `bookpal serve`'s MCP server.
import init, { RelateDb } from "@relate/relate-wasm";
import wasmUrl from "@relate/relate-wasm/relate_bg.wasm?url";
import queriesText from "../../bookpal/queries.cypher?raw";
import * as ask from "./core/ask.js";
import { Graph } from "./core/graph.js";
import { loadSnapshot } from "./core/load.js";
import { parseQueries } from "./core/queries.js";

let g;
let ready = null;

async function open(slug) {
  const [, snap] = await Promise.all([
    init({ module_or_path: wasmUrl }),
    fetch(`/books/${encodeURIComponent(slug)}/graph.json`).then((r) => {
      if (r.status === 404) throw new Error("this book is not in the library, or it is not built yet");
      if (!r.ok) throw new Error(`could not fetch the book's graph: HTTP ${r.status}`);
      return r.json();
    }),
  ]);
  const t = performance.now();
  const db = new RelateDb();
  loadSnapshot(db, snap);
  g = new Graph(db, parseQueries(queriesText));
  return { book: g.book, chapters: g.chapters, lastPassage: g.lastPassage, loadMs: Math.round(performance.now() - t) };
}

// The names on each connection path, as person ids, so the map can light the path up.
function withPathIds(answer, bookmark) {
  const byName = new Map();
  for (const p of g.people(bookmark).values()) byName.set(p.name, p.id);
  return { ...answer, path_ids: answer.paths.map((p) => p.chain.map((n) => byName.get(n))) };
}

const methods = {
  open: ({ slug }) => (ready ??= open(slug)),
  view: ({ bookmark }) => ({ map: ask.characterMap(g, bookmark), reveals: ask.reveals(g, bookmark).reveals }),
  whoIs: ({ bookmark, name, id }) => ask.whoIs(g, bookmark, name, { id }),
  connect: ({ bookmark, a, b, ids }) => withPathIds(ask.connect(g, bookmark, a, b, { ids }), bookmark),
  recap: ({ bookmark, since }) => ask.recap(g, bookmark, since),
  passage: ({ bookmark, order }) => ask.passage(g, bookmark, order),
  locate: ({ line }) => ask.locate(g, line),
};

self.onmessage = async ({ data: { id, method, args } }) => {
  try {
    if (method !== "open") {
      if (!ready) throw new Error("no book is open");
      await ready;
    }
    self.postMessage({ id, result: await methods[method](args ?? {}) });
  } catch (err) {
    // A SpoilerError carries the late item in its message: send only its name, never its content.
    self.postMessage({ id, error: err.name === "SpoilerError" ? { name: "SpoilerError" }
                                                              : { name: err.name, message: String(err.message) } });
  }
};

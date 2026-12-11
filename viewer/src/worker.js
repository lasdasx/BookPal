// The book's graph lives in this worker: Relate WASM, an in-memory RelateDb filled from the book's graph.json
// (served by `bookpal serve` at /books/<slug>/graph.json), and the shared queries. The page first sends "open"
// with the book's slug, then {id, method, args}, and gets {id, result} or {id, error}. The chat's cards, the
// Explore panels and the map are drawn from these answers; the chat's own lookups run in `bookpal serve`'s MCP server.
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

// The meaning-search model: {status: "idle" | "loading" | "ready" | "failed", progress, message}. The page asks for
// it (warmModel) when the Find panel opens: transformers.js and the model are fetched only then.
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

// The people on each connection path, as ids, and what else the map draws for it (facts, places): see pathOverlay.
function withPathIds(answer, bookmark) {
  return { ...answer, ...ask.pathOverlay(g, bookmark, answer) };
}

const methods = {
  open: ({ slug }) => (ready ??= open(slug)),
  view: ({ bookmark }) => ({ map: ask.characterMap(g, bookmark), extras: ask.mapExtras(g, bookmark), reveals: ask.reveals(g, bookmark).reveals }),
  names: ({ bookmark }) => ask.nameIndex(g, bookmark),
  whoIs: ({ bookmark, name, id }) => {
    const answer = ask.whoIs(g, bookmark, name, { id });
    return { ...answer, marks: ask.whoFacts(g, bookmark, answer) };   // the facts the map puts around this person
  },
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

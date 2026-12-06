// Open the committed Hound graph in Node, the way the viewer does in the browser: Relate WASM, an in-memory
// RelateDb filled from books/hound/graph.json, and the shared bookpal/queries.cypher.
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";
import { initSync, RelateDb } from "@relate/relate-wasm";
import { Graph } from "../src/core/graph.js";
import { loadSnapshot } from "../src/core/load.js";
import { parseQueries } from "../src/core/queries.js";

export const ROOT = fileURLToPath(new URL("../../", import.meta.url));
const require = createRequire(import.meta.url);
let initialised = false;

export function openBook(slug = "hound") {
  if (!initialised) {
    initSync({ module: readFileSync(require.resolve("@relate/relate-wasm/relate_bg.wasm")) });
    initialised = true;
  }
  const db = new RelateDb();
  loadSnapshot(db, JSON.parse(readFileSync(`${ROOT}books/${slug}/graph.json`, "utf8")), { vectors: false });
  return new Graph(db, parseQueries(readFileSync(`${ROOT}bookpal/queries.cypher`, "utf8")));
}

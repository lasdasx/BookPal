// The browser's embedding model (src/core/embed.js, run here in Node) makes query vectors close to Python's
// (fastembed, which embedded the passages), and they find the same best passage. The first run downloads the
// model from Hugging Face (34 MB) into transformers.js's cache.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { test } from "node:test";
import * as ask from "../src/core/ask.js";
import { embedQuery, loadModel } from "../src/core/embed.js";
import { openBook, ROOT } from "./book.js";

const py = JSON.parse(execFileSync("uv", ["run", "--quiet", "python", "viewer/test/python_answers.py", "--vectors"],
                                  { cwd: ROOT, encoding: "utf8" }));
const g = openBook();

test("the browser's query vectors match Python's, and find the same passages", async () => {
  const extractor = await loadModel();
  let overlap = 0;
  for (const q of py.searches) {
    const got = await embedQuery(extractor, q), want = py.vectors[q];
    assert.equal(got.length, 384);
    const cos = got.reduce((s, x, i) => s + x * want[i], 0);
    assert.ok(cos > 0.99, `${q}: cosine ${cos}`);
    const ids = (v) => ask.search(g, g.lastPassage, q, v, 5).passages.map((p) => p.cite.passage);
    const a = ids(got), b = ids(want);
    assert.equal(a[0], b[0], `${q}: best passage`);
    overlap += a.filter((x) => b.includes(x)).length;
  }
  // Near-ties at the bottom of the five may swap; on average at least 4.5 of 5 agree.
  assert.ok(overlap / py.searches.length >= 4.5, `top-5 overlap ${overlap / py.searches.length}`);
});

// The viewer's JS port answers exactly as the Python query layer does, over a grid of bookmarks (every chapter
// end and the passages around each reveal) and questions. Python's answers come from test/python_answers.py.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { test } from "node:test";
import * as ask from "../src/core/ask.js";
import { openBook, ROOT } from "./book.js";

const g = openBook();
const py = JSON.parse(execFileSync("uv", ["run", "--quiet", "python", "viewer/test/python_answers.py"],
                                  { cwd: ROOT, encoding: "utf8", maxBuffer: 256 * 2 ** 20 }));

for (const b of py.bookmarks) {
  const want = py.answers[b];
  test(`bookmark ${b}: map and recaps`, () => {
    assert.deepEqual(ask.characterMap(g, b), want.map);
    assert.deepEqual(ask.recap(g, b), want.recap);
    assert.deepEqual(ask.recap(g, b, 1), want.recap_all);
  });
  test(`bookmark ${b}: who-is`, () => {
    for (const n of py.names) assert.deepEqual(ask.whoIs(g, b, n), want.who_is[n], `who-is ${n}`);
  });
  test(`bookmark ${b}: connect`, () => {
    py.pairs.forEach(([x, y], i) => assert.deepEqual(ask.connect(g, b, x, y), want.connect[i], `connect ${x} / ${y}`));
  });
  test(`bookmark ${b}: meaning search`, () => {
    py.searches.forEach((q, i) => {
      const got = ask.search(g, b, q, py.vectors[q], 5), exp = want.search[i];
      // Scores agree to the third decimal; WASM and native Relate may round the last digit differently.
      got.passages.forEach((p, j) => assert.ok(Math.abs(p.score - exp.passages[j]?.score) <= 0.0011, `${q}: score ${j}`));
      const noScores = (a) => ({ ...a, passages: a.passages.map(({ score, ...p }) => p) });
      assert.deepEqual(noScores(got), noScores(exp), `search ${q}`);
    });
  });
}

// The viewer's own answers (keyword search, reveals, passages), which have no Python twin, and the gate checks.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import * as ask from "../src/core/ask.js";
import { checkGate, SpoilerError } from "../src/core/graph.js";
import { openBook, ROOT } from "./book.js";

const g = openBook();

test("the gate check finds a late item anywhere", () => {
  checkGate({ a: [{ revealed_at: 10, superseded_at: null }] }, 10);
  assert.throws(() => checkGate({ a: [{ x: { revealed_at: 11 } }] }, 10), SpoilerError);
  assert.throws(() => checkGate([{ superseded_at: 300 }], 200), SpoilerError);
});

test("keyword search finds only passages the reader has reached", () => {
  for (const c of g.chapters) {
    const b = c.last_passage;
    for (const q of ["Stapleton", "hound moor", "Vandeleur", "Holmes’s", "the"]) {
      for (const p of ask.keywordSearch(g, b, q, 50).passages) assert.ok(p.revealed_at <= b, `${q} at ${b}: ${p.id}`);
    }
  }
  assert.equal(ask.keywordSearch(g, 150, "Vandeleur").passages.length, 0);
  assert.ok(ask.keywordSearch(g, g.lastPassage, "Vandeleur").passages.length > 0);
});

test("meaning search finds only passages the reader has reached, even for a late passage's own vector", () => {
  const snap = JSON.parse(readFileSync(`${ROOT}books/hound/graph.json`, "utf8"));
  const vector = snap.nodes.find((n) => n.properties.id === "P0330").properties.embedding.values;
  assert.equal(ask.search(g, g.lastPassage, "x", vector, 1).passages[0].revealed_at, 330, "finds itself at the end");
  for (const b of [5, 100, 200, 329]) {
    const hits = ask.search(g, b, "x", vector, 10).passages;
    assert.equal(hits.length, Math.min(10, b));
    for (const p of hits) assert.ok(p.revealed_at <= b, `at ${b}: ${p.revealed_at}`);
  }
});

test("keyword search words: lower case, straight apostrophes, small words dropped when there are others", () => {
  assert.deepEqual(ask.searchWords("The Hound of the Baskervilles"), ["hound", "baskervilles"]);
  assert.deepEqual(ask.searchWords("Holmes’s stick"), ["holmes's", "stick"]);
  assert.deepEqual(ask.searchWords("the"), ["the"]);
  assert.deepEqual(ask.searchWords("  ?! "), []);
  assert.equal(ask.keywordSearch(g, 100, "  ?! ").passages.length, 0);
  assert.ok(ask.keywordSearch(g, 60, "holmes's").passages.length > 0, "curly apostrophes in the text match");
});

test("an identity reveal appears exactly at its passage", () => {
  assert.equal(ask.reveals(g, 247).reveals.length, 0);
  const at = ask.reveals(g, 248).reveals;
  assert.equal(at.length, 1);
  assert.equal(at[0].text, "the stranger on the moor turned out to be Sherlock Holmes");
  assert.equal(at[0].person, "sherlock_holmes");
});

test("a passage past the bookmark is not served", () => {
  assert.equal(ask.passage(g, 10, 11).passage, null);
  assert.equal(ask.passage(g, 10, 10).passage.id, "P0010");
});

test("clicking a person (by id) answers as asking their name does", () => {
  for (const b of [52, 199, 248, 341]) {
    for (const p of new Map([...g.people(b).values()].map((p) => [p.id, p])).values()) {
      const byId = ask.whoIs(g, b, p.name, { id: p.id });
      assert.ok(byId.found, `${p.id} at ${b}`);
      for (const m of p.members) assert.equal(ask.whoIs(g, b, p.name, { id: m }).person.id, p.id);
    }
    assert.equal(ask.whoIs(g, 150, "x", { id: "beryl_garcia" }).found, false, "an unrevealed id is no one");
  }
});

test("a place is the chapter and the passage within it", async () => {
  const { placeOf } = await import("../src/core/place.js");
  assert.equal(placeOf(g.chapters, 1).label, "ch 1 · 1/13");
  assert.equal(placeOf(g.chapters, 59).label, "ch 4 · 7/24");
  assert.equal(placeOf(g.chapters, 341).label, "ch 15 · 23/23");
});

test("find my place: the bookmark never runs ahead of the line the reader typed", () => {
  const text = (order) => ask.passage(g, g.lastPassage, order).passage.text.replace(/\s+/g, " ").trim();
  const words = text(145).split(" ");

  // A line from the middle of a passage: the bookmark is the passage before.
  const mid = ask.locate(g, words.slice(20, 30).join(" "));
  assert.equal(mid.status, "found");
  assert.equal(mid.stopped_in, 145);
  assert.equal(mid.bookmark, 144);
  assert.equal(mid.counted, false);
  assert.ok(mid.words_left > ask.READ_TAIL_WORDS);

  // The passage's last words: it counts as read.
  const end = ask.locate(g, words.slice(-8).join(" "));
  assert.equal(end.bookmark, 145);
  assert.equal(end.words_left, 0);

  // Punctuation, case and curly quotes do not matter.
  assert.equal(ask.locate(g, words.slice(20, 30).join(" ").toUpperCase().replace(/[“”,.;!?]/g, "")).stopped_in, 145);

  // A line across two passages puts the reader in the second.
  const across = `${text(144).split(" ").slice(-3).join(" ")} ${text(145).split(" ").slice(0, 3).join(" ")}`;
  assert.equal(ask.locate(g, across).stopped_in, 145);

  assert.equal(ask.locate(g, "said he").status, "too_short");
  assert.equal(ask.locate(g, "the cat sat on the mat today").status, "not_found");
  assert.equal(ask.locate(g, "said Sherlock Holmes").status, "too_short");
  assert.equal(ask.locate(g, "I have no doubt").status, "ambiguous");

  // No answer carries any of the book's text.
  for (const a of [mid, end]) assert.deepEqual(Object.keys(a).sort(), ["bookmark", "command", "counted", "status", "stopped_in", "words_left"]);
});

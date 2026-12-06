// The viewer's own answers (keyword search, reveals, passages), which have no Python twin, and the gate check.
import assert from "node:assert/strict";
import { test } from "node:test";
import * as ask from "../src/core/ask.js";
import { checkGate, SpoilerError } from "../src/core/graph.js";
import { openBook } from "./book.js";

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

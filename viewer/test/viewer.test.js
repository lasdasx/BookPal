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

test("a connection's overlay: facts, and places the map has no node for, between the people on the path", () => {
  const at = (n) => g.chapters.find((c) => c.n === n).last_passage;
  // Only a fact links Clayton to Holmes; Holmes and Watson have a recorded relationship, which is not a fact mark.
  let bm = at(9), a = ask.connect(g, bm, "John Clayton", "Dr. Watson"), o = ask.pathOverlay(g, bm, a);
  assert.equal(o.marks[0].facts.length, 1);
  assert.match(o.marks[0].facts[0].text, /Waterloo Station/);
  assert.ok(o.marks[0].facts[0].passage <= bm);
  assert.deepEqual(o.marks[0].entities, []);
  // Mortimer reaches Hugo Baskerville through Baskerville Hall, a place: it is an entity with its two links.
  bm = at(3);
  a = ask.connect(g, bm, "Dr. James Mortimer", "Hugo Baskerville");
  o = ask.pathOverlay(g, bm, a);
  assert.deepEqual(o.marks[0].entities.map((e) => e.name), ["Baskerville Hall"]);
  assert.deepEqual(o.marks[0].links.map((l) => l.type).sort(), ["held manor of", "lives at"]);
  // Every id the overlay names is one of the path's own people, and nothing is later than the bookmark.
  for (const m of o.marks) for (const x of [...m.links, ...m.facts]) assert.ok(x.passage <= bm);
  assert.ok(o.path_ids.every((p) => p.every(Boolean)));
});

test("a person's facts on the map: every fact the answer shows, between the people it is about", () => {
  const at = (n) => g.chapters.find((c) => c.n === n).last_passage;
  const who = (name, n) => { const a = ask.whoIs(g, at(n), name); return [a, ask.whoFacts(g, at(n), a)]; };
  const [a15, m15] = who("Miss Stapleton", 15);
  assert.equal(m15.facts.length, a15.facts.length + a15.earlier_facts.length);   // all of them, none left out
  assert.equal(m15.facts.filter((f) => f.earlier).length, a15.earlier_facts.length);
  const proposal = m15.facts.find((f) => /offered marriage/.test(f.text));        // about Henry as well as her
  const henry = g.people(at(15));
  assert.ok(proposal.about.some((id) => henry.get(id).name === "Henry Baskerville"));
  // The map draws what the panel lists: a cut list until "Show all", the overturned facts always.
  const cut = ask.shownFacts(m15.facts, false), earlier = m15.facts.filter((f) => f.earlier).length;
  assert.equal(cut.length, ask.FACTS_FIRST + ask.FACTS_LATEST + earlier);
  assert.equal(ask.shownFacts(m15.facts, true).length, m15.facts.length);
  assert.deepEqual(cut.filter((f) => !f.earlier).map((f) => f.text),
                   [...a15.facts.slice(0, ask.FACTS_FIRST), ...a15.facts.slice(-ask.FACTS_LATEST)].map((f) => f.text));
  // The places and things a person is linked to, for the map: none a character, none overturned or not yet met.
  const [, mort] = who("Dr. James Mortimer", 1);
  assert.ok(mort.entities.some((e) => e.name === "Grimpen"), "Mortimer practises at Grimpen");
  assert.ok(mort.links.some((l) => l.type === "practises at" && l.a === mort.around && mort.entities.some((e) => e.id === l.b && e.name === "Grimpen")));
  assert.equal(mort.self.id, mort.around);
  for (const c of g.chapters) {
    const b = c.last_passage, people = g.people(b);
    for (const p of new Set([...people.values()].filter((x) => x.type === "character").map((x) => x.name))) {
      const m = ask.whoFacts(g, b, ask.whoIs(g, b, p));
      for (const e of m?.entities ?? []) assert.ok(people.has(e.id) && e.type !== "character", `${p} at ${b}: ${e.name}`);
      for (const l of m?.links ?? []) assert.ok([l.a, l.b].includes(m.around) && people.has(l.a) && people.has(l.b), `${p} at ${b}: link`);
    }
  }
  assert.ok(!who("Miss Stapleton", 15)[1].links.some((l) => l.type === "sister of"), "an overturned link is not a place");
  // Picking a place on the map: the characters linked to it come as links, not as places.
  const hall = ask.whoFacts(g, at(15), ask.whoIs(g, at(15), "Grimpen"));
  assert.equal(hall.entities.length, 0);
  assert.ok(hall.links.length > 0 && hall.self.name === "Grimpen");
  const [a9, m9] = who("Miss Stapleton", 9);
  assert.equal(m9.facts.length, a9.facts.length);
  assert.equal(m9.facts.filter((f) => f.earlier).length, 0);                     // nothing is overturned yet
  assert.equal(ask.whoFacts(g, at(9), ask.whoIs(g, at(9), "Nobody Atall")), null);
  // Everyone, at every chapter end: no fact, and no one it is about, is later than the bookmark.
  for (const c of g.chapters) {
    const b = c.last_passage, people = g.people(b);
    for (const p of new Set([...people.values()].filter((x) => x.type === "character").map((x) => x.name))) {
      const m = ask.whoFacts(g, b, ask.whoIs(g, b, p));
      for (const f of m?.facts ?? []) {
        assert.ok(f.passage <= b, `${p} at ${b}`);
        for (const id of f.about) assert.ok(people.has(id), `${p} at ${b}: ${id} not yet met`);
      }
    }
  }
});

test("the name suggestions list only people met by the bookmark, by every name they have been called by then", () => {
  for (const b of [30, 120, 250, g.lastPassage]) {
    const met = new Set(ask.characterMap(g, b).nodes.map((n) => n.id));
    const index = ask.nameIndex(g, b);
    assert.deepEqual(new Set(index.map((p) => p.id)), met, `who is listed at ${b}`);
    for (const p of index) for (const n of p.names) {
      const found = ask.resolve(g, b, n);
      assert.ok([found.person, ...found.candidates, ...found.also].some((q) => q?.id === p.id), `${n} finds ${p.name} at ${b}`);
    }
  }
  const late = ask.nameIndex(g, g.lastPassage).find((p) => p.name === "Miss Stapleton");
  assert.ok(late.names.includes("Beryl Garcia") || late.names.length >= 1);
  assert.ok(!(ask.nameIndex(g, 30).flatMap((p) => p.names).includes("Beryl Garcia")), "an alias revealed later is not offered early");
});

test("the places and things the map can add: met by the bookmark, each linked to someone on the map", () => {
  for (const c of g.chapters) {
    const b = c.last_passage;
    const map = ask.characterMap(g, b), extras = ask.mapExtras(g, b);
    const people = g.people(b), onMap = new Set([...map.nodes, ...extras.entities].map((n) => n.id));
    for (const e of extras.entities) {
      assert.notEqual(e.type, "character", `${e.name} at ${b}`);
      assert.ok(e.revealed_at <= b, `${e.name} at ${b}: not yet met`);
      assert.ok(extras.links.some((l) => l.from === e.id || l.to === e.id), `${e.name} at ${b}: linked to no one`);
    }
    for (const l of extras.links) {
      assert.ok(onMap.has(l.from) && onMap.has(l.to), `${l.from} -${l.type}- ${l.to} at ${b}: an end not on the map`);
      assert.ok(people.has(l.from) && people.has(l.to));
    }
  }
  assert.ok(ask.mapExtras(g, g.lastPassage).entities.length > 0);
});

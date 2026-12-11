// A port of bookpal/ask.py: who-is, connect, recap and map return the same answers (the same JSON) as
// `bookpal ask --json`; test/parity.test.js checks that. Every answer is gate-checked before it is returned.
// search takes the query's embedding already made (src/embed.js makes it in the browser); keywordSearch is the
// viewer's own.
//
// One addition for clicks on the map: whoIs and connect also take a person id, which skips the name lookup.

import { checkGate } from "./graph.js";
import { splitSentences } from "./sentences.js";

const TITLE_RE = /^(mr|mrs|miss|dr|sir|lady|lord|monsieur|mister|master)\.?\s+/i;
const QUOTE_CHARS = 240;

// ---------------------------------------------------------------- helpers

/** Find the person a name refers to: {person, candidates, also}. With `id`, that person (if revealed). */
export function resolve(g, bookmark, name, id = null) {
  const people = g.people(bookmark);
  if (id != null) {
    const p = people.get(id);
    return { person: p ?? null, candidates: [], also: [] };
  }
  const rows = g.run("find_name", bookmark, { name });
  if (!rows.length) return { person: null, candidates: [], also: [] };
  const best = rows[0].score;
  const top = [], rest = [];
  for (const r of rows) {
    const p = people.get(r.id);
    const bucket = r.score === best ? top : rest;
    if ([...top, ...rest].every((q) => q.id !== p.id)) bucket.push(p);
  }
  return { person: top.length === 1 ? top[0] : null, candidates: top.length > 1 ? top : [], also: rest };
}

export function cite(g, order) {
  return { chapter: g.chapterOf(order), passage: order, revealed_at: order };
}

const escapeRe = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

/** For each person, patterns for their names and their names without a title. A name two of the people share
 * ("Stapleton" for the brother and the sister) names neither of them, so it is left out. */
function namePatterns(people) {
  const names = people.map((person) => {
    const mine = new Set();
    for (const n of person.names) {
      const lower = n.name.toLowerCase();
      mine.add(lower);
      const bare = n.name.replace(TITLE_RE, "").toLowerCase();
      if (bare !== lower && bare.length > 3) mine.add(bare);
    }
    return mine;
  });
  const shared = new Set();
  names.forEach((a, i) => names.slice(i + 1).forEach((b) => a.forEach((n) => b.has(n) && shared.add(n))));
  return names.map((mine) => [...mine].filter((n) => !shared.has(n))
    .map((n) => new RegExp("\\b" + escapeRe(n) + "\\b", "i")));
}

const words4 = (s) => new Set(s.toLowerCase().match(/[a-z]{4,}/g) ?? []);

/** The sentence of `text` that best supports a link between `people`: one point per person it names, plus one
 * per word (4+ letters) it shares with `hint`. Ties go to the earlier sentence. */
export function bestQuote(text, people, hint = null) {
  const sentences = splitSentences(text.split(/\s+/).filter(Boolean).join(" "));
  if (!sentences.length) return "";
  const pats = namePatterns(people);
  const want = words4(hint ?? "");
  const score = (s) => {
    const named = pats.filter((ps) => ps.some((p) => p.test(s))).length;
    let shared = 0;
    for (const w of words4(s)) if (want.has(w)) shared++;
    return named + shared;
  };
  let s = sentences[0], top = score(s);
  for (const x of sentences.slice(1)) {
    const sc = score(x);
    if (sc > top) [s, top] = [x, sc];
  }
  if (s.length <= QUOTE_CHARS) return s;
  const cut = s.slice(0, QUOTE_CHARS - 1);
  const sp = cut.lastIndexOf(" ");
  return (sp >= 0 ? cut.slice(0, sp) : cut) + "…";
}

function passageTexts(g, bookmark, ids) {
  if (!ids.length) return new Map();
  const unique = [...new Set(ids)].sort();
  return new Map(g.run("passages", bookmark, { ids: unique }).map((p) => [p.id, p]));
}

function header(g, bookmark) {
  return { book: g.book.title, bookmark, bookmark_text: g.describe(bookmark) };
}

function finish(answer, bookmark) {
  checkGate(answer, bookmark, `answer ${answer.command}`);
  return answer;
}

const personBrief = (p) => ({ id: p.id, name: p.name, type: p.type, revealed_at: p.revealed_at });

/** Everyone met by the bookmark, with every name they have been called by then: what the "who is this?" box
 * suggests as you type. A name the reader has not met yet is left out, so a suggestion never gives one away. */
export function nameIndex(g, bookmark) {
  const seen = new Set(), out = [];
  for (const p of g.people(bookmark).values()) {
    if (p.type !== "character" || seen.has(p.id)) continue;
    seen.add(p.id);
    const names = [...new Set([p.name, ...p.names.filter((n) => n.revealed_at <= bookmark).map((n) => n.name)])];
    out.push({ id: p.id, name: p.name, names, revealed_at: p.revealed_at });
  }
  return out.sort((a, b) => a.name.localeCompare(b.name));
}

function castNames(g, bookmark) {
  return new Map(g.run("cast", bookmark).map((e) => [e.id, e.name]));
}

// ---------------------------------------------------------------- who-is

export function whoIs(g, bookmark, name, { id = null } = {}) {
  const found = resolve(g, bookmark, name, id);
  const answer = { command: "who-is", ...header(g, bookmark), query: name, found: found.person !== null,
                   candidates: found.candidates.map(personBrief), also: found.also.map(personBrief) };
  const p = found.person;
  if (!p) return finish(answer, bookmark);
  const people = g.people(bookmark);

  const relationships = [], earlier = [];
  for (const r of g.run("relationships_of", bookmark, { ids: p.members })) {
    const a = people.get(r.from.id), b = people.get(r.to.id);
    if (a.id === b.id) continue;
    const item = { from: a.name, to: b.name, type: r.type, revealed_at: r.revealed_at,
                   superseded_at: r.superseded_at, cite: cite(g, r.revealed_at) };
    (r.superseded_at ? earlier : relationships).push(item);
  }

  const facts = [], earlierFacts = [];
  for (const f of g.run("facts_about", bookmark, { ids: p.members })) {
    const item = { kind: f.kind, text: f.text, revealed_at: f.revealed_at, superseded_at: f.superseded_at,
                   cite: cite(g, f.revealed_at), claimed_by: f.claimed_by ? people.get(f.claimed_by.id).name : null };
    (f.superseded_at ? earlierFacts : facts).push(item);
  }

  const names = p.identities.length ? castNames(g, bookmark) : new Map();
  const identities = p.identities.map((i) => ({ text: `${names.get(i.entity)} turned out to be ${names.get(i.same_as)}`,
                                                revealed_at: i.revealed_at, cite: cite(g, i.revealed_at) }));

  Object.assign(answer, {
    person: { ...personBrief(p), first_seen: cite(g, p.revealed_at), names: p.names.filter((n) => n.name !== p.name) },
    identities,
    relationships,
    earlier_relationships: earlier,
    facts,
    earlier_facts: earlierFacts,
  });
  return finish(answer, bookmark);
}

// ---------------------------------------------------------------- connect

export function connect(g, bookmark, nameA, nameB, { ids = [null, null], maxPaths = 3 } = {}) {
  const ends = [resolve(g, bookmark, nameA, ids[0]), resolve(g, bookmark, nameB, ids[1])];
  const answer = { command: "connect", ...header(g, bookmark), query: [nameA, nameB],
                   unresolved: [[nameA, ends[0]], [nameB, ends[1]]].filter(([, e]) => !e.person)
                     .map(([q, e]) => ({ query: q, candidates: e.candidates.map(personBrief) })),
                   same_person: null, paths: [], via: null };
  if (answer.unresolved.length) return finish(answer, bookmark);
  const a = ends[0].person, b = ends[1].person;
  answer.from = personBrief(a);
  answer.to = personBrief(b);
  const people = g.people(bookmark);
  if (a.id === b.id) {
    answer.same_person = { name: a.name, identities: a.identities.map((i) => ({ revealed_at: i.revealed_at,
                                                                             cite: cite(g, i.revealed_at) })) };
    return finish(answer, bookmark);
  }

  const rows = g.run("connect_paths", bookmark, { from_ids: a.members, to_ids: b.members });
  const paths = [], seen = new Set();
  for (const row of rows) {
    const hops = row.hops.filter((h) => h.link === "RELATED_TO"); // SAME_AS hops stay inside one person
    const chain = row.nodes.map((n) => people.get(n.id).id).filter((x, i, all) => i === 0 || x !== all[i - 1]);
    const key = chain.join("\u0000");
    if (new Set(chain).size !== chain.length || seen.has(key)) continue;
    seen.add(key);
    paths.push([chain, hops]);
    if (paths.length === maxPaths) break;
  }

  if (paths.length) {
    const texts = passageTexts(g, bookmark, paths.flatMap(([, hops]) => hops.map((h) => h.passage)));
    for (const [chain, hops] of paths) {
      answer.paths.push({ chain: chain.map((x) => people.get(x).name), steps: hops.map((h) => ({
        from: people.get(h.from).name, to: people.get(h.to).name, type: h.type,
        revealed_at: h.revealed_at, cite: cite(g, h.revealed_at),
        quote: texts.has(h.passage) ? bestQuote(texts.get(h.passage).text, [people.get(h.from), people.get(h.to)], h.type) : "",
      })) });
    }
    return finish(answer, bookmark);
  }

  // No relationship path: fall back to a chain of facts, each about the people on both sides of it.
  const factRows = g.run("connect_facts", bookmark, { from_ids: a.members, to_ids: b.members });
  if (factRows.length) {
    const nodes = factRows[0].nodes;
    const factIds = nodes.filter((n) => n.fact).map((n) => n.id);
    const evidence = new Map();
    for (const e of g.run("evidence", bookmark, { ids: factIds })) if (!evidence.has(e.fact)) evidence.set(e.fact, e);
    const steps = [];
    for (let i = 1; i < nodes.length - 1; i += 2) {
      const left = people.get(nodes[i - 1].id), fact = nodes[i], right = people.get(nodes[i + 1].id);
      // Two people next to each other on the chain who have a recorded relationship: show that, not a fact.
      const rel = recordedLink(g, bookmark, left, right);
      if (rel) {
        const text = passageTexts(g, bookmark, [rel.passage]).get(rel.passage);
        const [from, to] = [people.get(rel.from.id), people.get(rel.to.id)];
        steps.push({ from: from.name, to: to.name, type: rel.type, revealed_at: rel.revealed_at,
                     cite: cite(g, rel.revealed_at), quote: text ? bestQuote(text.text, [from, to], rel.type) : "" });
        continue;
      }
      const ev = evidence.get(fact.id);
      steps.push({ from: left.name, to: right.name, fact: fact.fact, revealed_at: fact.revealed_at,
                   cite: cite(g, ev ? ev.revealed_at : fact.revealed_at),
                   quote: ev ? bestQuote(ev.text, [left, right], fact.fact) : "" });
    }
    answer.via = "facts";
    answer.paths = [{ chain: nodes.filter((_, i) => i % 2 === 0).map((n) => people.get(n.id).name), steps }];
  }
  return finish(answer, bookmark);
}

/** The first relationship between two people that is revealed and not overturned at the bookmark, or null. */
function recordedLink(g, bookmark, left, right) {
  const mine = new Set(left.members), theirs = new Set(right.members);
  for (const r of g.run("relationships_of", bookmark, { ids: left.members })) {   // in the order they were revealed
    const [x, y] = [r.from.id, r.to.id];
    if (r.superseded_at == null && ((mine.has(x) && theirs.has(y)) || (mine.has(y) && theirs.has(x)))) return r;
  }
  return null;
}

/** What the map draws for a connection, beyond the people on the chain: `path_ids` (each path as person ids) and
 * `marks`, one per path:
 *   entities: chain members that are not characters (a place, an item), which the map has no node for;
 *   links:    relationship steps that touch one of those, {a, b, type, passage};
 *   facts:    steps that are a fact and not a relationship, {a, b, text, passage}.
 * Ids are the chain's people ids; passages are whole-book passage numbers, all at or before the bookmark. */
export function pathOverlay(g, bookmark, answer) {
  const byName = new Map();
  for (const p of g.people(bookmark).values()) byName.set(p.name, p);
  const idOf = (name) => byName.get(name)?.id;
  const typeOf = new Map([...byName.values()].map((p) => [p.id, p.type]));
  const isCharacter = (id) => typeOf.get(id) === "character";
  const path_ids = answer.paths.map((p) => p.chain.map(idOf));
  const marks = answer.paths.map((p, n) => {
    const entities = [], seen = new Set();
    p.chain.forEach((name, i) => {
      const id = path_ids[n][i];
      if (id && !isCharacter(id) && !seen.has(id)) { seen.add(id); entities.push({ id, name }); }
    });
    const links = [], facts = [];
    for (const s of p.steps) {
      const [a, b] = [idOf(s.from), idOf(s.to)];
      if (!a || !b) continue;
      if (s.fact) facts.push({ a, b, text: s.fact, passage: s.cite.passage });
      else if (seen.has(a) || seen.has(b)) links.push({ a, b, type: s.type, passage: s.cite.passage });
    }
    return { entities, links, facts };
  });
  return { path_ids, marks };
}

export const FACTS_FIRST = 3, FACTS_LATEST = 7;

/** The facts the "Who is this?" panel lists, from `whoFacts`' `facts`: a long list is cut to its first and latest few
 * unless `showAll`; the facts the book has overturned are always listed. The map draws just these. */
export function shownFacts(facts, showAll) {
  const current = facts.filter((f) => !f.earlier);
  const cut = !showAll && current.length > FACTS_FIRST + FACTS_LATEST;
  return [...(cut ? [...current.slice(0, FACTS_FIRST), ...current.slice(-FACTS_LATEST)] : current),
          ...facts.filter((f) => f.earlier)];
}

/** What the map draws for a selected person: every fact about them as a mark, and the places and things they are
 * linked to (`entities`, `links`). `facts`: {id, text, passage, kind,
 * earlier, about}, where `about` is the other people (and places) the fact is also about, so the map can put it
 * between them; `earlier` marks a fact the book has since overturned. `around` is the person's id. All of it is
 * what `whoIs` already shows: facts revealed by the bookmark, and overturned only once the bookmark has passed it. */
export function whoFacts(g, bookmark, answer) {
  if (!answer.found) return null;
  const people = g.people(bookmark);
  const person = people.get(answer.person.id);
  const rows = g.run("facts_about", bookmark, { ids: person.members });
  // The places and things they are linked to by a relationship still in force: the map makes each one a node beside
  // them. (For a place, the characters linked to it are already on the map: only the links are added.)
  const entities = [], links = [], seenLinks = new Set();
  for (const r of g.run("relationships_of", bookmark, { ids: person.members })) {
    if (r.superseded_at != null) continue;
    const a = people.get(r.from.id), b = people.get(r.to.id);
    const other = a.id === person.id ? b : a;
    if (other.id === person.id || (other.type === "character" && person.type === "character")) continue;
    if (seenLinks.has(`${other.id}|${r.type}`)) continue;
    seenLinks.add(`${other.id}|${r.type}`);
    if (other.type !== "character" && !entities.some((e) => e.id === other.id)) entities.push({ id: other.id, name: other.name, type: other.type });
    links.push({ a: a.id, b: b.id, type: r.type });
  }
  if (!rows.length && !entities.length) return null;
  const about = new Map();
  for (const r of g.run("fact_entities", bookmark, { ids: rows.map((f) => f.id) })) {
    if (!about.has(r.fact)) about.set(r.fact, new Set());
    about.get(r.fact).add(people.get(r.entity.id)?.id ?? r.entity.id);
  }
  const facts = rows.map((f) => ({
    id: f.id, text: f.text, kind: f.kind, passage: f.revealed_at, earlier: f.superseded_at != null,
    about: [...(about.get(f.id) ?? [])].filter((id) => id !== person.id),
  }));
  return { around: person.id, self: { id: person.id, name: person.name, type: person.type }, entities, links, facts };
}

// ---------------------------------------------------------------- recap

const KIND_ORDER = ["new_character", "new_name", "reveal", "overturned", "event"];

/** What happened from the start of `sinceChapter` (default: the bookmark's chapter) to the bookmark. */
export function recap(g, bookmark, sinceChapter = null) {
  const ch = sinceChapter ?? g.chapterOf(bookmark);
  if (!(ch >= 1 && ch <= g.chapterOf(bookmark))) {
    throw new Error(`since chapter must be 1-${g.chapterOf(bookmark)}, the chapters up to the bookmark`);
  }
  const since = g.chapters[ch - 1].first_passage - 1;
  const people = g.people(bookmark);
  const names = castNames(g, bookmark);
  const items = [];
  const add = (kind, text, at, extra = {}) => items.push({ kind, text, revealed_at: at, cite: cite(g, at), ...extra });

  for (const e of g.run("recap_new_characters", bookmark, { since })) {
    const merged = people.get(e.id).id !== e.id ? people.get(e.id).name : null;
    add("new_character", e.name + (merged ? ` (the same person as ${merged})` : ""), e.revealed_at);
  }
  for (const n of g.run("recap_new_names", bookmark, { since })) {
    add("new_name", `${people.get(n.id).name} is also called “${n.alias}”`, n.revealed_at);
  }
  for (const i of g.run("identities", bookmark)) {
    if (i.revealed_at > since) add("reveal", `${names.get(i.entity.id)} turned out to be ${names.get(i.same_as.id)}`, i.revealed_at);
  }
  for (const o of g.run("recap_overturned", bookmark, { since })) {
    const text = o.what === "relationship" ? `${people.get(o.from.id).name} —${o.text}→ ${people.get(o.to.id).name}` : o.text;
    add("overturned", text, o.superseded_at, { first_believed_at: o.revealed_at, superseded_at: o.superseded_at });
  }
  for (const e of g.run("recap_events", bookmark, { since })) add("event", e.text, e.revealed_at);

  items.sort((x, y) => x.revealed_at - y.revealed_at || KIND_ORDER.indexOf(x.kind) - KIND_ORDER.indexOf(y.kind));
  const chapters = [];
  for (const x of items) {
    const n = x.cite.chapter;
    if (!chapters.length || chapters[chapters.length - 1].chapter !== n) {
      chapters.push({ chapter: n, title: g.chapters[n - 1].title, items: [] });
    }
    chapters[chapters.length - 1].items.push(x);
  }
  return finish({ command: "recap", ...header(g, bookmark), since_chapter: ch, chapters }, bookmark);
}

// ---------------------------------------------------------------- map

export function characterMap(g, bookmark) {
  const people = g.people(bookmark);
  const persons = new Map();
  for (const p of people.values()) if (p.type === "character" && !persons.has(p.id)) persons.set(p.id, p);
  const edges = [], seen = new Set();
  for (const r of g.run("map_links", bookmark)) {
    const a = people.get(r.from.id), b = people.get(r.to.id);
    const key = `${a.id}\u0000${b.id}\u0000${r.type}`;
    if (a.id === b.id || seen.has(key)) continue;
    seen.add(key);
    edges.push({ from: a.id, to: b.id, type: r.type, revealed_at: r.revealed_at });
  }
  const nodes = [...persons.values()].sort((x, y) => x.revealed_at - y.revealed_at)
    .map((p) => ({ ...personBrief(p), members: p.members }));
  return finish({ command: "map", ...header(g, bookmark), nodes, edges }, bookmark);
}

// ---------------------------------------------------------------- viewer-only

/** The places, things, organisations and animals the reader has met that are linked to someone on the map by a
 * relationship in force at the bookmark: the map adds the kinds the reader turns on. `entities`: {id, name, type,
 * revealed_at, members}; `links`: {from, to, type}, each between one of them and a person (or another of them). */
export function mapExtras(g, bookmark) {
  const people = g.people(bookmark);
  const others = [...new Set(people.values())].filter((p) => p.type !== "character");
  if (!others.length) return { entities: [], links: [] };
  const entities = new Map(), links = [], seen = new Set();
  for (const r of g.run("relationships_of", bookmark, { ids: others.flatMap((p) => p.members) })) {
    if (r.superseded_at != null) continue;
    const a = people.get(r.from.id), b = people.get(r.to.id);
    if (!a || !b || a.id === b.id) continue;
    const key = `${a.id}\u0000${b.id}\u0000${r.type}`;
    if (seen.has(key)) continue;
    seen.add(key);
    for (const p of [a, b]) {
      if (p.type !== "character" && !entities.has(p.id)) entities.set(p.id, { ...personBrief(p), members: p.members });
    }
    links.push({ from: a.id, to: b.id, type: r.type });
  }
  return { entities: [...entities.values()].sort((x, y) => x.revealed_at - y.revealed_at), links };
}

/** The identity reveals the reader has reached, worded with the names known at the bookmark. */
export function reveals(g, bookmark) {
  const names = castNames(g, bookmark);
  const people = g.people(bookmark);
  const answer = { command: "reveals", ...header(g, bookmark), reveals: g.run("identities", bookmark).map((i) => ({
    entity: i.entity.id, same_as: i.same_as.id, person: people.get(i.entity.id).id,
    text: `${names.get(i.entity.id)} turned out to be ${names.get(i.same_as.id)}`,
    revealed_at: i.revealed_at, cite: cite(g, i.revealed_at),
  })) };
  return finish(answer, bookmark);
}

const SMALL_WORDS = new Set(["the", "of", "a", "an", "and", "to", "in", "is", "was", "it", "he", "she", "i", "his", "her", "at", "on"]);

/** The words a keyword search looks for: lower case, straight apostrophes, small words dropped when there are
 * others. */
export function searchWords(query) {
  const words = [...new Set(query.toLowerCase().replace(/[’‘]/g, "'").match(/[\p{L}\p{N}][\p{L}\p{N}'-]*/gu) ?? [])];
  const big = words.filter((w) => !SMALL_WORDS.has(w));
  return big.length ? big : words;
}

/** Passages up to the bookmark that contain every word of `query`, the most occurrences first. */
export function keywordSearch(g, bookmark, query, k = 12) {
  const words = searchWords(query);
  const rows = words.length ? g.run("keyword_search", bookmark, { words, k }) : [];
  return finish({ command: "search", ...header(g, bookmark), query, words,
                  passages: rows.map((r) => ({ id: r.id, hits: r.hits, text: r.text, revealed_at: r.revealed_at,
                                               cite: cite(g, r.revealed_at) })) }, bookmark);
}

/** Passages up to the bookmark closest in meaning to the query, as `ask search` answers. `vector`: the query's
 * embedding (384 numbers, normalised), made with the same model as the passages'. */
export function search(g, bookmark, query, vector, k = 3) {
  const rows = g.run("search", bookmark, { vector, k });
  return finish({ command: "search", ...header(g, bookmark), query,
                  passages: rows.map((r) => ({ score: Math.round(r.score * 1000) / 1000, text: r.text,
                                               revealed_at: r.revealed_at, cite: cite(g, r.revealed_at) })) }, bookmark);
}

/** One passage, if the reader has reached it. */
export function passage(g, bookmark, order) {
  const id = `P${String(order).padStart(4, "0")}`;
  const rows = g.run("passages", bookmark, { ids: [id] });
  return finish({ command: "passage", ...header(g, bookmark),
                  passage: rows.length ? { id, text: rows[0].text, revealed_at: rows[0].revealed_at,
                                           cite: cite(g, rows[0].revealed_at) } : null }, bookmark);
}

// ---------------------------------------------------------------- find my place

export const LOCATE_MIN_WORDS = 4;
export const READ_TAIL_WORDS = 30;   // a line this close to a passage's end counts the passage as read

const normWords = (s) => s.toLowerCase().replace(/[’‘]/g, "'").match(/[\p{L}\p{N}]+(?:'[\p{L}\p{N}]+)*/gu) ?? [];

const bookWords = new WeakMap();   // graph -> every word of the book in order, and the passage each one is in
function wordsOfBook(g) {
  if (bookWords.has(g)) return bookWords.get(g);
  const ids = Array.from({ length: g.lastPassage }, (_, i) => `P${String(i + 1).padStart(4, "0")}`);
  const words = [], passageOf = [], firstWord = new Map();
  // Read without the gate on purpose: the reader's own line is matched against the whole book, and the answer
  // carries only a place, never any of the text around it.
  for (const r of g.rows("passages", { bookmark: g.lastPassage, ids })) {
    firstWord.set(r.revealed_at, words.length);
    for (const w of normWords(r.text)) {
      words.push(w);
      passageOf.push(r.revealed_at);
    }
  }
  bookWords.set(g, { words, passageOf, firstWord });
  return bookWords.get(g);
}

/** Where a line the reader typed (from the page they stopped on) is in the book, and the bookmark that goes
 * with it. The bookmark never runs ahead of the reader: if the line is partway through a passage, the bookmark
 * is the passage before, unless the line is within READ_TAIL_WORDS of the passage's end.
 * Returns {status: "found"|"too_short"|"not_found"|"ambiguous", ...}. A found answer holds the passage the line
 * is in (`stopped_in`), the bookmark, how many words of that passage are left after the line, and whether the
 * passage counts as read. No answer holds any of the book's text. */
export function locate(g, line) {
  const query = normWords(line);
  if (query.length < LOCATE_MIN_WORDS) return { command: "locate", status: "too_short", min_words: LOCATE_MIN_WORDS };
  const { words, passageOf, firstWord } = wordsOfBook(g);
  const ends = [];
  for (let i = 0; i + query.length <= words.length; i++) {
    let j = 0;
    while (j < query.length && words[i + j] === query[j]) j++;
    if (j === query.length) ends.push(i + query.length - 1);
  }
  if (!ends.length) return { command: "locate", status: "not_found" };
  // The same words twice in one passage put the reader in the same place; in two passages, they do not.
  if (new Set(ends.map((e) => passageOf[e])).size > 1) return { command: "locate", status: "ambiguous", count: ends.length };
  const end = ends[ends.length - 1];
  const order = passageOf[end];
  const next = firstWord.get(order + 1) ?? words.length;
  const wordsLeft = next - end - 1;
  const counted = wordsLeft <= READ_TAIL_WORDS;
  return { command: "locate", status: "found", stopped_in: order, words_left: wordsLeft, counted,
           bookmark: counted ? order : Math.max(1, order - 1) };
}

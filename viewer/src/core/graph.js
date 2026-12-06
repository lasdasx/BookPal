// A port of bookpal/query.py: runs the shared queries at a bookmark, checks every row a second time, and
// merges nodes joined by revealed SAME_AS links into one person. Keep the two in step: test/parity.test.js
// compares this code's answers with Python's at every chapter end.

const GATED_KEYS = new Set(["revealed_at", "superseded_at"]);

export class SpoilerError extends Error {
  constructor(message) {
    super(message);
    this.name = "SpoilerError";
  }
}

/** Throw SpoilerError if any revealed_at or superseded_at anywhere in `value` is past the bookmark. */
export function checkGate(value, bookmark, where = "result") {
  if (Array.isArray(value)) {
    for (const v of value) checkGate(v, bookmark, where);
  } else if (value && typeof value === "object") {
    for (const [k, v] of Object.entries(value)) {
      if (GATED_KEYS.has(k) && Number.isInteger(v) && v > bookmark) {
        throw new SpoilerError(`${where}: ${k}=${v} is past the bookmark ${bookmark}`);
      }
      checkGate(v, bookmark, where);
    }
  }
}

export class Graph {
  /** `db`: a RelateDb holding the book's graph; `queries`: parseQueries(queries.cypher). */
  constructor(db, queries) {
    this.db = db;
    this.queries = queries;
    this.book = this.rows("book", { bookmark: 0 })[0];
    this.chapters = this.rows("chapters", { bookmark: 0 });
    this.lastPassage = this.chapters[this.chapters.length - 1].last_passage;
    this._people = new Map();
  }

  rows(name, params) {
    const query = this.queries[name];
    if (!query) throw new Error(`no query named ${name} in queries.cypher`);
    const res = JSON.parse(this.db.execute(query, JSON.stringify(params)));
    if (res.error) throw new Error(`query ${name}: ${res.error}`);
    return res.rows;
  }

  /** Run the named query at the bookmark, and check the rows. */
  run(name, bookmark, params = {}) {
    const rows = this.rows(name, { bookmark, ...params });
    checkGate(rows, bookmark, `query ${name}`);
    return rows;
  }

  // ------------------------------------------------------------ bookmark

  /** The passage order for "the end of chapter N" or "passage N". */
  bookmark({ chapter, passage } = {}) {
    if ((chapter == null) === (passage == null)) throw new Error("give either a chapter or a passage");
    if (chapter != null) {
      const c = this.chapters.find((c) => c.n === chapter);
      if (!c) throw new Error(`chapter must be 1-${this.chapters.length}`);
      return c.last_passage;
    }
    if (!(passage >= 1 && passage <= this.lastPassage)) throw new Error(`passage must be 1-${this.lastPassage}`);
    return passage;
  }

  chapterOf(order) {
    const c = this.chapters.find((c) => c.first_passage <= order && order <= c.last_passage);
    if (!c) throw new Error(`no chapter holds passage ${order}`);
    return c.n;
  }

  describe(bookmark) {
    const ch = this.chapterOf(bookmark);
    const where = bookmark === this.chapters[ch - 1].last_passage ? `end of chapter ${ch}` : `chapter ${ch}, passage ${bookmark}`;
    return `${where} (passage ${bookmark} of ${this.lastPassage})`;
  }

  // ------------------------------------------------------------ people

  /** Every revealed entity id -> the person it belongs to at the bookmark: {id, name, type, revealed_at,
   * members, names, identities}. Merged members share one person, named after the member met first. */
  people(bookmark) {
    if (this._people.has(bookmark)) return this._people.get(bookmark);
    const cast = new Map(this.run("cast", bookmark).map((e) => [e.id, e]));
    const identities = this.run("identities", bookmark).map((i) => ({ ...i, entity: i.entity.id, same_as: i.same_as.id }));

    const parent = new Map([...cast.keys()].map((id) => [id, id]));
    const root = (x) => {
      while (parent.get(x) !== x) {
        parent.set(x, parent.get(parent.get(x)));
        x = parent.get(x);
      }
      return x;
    };
    for (const i of identities) parent.set(root(i.entity), root(i.same_as));
    const groups = new Map();
    for (const id of cast.keys()) {
      const r = root(id);
      if (!groups.has(r)) groups.set(r, []);
      groups.get(r).push(id);
    }

    const people = new Map();
    for (const members of groups.values()) {
      members.sort((a, b) => cast.get(a).revealed_at - cast.get(b).revealed_at || (a < b ? -1 : a > b ? 1 : 0));
      const main = cast.get(members[0]);
      const links = identities.filter((i) => members.includes(i.entity));
      // A merged member's names are known as this person's only from the reveal that links it to the main
      // member: along a chain of links, the latest reveal on the earliest-completed route.
      const joinedAt = new Map([[main.id, 0]]);
      let changed = true;
      while (changed) {
        changed = false;
        for (const i of links) {
          for (const [a, b] of [[i.entity, i.same_as], [i.same_as, i.entity]]) {
            if (joinedAt.has(b)) {
              const at = Math.max(joinedAt.get(b), i.revealed_at);
              if (at < (joinedAt.has(a) ? joinedAt.get(a) : Infinity)) {
                joinedAt.set(a, at);
                changed = true;
              }
            }
          }
        }
      }
      const names = [], seen = new Set();
      for (const m of members) {
        const e = cast.get(m);
        for (const n of [{ name: e.name, revealed_at: e.revealed_at }, ...e.aliases]) {
          if (!seen.has(n.name.toLowerCase())) {
            seen.add(n.name.toLowerCase());
            names.push({ name: n.name, revealed_at: Math.max(n.revealed_at, joinedAt.get(m) ?? 0) });
          }
        }
      }
      const person = { id: main.id, name: main.name, type: main.type, revealed_at: main.revealed_at,
                       members, names, identities: links };
      for (const m of members) people.set(m, person);
    }
    this._people.set(bookmark, people);
    return people;
  }
}

import { useEffect, useState } from "react";
import { call, listen } from "../../client.js";
import { searchWords } from "../../core/ask.js";
import { MODEL_MB } from "../../core/model.js";
import { splitSentences } from "../../core/sentences.js";
import { useAsk } from "../../useAsk.js";
import { Cite, Held } from "../common.jsx";

const AROUND = 140;
const MEANING_K = 5;
const MEANING_CHARS = 300;

/** One box, two searches: passages closest in meaning (the embedding model, loaded when this panel opens) and
 * passages with the exact words. A passage found by both is listed once, under meaning. */
export default function Search({ bookmark, onPassage }) {
  const [typed, setTyped] = useState("");
  const [query, setQuery] = useState("");
  useEffect(() => {
    const t = setTimeout(() => setQuery(typed.trim()), 250);
    return () => clearTimeout(t);
  }, [typed]);
  const model = useModel();
  const args = query ? { bookmark, query } : null;
  const meaning = useAsk("meaningSearch", args && { ...args, k: MEANING_K });
  const exact = useAsk("search", args);
  const m = query ? meaning.data : null;
  const a = query ? exact.data : null;
  const words = searchWords(query);
  const shown = new Set(m?.passages.map((p) => p.cite.passage));
  const more = a?.passages.filter((p) => !shown.has(p.cite.passage)) ?? [];

  return (
    <div className="search">
      <label htmlFor="search-q">Search what you’ve read</label>
      <input id="search-q" type="search" value={typed} onChange={(e) => setTyped(e.target.value)}
             placeholder="a man with a black beard, the missing boot…" />
      {!query && <p className="note">Say it in your own words: you get the passages closest in meaning, then any
        with your exact words. Only passages up to your bookmark are searched.</p>}

      {query && <>
        <h3>Closest in meaning</h3>
        {model.status === "loading" && !m && <p className="note">
          Getting meaning search ready: {Math.round(model.progress * MODEL_MB)} of {MODEL_MB} MB, the first time only…</p>}
        {meaning.error && (meaning.error.name === "SpoilerError"
          ? <Held error={meaning.error} />
          : <p className="note">Meaning search could not load its model ({meaning.error.message}). Exact words still work.</p>)}
        <ul className="hits">
          {m?.passages.map((p) => (
            <li key={p.cite.passage}>
              <p className="snippet"><Snippet text={p.text} words={words} best /></p>
              <Cite cite={p.cite} onPassage={onPassage} />
            </li>
          ))}
        </ul>

        {/* No passage with every word of a whole question is no news: say so only for a word or two. */}
        {(exact.error || a?.passages.length || (a && a.words.length <= 2)) && <>
          <h3>With the exact words</h3>
          {exact.error && <Held error={exact.error} />}
          {a && <p className="note">{exactNote(a, more)}</p>}
          <ul className="hits">
            {more.map((p) => (
              <li key={p.cite.passage}>
                <p className="snippet"><Snippet text={p.text} words={a.words} /></p>
                <Cite cite={p.cite} onPassage={onPassage} />
              </li>
            ))}
          </ul>
        </>}
      </>}
    </div>
  );
}

/** The embedding model's state, from the worker; asking for it starts the download. */
function useModel() {
  const [state, setState] = useState({ status: "idle", progress: 0 });
  useEffect(() => {
    const stop = listen("model", setState);
    call("warmModel").then(setState, () => {});
    return stop;
  }, []);
  return state;
}

function exactNote(a, more) {
  const n = a.passages.length, w = quoted(a.words);
  if (!n) return <>No passage up to your bookmark has {w || "that"}.</>;
  const also = n - more.length;
  const head = n === 12 ? <>The 12 passages that mention {w} most</>
    : <>{n === 1 ? "1 passage mentions" : `${n} passages mention`} {w}</>;
  if (!more.length) return <>{head}; {n === 1 ? "it is" : "all are"} listed above.</>;
  return <>{head}, most mentions first{also ? `; ${also} listed above ${also === 1 ? "is" : "are"} left out` : ""}.</>;
}

const quoted = (words) => words.map((w) => `“${w}”`).join(" and ");
const norm = (s) => s.toLowerCase().replace(/[’‘]/g, "'");
const escapeRe = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

// Question words and other small words, not worth marking in a passage found by meaning.
const PLAIN = new Set(["who", "whom", "what", "when", "where", "why", "how", "which", "with", "without", "did", "does",
  "do", "about", "that", "this", "these", "those", "from", "for", "by", "are", "were", "be", "been", "has", "have", "had",
  "not", "but", "or", "as", "him", "them", "they", "their", "there", "any", "some", "all", "one", "into", "out", "up",
  "after", "before", "said", "say", "says", "tell", "told", "happened", "happen", "book", "chapter",
  "sir", "mr", "mrs", "miss", "dr", "lady", "lord"]);

/** Spans of the text to mark. Exact words: every occurrence, inside words too, as the search matched them.
 * Meaning: the query's words that carry meaning, as whole words (plus -s, -es, 's). */
function spans(low, words, best) {
  const out = [];
  if (!best) {
    for (const w of words) for (let i = low.indexOf(w); i >= 0; i = low.indexOf(w, i + w.length)) out.push([i, i + w.length]);
  } else {
    const keep = words.filter((w) => w.length > 2 && !PLAIN.has(w));
    if (keep.length) {
      const re = new RegExp(`(?<![\\p{L}\\p{N}])(?:${keep.map(escapeRe).join("|")})(?:'s|es|s)?(?![\\p{L}\\p{N}])`, "gu");
      for (const m of low.matchAll(re)) out.push([m.index, m.index + m[0].length]);
    }
  }
  return out.sort((x, y) => x[0] - y[0]);
}

/** Where to start showing a passage: the first match, or with `best`, the sentence with the most different
 * words matched (the start of the passage when none is). */
function focus(flat, words, best) {
  if (!best) return Math.min(...spans(norm(flat), words, false).map(([s]) => s));
  let at = 0, most = 0, pos = 0;
  for (const s of splitSentences(flat)) {
    const i = flat.indexOf(s, pos);
    pos = i + s.length;
    const low = norm(s);
    const n = new Set(spans(low, words, true).map(([a, b]) => low.slice(a, b).replace(/('s|es|s)$/, ""))).size;
    if (n > most) [at, most] = [i, n];
  }
  return at;
}

/** A piece of the passage around its focus, with the matches marked. */
function Snippet({ text, words, best = false }) {
  const flat = text.replace(/\s+/g, " ").trim();
  const first = focus(flat, words, best);
  let start = best ? first : Math.max(0, first - AROUND);
  let end = Math.min(flat.length, start + (best ? MEANING_CHARS : AROUND * 3));
  // Whole words only at the cut ends.
  if (start > 0 && !best) start = Math.min(first, flat.indexOf(" ", start) + 1 || first);
  if (end < flat.length) end = flat.lastIndexOf(" ", end) > first ? flat.lastIndexOf(" ", end) : end;
  const piece = flat.slice(start, end);
  const out = [];
  let at = 0;
  for (const [s, e] of spans(norm(piece), words, best)) {
    if (s < at) continue;
    out.push(piece.slice(at, s), <mark key={s}>{piece.slice(s, e)}</mark>);
    at = e;
  }
  out.push(piece.slice(at));
  return <>{start > 0 && "…"}{out}{end < flat.length && "…"}</>;
}

import { useEffect, useState } from "react";
import { useAsk } from "../useAsk.js";
import { Cite, Held } from "./common.jsx";

const AROUND = 140;

export default function Search({ bookmark, onPassage }) {
  const [typed, setTyped] = useState("");
  const [query, setQuery] = useState("");
  useEffect(() => {
    const t = setTimeout(() => setQuery(typed.trim()), 250);
    return () => clearTimeout(t);
  }, [typed]);
  const answer = useAsk("search", query ? { bookmark, query } : null);
  const a = query ? answer.data : null;

  return (
    <div className="search">
      <label htmlFor="search-q">Find words in what you’ve read</label>
      <input id="search-q" type="search" value={typed} onChange={(e) => setTyped(e.target.value)} placeholder="hound, moor, boot…" />
      {answer.error && <Held error={answer.error} />}
      {a && (a.passages.length
        ? <p className="note">{a.passages.length === 12
            ? <>The 12 passages up to your bookmark that mention {quoted(a.words)} most.</>
            : <>{a.passages.length === 1 ? "1 passage" : `${a.passages.length} passages`} up to your bookmark {a.passages.length === 1 ? "mentions" : "mention"} {quoted(a.words)}, most mentions first.</>}</p>
        : <p className="note">No passage up to your bookmark has {quoted(a.words) || "that"}.</p>)}
      <ul className="hits">
        {a?.passages.map((p) => (
          <li key={p.id}>
            <p className="snippet"><Snippet text={p.text} words={a.words} /></p>
            <Cite cite={p.cite} onPassage={onPassage} />
          </li>
        ))}
      </ul>
    </div>
  );
}

const quoted = (words) => words.map((w) => `“${w}”`).join(" and ");

/** The text around the first match, with every match marked. */
function Snippet({ text, words }) {
  const flat = text.replace(/\s+/g, " ");
  const norm = flat.toLowerCase().replace(/[’‘]/g, "'");
  const first = Math.min(...words.map((w) => norm.indexOf(w)).filter((i) => i >= 0));
  const start = Math.max(0, first - AROUND), end = Math.min(flat.length, first + AROUND * 2);
  const piece = flat.slice(start, end), pnorm = norm.slice(start, end);
  const marks = [];
  for (const w of words) for (let i = pnorm.indexOf(w); i >= 0; i = pnorm.indexOf(w, i + w.length)) marks.push([i, i + w.length]);
  marks.sort((x, y) => x[0] - y[0]);
  const out = [];
  let at = 0;
  for (const [s, e] of marks) {
    if (s < at) continue;
    out.push(piece.slice(at, s), <mark key={s}>{piece.slice(s, e)}</mark>);
    at = e;
  }
  out.push(piece.slice(at));
  return <>{start > 0 && "…"}{out}{end < flat.length && "…"}</>;
}

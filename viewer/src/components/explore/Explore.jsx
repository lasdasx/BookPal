import { useContext, useEffect, useState } from "react";
import { useAsk } from "../../useAsk.js";
import { Paths } from "../Connect.jsx";
import RecapCard from "../Recap.jsx";
import { shownFacts } from "../../core/ask.js";
import { Answer } from "../WhoIs.jsx";
import { Chapters, Held } from "../common.jsx";
import Search from "./Search.jsx";

export const EXPLORE_TABS = [
  { id: "who", label: "Who is this?" },
  { id: "connect", label: "Connections" },
  { id: "recap", label: "Recap" },
  { id: "search", label: "Find" },
];

/** The book without a model: the same Relate queries as the chat's cards, asked directly. Everything here is
 * answered in the browser from the graph, limited to the bookmark. */
export default function Explore({ bookmark, people, tab, onTab, selected, onSelect, pair, onPair, onPath, onPassage }) {
  return (
    <>
      <nav className="tabs sub" role="tablist">
        {EXPLORE_TABS.map((t) => (
          <button key={t.id} role="tab" aria-selected={tab === t.id} className={tab === t.id ? "tab on" : "tab"}
                  onClick={() => onTab(t.id)}>{t.label}</button>
        ))}
      </nav>
      <div className="panel-body" role="tabpanel">
        {tab === "who" && <WhoIs bookmark={bookmark} selected={selected} onSelect={onSelect} onPath={onPath} onPassage={onPassage} />}
        {tab === "connect" && <Connect bookmark={bookmark} people={people} pair={pair} onPair={onPair} onPath={onPath}
                                       onPassage={onPassage} />}
        {tab === "recap" && <Recap bookmark={bookmark} onPassage={onPassage} />}
        {tab === "search" && <Search bookmark={bookmark} onPassage={onPassage} />}
      </div>
    </>
  );
}

function WhoIs({ bookmark, selected, onSelect, onPath, onPassage }) {
  const [typed, setTyped] = useState("");
  const [showAll, setShowAll] = useState(false);
  useEffect(() => setShowAll(false), [selected]);
  const answer = useAsk("whoIs", selected ? { bookmark, name: selected.name, id: selected.id } : null);
  const index = useAsk("names", { bookmark }).data ?? [];
  const [open, setOpen] = useState(false);
  const suggestions = suggest(index, typed);
  const choose = (p) => { setTyped(""); setOpen(false); onSelect({ name: p.name, id: p.id }); };
  // The map draws the facts this panel lists (all of them once "Show all" is clicked), while the person is shown here.
  useEffect(() => {
    const m = answer.data?.marks;
    onPath([], m ? { ...m, facts: shownFacts(m.facts, showAll) } : null);
  }, [answer.data, showAll]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <div className="who">
      <form className="ask" onSubmit={(e) => {
        e.preventDefault();
        if (suggestions.length === 1) choose(suggestions[0]);         // one person fits: no need to guess
        else if (typed.trim()) { setOpen(false); onSelect({ name: typed.trim(), id: null }); }
      }}>
        <label htmlFor="who-name">Ask about a name you’ve come across</label>
        <div className="ask-row">
          <input id="who-name" value={typed} autoComplete="off" onChange={(e) => { setTyped(e.target.value); setOpen(true); }}
                 onFocus={() => setOpen(true)} onKeyDown={(e) => e.key === "Escape" && setOpen(false)}
                 placeholder="Miss Stapleton, Barrymore…" aria-controls="who-suggestions" aria-expanded={open && suggestions.length > 0} />
          <button type="submit">Ask</button>
        </div>
        {open && suggestions.length > 0 && (
          <ul className="suggest" id="who-suggestions" role="listbox">
            {suggestions.map((p) => (
              <li key={p.id} role="option" aria-selected="false">
                <button type="button" onClick={() => choose(p)}>
                  {p.name}{p.matched && <span className="also"> also called “{p.matched}”</span>}
                </button>
              </li>
            ))}
          </ul>
        )}
      </form>
      {!selected && <p className="note">Click someone on the map, or type a name above.</p>}
      {answer.error && <Held error={answer.error} />}
      {answer.data && <Answer a={answer.data} byId={selected?.id != null} showAll={showAll} setShowAll={setShowAll}
                              onSelect={onSelect} onPassage={onPassage} />}
    </div>
  );
}

/** The people met so far whose name, or any name they go by, contains what was typed; those whose name starts with
 * it come first. When it is another name that matched, that name is shown. */
function suggest(index, typed) {
  const q = typed.trim().toLowerCase();
  if (!q) return [];
  const hits = [];
  for (const p of index) {
    const words = (n) => n.toLowerCase().split(/[\s.,'’-]+/);
    const hit = p.names.find((n) => n.toLowerCase().includes(q));
    if (!hit) continue;
    const starts = p.names.some((n) => n.toLowerCase().startsWith(q) || words(n).some((w) => w.startsWith(q)));
    hits.push({ ...p, matched: hit === p.name ? null : hit, rank: starts ? 0 : 1 });
  }
  return hits.sort((a, b) => a.rank - b.rank || a.name.localeCompare(b.name)).slice(0, 6);
}

function Connect({ bookmark, people, pair, onPair, onPath, onPassage }) {
  const [a, b] = pair;
  const answer = useAsk("connect", a && b ? { bookmark, a: a.name, b: b.name, ids: [a.id, b.id] } : null);
  const data = a && b ? answer.data : null;
  const [active, setActive] = useState(0);
  useEffect(() => setActive(0), [a?.id, b?.id]);
  const shown = data?.path_ids?.[active] ? active : 0;
  useEffect(() => onPath(data?.path_ids?.length ? [data.path_ids[shown]] : [], data?.marks?.[shown]), [data, shown]); // eslint-disable-line react-hooks/exhaustive-deps
  const known = new Set(people.map((p) => p.id));

  const pick = (i, label) => (
    <label className="pick">
      <span>{label}</span>
      <select value={pair[i] && known.has(pair[i].id) ? pair[i].id : ""}
              onChange={(e) => {
                const p = people.find((x) => x.id === e.target.value);
                const next = [...pair];
                next[i] = p ? { id: p.id, name: p.name } : null;
                onPair(next);
              }}>
        <option value="">Choose someone…</option>
        {people.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
      </select>
    </label>
  );

  return (
    <div className="connect">
      <div className="picks">
        {pick(0, "From")}
        <button className="swap" onClick={() => onPair([b, a])} aria-label="Swap the two people" disabled={!a && !b}>⇄</button>
        {pick(1, "To")}
      </div>
      {!(a && b) && <p className="note">Choose two people here or click them on the map. Each step of the answer quotes the passage it comes from.</p>}
      {answer.error && <Held error={answer.error} />}
      {data && <Paths a={data} active={shown} onActive={setActive} onPassage={onPassage} />}
    </div>
  );
}

function Recap({ bookmark, onPassage }) {
  const chapters = useContext(Chapters);
  const chapter = (chapters.find((c) => c.first_passage <= bookmark && bookmark <= c.last_passage) ?? chapters[0]).n;
  const [since, setSince] = useState(chapter);
  useEffect(() => setSince(chapter), [chapter]); // a new chapter starts a new recap, as `bookpal ask recap` does
  const from = Math.min(since, chapter);
  return (
    <div className="recap-panel">
      <label className="pick">
        <span>Recap from the start of</span>
        <select value={from} onChange={(e) => setSince(Number(e.target.value))}>
          {chapters.filter((c) => c.n <= chapter).map((c) => <option key={c.n} value={c.n}>chapter {c.n}, {c.title}</option>)}
        </select>
      </label>
      <RecapCard bookmark={bookmark} since={from} onPassage={onPassage} />
    </div>
  );
}

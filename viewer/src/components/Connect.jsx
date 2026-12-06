import { useEffect, useState } from "react";
import { useAsk } from "../useAsk.js";
import { Cite, Held } from "./common.jsx";

export default function Connect({ bookmark, people, pair, onPair, onPath, onPassage }) {
  const [a, b] = pair;
  const answer = useAsk("connect", a && b ? { bookmark, a: a.name, b: b.name, ids: [a.id, b.id] } : null);
  const data = a && b ? answer.data : null;
  const [active, setActive] = useState(0);
  useEffect(() => setActive(0), [a?.id, b?.id]);
  const shown = data?.path_ids?.[active] ? active : 0;
  useEffect(() => onPath(data?.path_ids?.length ? [data.path_ids[shown]] : []), [data, shown]); // eslint-disable-line react-hooks/exhaustive-deps
  const known = new Set(people.map((p) => p.id));

  const chooser = (i, label) => (
    <label className="chooser">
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
      <div className="choosers">
        {chooser(0, "From")}
        <button className="swap" onClick={() => onPair([b, a])} aria-label="Swap the two people" disabled={!a && !b}>⇄</button>
        {chooser(1, "To")}
      </div>
      {!(a && b) && <p className="note">Choose two people here or click them on the map. Each step of the answer quotes the passage it comes from.</p>}
      {answer.error && <Held error={answer.error} />}
      {data && <Paths a={data} active={shown} onActive={setActive} onPassage={onPassage} />}
    </div>
  );
}

function Paths({ a, active, onActive, onPassage }) {
  if (a.unresolved.length) return <p className="note">One of these people hasn’t appeared yet at your bookmark.</p>;
  if (a.same_person) {
    const s = a.same_person;
    return (
      <p className="identity"><span className="reveal-mark" aria-hidden="true" />
        These are the same person: {s.name}.{" "}
        {s.identities.map((i) => <Cite key={i.revealed_at} cite={i.cite} onPassage={onPassage} verified />)}
      </p>
    );
  }
  if (!a.paths.length) return <p className="note">The book hasn’t connected {a.from.name} and {a.to.name} so far.</p>;
  return (
    <div className="paths">
      {a.via === "facts" && <p className="note">No relationship between them is recorded yet, but what the book says links them:</p>}
      {a.paths.length > 1 && <p className="note">{a.paths.length} ways, the shortest first. Click one to show it on the map.</p>}
      {a.paths.map((path, n) => (
        <section key={n} className={n === active ? "path on" : "path"}>
          <h3><button className="path-pick" onClick={() => onActive(n)} aria-pressed={n === active}>{path.chain.join(" → ")}</button></h3>
          <ol className="steps">
            {path.steps.map((s, i) => (
              <li key={i}>
                <p className="step">{a.via === "facts" ? <><b>{s.from}</b> and <b>{s.to}</b>: {s.fact}</>
                  : <><b>{s.from}</b> <span className="rel-type">{s.type}</span> <b>{s.to}</b></>}</p>
                {s.quote && <blockquote>{unquote(s.quote)}</blockquote>}
                <Cite cite={s.cite} onPassage={onPassage} verified />
              </li>
            ))}
          </ol>
        </section>
      ))}
    </div>
  );
}

/** The quote without the book's own outer quotation marks: the blockquote adds its own. */
const unquote = (q) => q.replace(/^[“"]+/, "").replace(/[”"]+$/, "");

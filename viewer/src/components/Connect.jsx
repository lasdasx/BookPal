import { useEffect, useState } from "react";
import { useAsk } from "../useAsk.js";
import { Cite, Held } from "./common.jsx";

/** How two people are connected, a quote per step: a card in the chat. The path shown lights up on the map. */
export default function ConnectCard({ bookmark, ids, names, onPath, onPassage }) {
  const answer = useAsk("connect", { bookmark, a: names[0], b: names[1], ids });
  const data = answer.data;
  const [active, setActive] = useState(0);
  const shown = data?.path_ids?.[active] ? active : 0;
  useEffect(() => {
    if (data?.path_ids?.length) onPath([data.path_ids[shown]], data.marks?.[shown]);
  }, [data, shown]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <div className="connect">
      {answer.error && <Held error={answer.error} />}
      {data && <Paths a={data} active={shown} onActive={setActive} onPassage={onPassage} />}
    </div>
  );
}

export function Paths({ a, active, onActive, onPassage }) {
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
                <p className="step">{s.fact ? <><b>{s.from}</b> and <b>{s.to}</b>: {s.fact}</>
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

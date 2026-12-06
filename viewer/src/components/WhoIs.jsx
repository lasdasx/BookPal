import { useEffect, useState } from "react";
import { useAsk } from "../useAsk.js";
import { Cite, Held } from "./common.jsx";

const FIRST = 3, LATEST = 7;

export default function WhoIs({ bookmark, selected, onSelect, onPassage }) {
  const [typed, setTyped] = useState("");
  const [showAll, setShowAll] = useState(false);
  useEffect(() => setShowAll(false), [selected]);
  const answer = useAsk("whoIs", selected ? { bookmark, name: selected.name, id: selected.id } : null);

  return (
    <div className="who">
      <form className="ask" onSubmit={(e) => { e.preventDefault(); if (typed.trim()) onSelect({ name: typed.trim(), id: null }); }}>
        <label htmlFor="who-name">Ask about a name you’ve come across</label>
        <div className="ask-row">
          <input id="who-name" value={typed} onChange={(e) => setTyped(e.target.value)} placeholder="Miss Stapleton, the butler…" />
          <button type="submit">Ask</button>
        </div>
      </form>
      {!selected && <p className="note">Click someone on the map, or type a name above.</p>}
      {answer.error && <Held error={answer.error} />}
      {answer.data && <Answer a={answer.data} byId={selected?.id != null} showAll={showAll} setShowAll={setShowAll}
                              onSelect={onSelect} onPassage={onPassage} />}
    </div>
  );
}

function Answer({ a, byId, showAll, setShowAll, onSelect, onPassage }) {
  if (!a.found) {
    if (a.candidates.length) {
      return (
        <div>
          <p>“{a.query}” could be several people so far:</p>
          <ul className="choices">
            {a.candidates.map((c) => <li key={c.id}><button className="link" onClick={() => onSelect({ id: c.id, name: c.name })}>{c.name}</button></li>)}
          </ul>
        </div>
      );
    }
    return <p className="note">{byId ? "This person hasn’t appeared yet at your bookmark." : `No one called “${a.query}” so far.`}</p>;
  }
  const p = a.person;
  const facts = a.facts;
  const long = !showAll && facts.length > FIRST + LATEST;
  return (
    <article className="person">
      <h2>{p.name}</h2>
      <p className="meta">First met in chapter {p.first_seen.chapter}. <Cite cite={p.first_seen} onPassage={onPassage} /></p>
      {p.names.length > 0 && <p>Also called {p.names.map((n) => `“${n.name}”`).join(", ")}.</p>}
      {a.also.length > 0 && (
        <p className="note">Other people that name could mean:{" "}
          {a.also.map((x, i) => <span key={x.id}>{i > 0 && ", "}<button className="link" onClick={() => onSelect({ id: x.id, name: x.name })}>{x.name}</button></span>)}
        </p>
      )}
      {a.identities.map((i) => (
        <p key={i.revealed_at + i.text} className="identity"><span className="reveal-mark" aria-hidden="true" />{cap(i.text)}. <Cite cite={i.cite} onPassage={onPassage} /></p>
      ))}

      {a.relationships.length > 0 && (
        <section>
          <h3>Relationships</h3>
          <ul className="rels">
            {a.relationships.map((r, i) => (
              <li key={i}><Rel r={r} /> <Cite cite={r.cite} onPassage={onPassage} /></li>
            ))}
          </ul>
        </section>
      )}

      {facts.length > 0 && (
        <section>
          <h3>What the book has said</h3>
          <ul className="facts">
            {(long ? facts.slice(0, FIRST) : facts).map((f, i) => <Fact key={i} f={f} onPassage={onPassage} />)}
            {long && <li className="more"><button className="link" onClick={() => setShowAll(true)}>Show all {facts.length}</button></li>}
            {long && facts.slice(-LATEST).map((f, i) => <Fact key={`l${i}`} f={f} onPassage={onPassage} />)}
          </ul>
        </section>
      )}

      {(a.earlier_relationships.length > 0 || a.earlier_facts.length > 0) && (
        <section>
          <h3>Believed earlier, later overturned</h3>
          <ul className="facts earlier">
            {a.earlier_relationships.map((r, i) => (
              <li key={`r${i}`}><s><Rel r={r} /></s> <Cite cite={r.cite} onPassage={onPassage} /> <span className="note">overturned at ¶{r.superseded_at}</span></li>
            ))}
            {a.earlier_facts.map((f, i) => <Fact key={`f${i}`} f={f} onPassage={onPassage} struck />)}
          </ul>
        </section>
      )}
    </article>
  );
}

function Rel({ r }) {
  return <><b>{r.from}</b> <span className="rel-type">{r.type}</span> <b>{r.to}</b></>;
}

function Fact({ f, onPassage, struck = false }) {
  const text = struck ? <s>{f.text}</s> : f.text;
  return (
    <li className={`fact ${f.kind}`}>
      {f.kind === "claim" && <span className="claimant">{f.claimed_by ? `${f.claimed_by} claims` : "A claim"}: </span>}
      {text} <Cite cite={f.cite} onPassage={onPassage} />
      {struck && <span className="note"> overturned at ¶{f.superseded_at}</span>}
    </li>
  );
}

const cap = (s) => s.charAt(0).toUpperCase() + s.slice(1);

import { useEffect, useState } from "react";
import { useAsk } from "../useAsk.js";
import { Cite, Held } from "./common.jsx";

const LABELS = { new_character: "New", new_name: "New name", reveal: "Revealed", overturned: "No longer true", event: null };

export default function Recap({ bookmark, chapters, chapter, onPassage }) {
  const [since, setSince] = useState(chapter);
  useEffect(() => setSince(chapter), [chapter]); // a new chapter starts a new recap, as `bookpal ask recap` does
  const answer = useAsk("recap", { bookmark, since: Math.min(since, chapter) });

  return (
    <div className="recap">
      <label className="chooser">
        <span>Recap from the start of</span>
        <select value={Math.min(since, chapter)} onChange={(e) => setSince(Number(e.target.value))}>
          {chapters.filter((c) => c.n <= chapter).map((c) => <option key={c.n} value={c.n}>chapter {c.n}, {c.title}</option>)}
        </select>
      </label>
      {answer.error && <Held error={answer.error} />}
      {answer.data && !answer.data.chapters.length && <p className="note">Nothing recorded in this stretch yet.</p>}
      {answer.data?.chapters.map((c) => (
        <section key={c.chapter}>
          <h3>Chapter {c.chapter}: {c.title}</h3>
          <ul className="recap-items">
            {c.items.map((x, i) => (
              <li key={i} className={x.kind}>
                {LABELS[x.kind] && <span className="kind">{LABELS[x.kind]}: </span>}
                {x.text} <Cite cite={x.cite} onPassage={onPassage} />
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  );
}

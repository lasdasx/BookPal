import { useAsk } from "../useAsk.js";
import { Cite, Held } from "./common.jsx";

const LABELS = { new_character: "New", new_name: "New name", reveal: "Revealed", overturned: "No longer true", event: null };

/** What happened from the start of chapter `since` to the bookmark: a card in the chat. */
export default function RecapCard({ bookmark, since, onPassage }) {
  const answer = useAsk("recap", { bookmark, since });

  return (
    <div className="recap">
      {answer.error && <Held error={answer.error} />}
      {answer.data && !answer.data.chapters.length && <p className="note">Nothing recorded in this stretch yet.</p>}
      {answer.data?.chapters.map((c) => (
        <section key={c.chapter}>
          <h3>Chapter {c.chapter}: {c.title}</h3>
          <ul className="recap-items">
            {c.items.map((x, i) => (
              <li key={i} className={x.kind}>
                {LABELS[x.kind] && <span className="kind">{LABELS[x.kind]}: </span>}
                {x.text} <Cite cite={x.cite} onPassage={onPassage} fact={x.text} />
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  );
}

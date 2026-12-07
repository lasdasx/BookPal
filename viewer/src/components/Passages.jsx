import { useAsk } from "../useAsk.js";
import { Cite, Held } from "./common.jsx";

const SNIPPET = 260;

/** The passages a search or a read turned up: a card in the chat, each passage opening in full. */
export default function PassagesCard({ bookmark, orders, onPassage }) {
  return (
    <ul className="hits">
      {orders.map((order) => <Passage key={order} bookmark={bookmark} order={order} onPassage={onPassage} />)}
    </ul>
  );
}

function Passage({ bookmark, order, onPassage }) {
  const answer = useAsk("passage", { bookmark, order });
  const p = answer.data?.passage;
  if (answer.error) return <li><Held error={answer.error} /></li>;
  if (!p) return null;
  const text = p.text.replace(/\s+/g, " ").trim();
  return (
    <li>
      <p className="snippet">{text.length <= SNIPPET ? text : text.slice(0, SNIPPET).replace(/\s+\S*$/, "") + "…"}</p>
      <Cite cite={p.cite} onPassage={onPassage} />
    </li>
  );
}

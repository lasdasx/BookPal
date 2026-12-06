export function sentenceCase(s) {
  return s ? s.charAt(0).toUpperCase() + s.slice(1) : s;
}

/** Where something is in the book, as a button that opens the passage. */
export function Cite({ cite, onPassage, verified = false }) {
  return (
    <button className="cite" onClick={() => onPassage(cite.passage)}
            title={`Open passage ${cite.passage}${verified ? ", which is before your bookmark" : ""}`}>
      ch {cite.chapter}, ¶{cite.passage}{verified && <span className="tick"> ✓ before your bookmark</span>}
    </button>
  );
}

export function Held({ error }) {
  if (error?.name === "SpoilerError") {
    return <p className="note">This answer was held back: it would have shown something past your bookmark.</p>;
  }
  return <p className="note">Something went wrong: {error?.message}</p>;
}

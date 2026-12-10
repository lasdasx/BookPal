import { createContext, useCallback, useContext } from "react";
import { placeOf } from "../core/place.js";

export function sentenceCase(s) {
  return s ? s.charAt(0).toUpperCase() + s.slice(1) : s;
}

/** The book's chapters, so any component can name a place as "ch 4 · 7/24". */
export const Chapters = createContext([]);

/** A function from a passage order to its place: {chapter, k, of, label}. */
export function usePlace() {
  const chapters = useContext(Chapters);
  return useCallback((order) => placeOf(chapters, order), [chapters]);
}

/** Where something is in the book, as a button that opens the passage. */
export function Cite({ cite, onPassage, verified = false, fact = null }) {
  const place = usePlace()(cite.passage);
  return (
    <button className="cite" onClick={() => onPassage(cite.passage, fact)}
            title={`Open chapter ${place.chapter}, passage ${place.k} of ${place.of}${verified ? ", which is before your bookmark" : ""}`}>
      {place.label}{verified && <span className="tick"> ✓ before your bookmark</span>}
    </button>
  );
}

export function Held({ error }) {
  if (error?.name === "SpoilerError") {
    return <p className="note">This answer was held back: it would have shown something past your bookmark.</p>;
  }
  return <p className="note">Something went wrong: {error?.message}</p>;
}

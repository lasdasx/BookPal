import { useEffect, useRef } from "react";
import { useAsk } from "../useAsk.js";
import { Held, usePlace } from "./common.jsx";

/** One passage of the book, if the reader has reached it. At the bookmark, "Read on" opens the next passage and
 * moves the bookmark to it: the reader is reading it now. */
export default function PassageReader({ bookmark, lastPassage, order, fact = null, onClose, onOpen, onReadOn }) {
  const place = usePlace()(order);
  const answer = useAsk("passage", { bookmark, order });
  const box = useRef(null);
  useEffect(() => {
    box.current?.focus();
    const onKey = (e) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  const p = answer.data?.passage;

  return (
    <div className="overlay" onClick={onClose}>
      <div className="reader" role="dialog" aria-modal="true" aria-label={`Passage ${place.label}`} tabIndex={-1} ref={box}
           onClick={(e) => e.stopPropagation()}>
        <button className="dismiss" onClick={onClose} aria-label="Close">×</button>
        {answer.error && <Held error={answer.error} />}
        {answer.data && !p && <p className="note">That passage is past your bookmark.</p>}
        {p && (
          <>
            {fact && <p className="reader-fact"><b>The fact this passage supports</b>{fact}</p>}
            <p className="reader-where">
              Chapter {place.chapter}, <em>{place.title}</em>. Passage {place.k} of {place.of}
              {order === bookmark ? ", where your bookmark is." : ", before your bookmark ✓"}
            </p>
            <div className="reader-text">{p.text.split(/\n\s*\n/).map((para, i) => <p key={i}>{para}</p>)}</div>
            <div className="reader-nav">
              <button onClick={() => onOpen(order - 1)} disabled={order <= 1}>Previous passage</button>
              {order < bookmark
                ? <button onClick={() => onOpen(order + 1)}>Next passage</button>
                : <button className="read-on" onClick={() => onReadOn(order + 1)} disabled={order >= lastPassage}
                          title="Opens the next passage and moves your bookmark to it">Read on, and move my bookmark ›</button>}
            </div>
          </>
        )}
      </div>
    </div>
  );
}

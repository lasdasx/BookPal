import { useEffect, useRef } from "react";
import { useAsk } from "../useAsk.js";
import { Held } from "./common.jsx";

/** One passage of the book, if the reader has reached it. */
export default function PassageReader({ bookmark, order, chapters, onClose, onOpen }) {
  const answer = useAsk("passage", { bookmark, order });
  const box = useRef(null);
  useEffect(() => {
    box.current?.focus();
    const onKey = (e) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  const p = answer.data?.passage;
  const chapter = p && chapters[p.cite.chapter - 1];

  return (
    <div className="overlay" onClick={onClose}>
      <div className="reader" role="dialog" aria-modal="true" aria-label={`Passage ${order}`} tabIndex={-1} ref={box}
           onClick={(e) => e.stopPropagation()}>
        <button className="dismiss" onClick={onClose} aria-label="Close">×</button>
        {answer.error && <Held error={answer.error} />}
        {answer.data && !p && <p className="note">That passage is past your bookmark.</p>}
        {p && (
          <>
            <p className="reader-where">Chapter {chapter.n}, {chapter.title}. Passage {order - chapter.first_passage + 1} of {chapter.last_passage - chapter.first_passage + 1}, before your bookmark ✓</p>
            <div className="reader-text">{p.text.split(/\n\s*\n/).map((para, i) => <p key={i}>{para}</p>)}</div>
            <div className="reader-nav">
              <button onClick={() => onOpen(order - 1)} disabled={order <= 1}>Previous passage</button>
              <button onClick={() => onOpen(order + 1)} disabled={order >= bookmark}>Next passage</button>
            </div>
          </>
        )}
      </div>
    </div>
  );
}

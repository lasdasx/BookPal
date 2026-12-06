import { useRef } from "react";

/** The book as a strip of chapters, each as wide as its number of passages. What the reader has read is solid;
 * what lies ahead is fog, with no chapter titles, so the strip itself gives nothing away. */
export default function BookmarkStrip({ chapters, lastPassage, bookmark, onChange, reveals }) {
  const strip = useRef(null);
  const clamp = (n) => Math.max(1, Math.min(lastPassage, n));
  const chapterOf = (order) => chapters.find((c) => c.first_passage <= order && order <= c.last_passage);
  const here = chapterOf(bookmark);

  const fromPointer = (e) => {
    const box = strip.current.getBoundingClientRect();
    onChange(clamp(Math.ceil(((e.clientX - box.left) / box.width) * lastPassage)));
  };
  const prevChapterEnd = () => {
    const before = chapters.filter((c) => c.last_passage < bookmark);
    return before.length ? before[before.length - 1].last_passage : 1;
  };
  const nextChapterEnd = () => (chapters.find((c) => c.last_passage > bookmark) ?? here).last_passage;

  const onKey = (e) => {
    const moves = {
      ArrowLeft: bookmark - 1, ArrowDown: bookmark - 1, ArrowRight: bookmark + 1, ArrowUp: bookmark + 1,
      PageDown: prevChapterEnd(), PageUp: nextChapterEnd(), Home: 1, End: lastPassage,
    };
    if (e.key in moves) {
      e.preventDefault();
      onChange(clamp(moves[e.key]));
    }
  };
  const pct = (order) => `${(order / lastPassage) * 100}%`;

  return (
    <div className="strip-wrap">
      <div className="strip-controls">
        <button onClick={() => onChange(prevChapterEnd())} disabled={bookmark === 1}>Previous chapter</button>
        <button onClick={() => onChange(clamp(bookmark - 1))} disabled={bookmark === 1}
                aria-label="Back one passage">‹</button>
        <button onClick={() => onChange(clamp(bookmark + 1))} disabled={bookmark === lastPassage}
                aria-label="Forward one passage">›</button>
        <button onClick={() => onChange(nextChapterEnd())} disabled={bookmark === lastPassage}>Next chapter</button>
      </div>
      <div className="strip" ref={strip} role="slider" tabIndex={0} aria-label="Bookmark"
           aria-valuemin={1} aria-valuemax={lastPassage} aria-valuenow={bookmark}
           aria-valuetext={`Chapter ${here.n}, passage ${bookmark} of ${lastPassage}`}
           onKeyDown={onKey}
           onPointerDown={(e) => { strip.current.setPointerCapture(e.pointerId); fromPointer(e); }}
           onPointerMove={(e) => strip.current.hasPointerCapture(e.pointerId) && fromPointer(e)}>
        {chapters.map((c) => {
          const size = c.last_passage - c.first_passage + 1;
          const read = Math.max(0, Math.min(size, bookmark - c.first_passage + 1));
          const ahead = read === 0;
          return (
            <div key={c.n} className={ahead ? "chapter ahead" : "chapter"} style={{ flexGrow: size }}
                 title={ahead ? `Chapter ${c.n}` : `Chapter ${c.n}: ${c.title}`}>
              <div className="read" style={{ width: `${(read / size) * 100}%` }} />
              <span className="num">{c.n}</span>
            </div>
          );
        })}
        {reveals.map((r) => (
          <span key={r.entity} className="strip-reveal" style={{ left: pct(r.revealed_at - 0.5) }}
                title={`Chapter ${r.cite.chapter}: ${r.text}`} />
        ))}
        <span className="ribbon" style={{ left: pct(bookmark) }} aria-hidden="true" />
      </div>
    </div>
  );
}

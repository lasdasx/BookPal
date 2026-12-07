import { useEffect, useRef, useState } from "react";
import { call } from "../client.js";
import { closingWords } from "../core/place.js";
import { splitSentences } from "../core/sentences.js";
import { useAsk } from "../useAsk.js";
import { usePlace } from "./common.jsx";

/** Under the strip: where the bookmark is, the last words the reader has read (to check against their own
 * page), and a box to find their place from a line of the book. */
export default function WhereAmI({ bookmark, onBookmark, onPassage }) {
  const place = usePlace();
  const here = place(bookmark);
  const end = here.k === here.of;
  const answer = useAsk("passage", { bookmark, order: bookmark });
  const text = answer.data?.passage?.text;
  const [finding, setFinding] = useState(false);
  const [result, setResult] = useState(null);   // the last find: {line, found} and the bookmark it set

  // A find's message is about the bookmark it set; once the bookmark moves on, it is out of date.
  useEffect(() => { if (result && result.set !== bookmark) setResult(null); }, [bookmark]); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div className="where-box">
      <p className="where">
        {end ? <>You’ve finished chapter {here.chapter}, <em>{here.title}</em>.</>
          : <>You’re in chapter {here.chapter}, <em>{here.title}</em>, and have read {here.k} of its {here.of} passages.</>}
        {" "}Everything below comes from the book up to here.
      </p>
      {text && (
        <p className="read-to">
          You’ve read up to: <button className="last-words" onClick={() => onPassage(bookmark)}
                                     title="Open this passage">{closingWords(text, splitSentences(text.replace(/\s+/g, " ")))}</button>
          {!finding && <> <button className="link" onClick={() => setFinding(true)}>Not where you are?</button></>}
        </p>
      )}
      {finding && <FindPlace onFound={(r) => { setResult(r); setFinding(false); onBookmark(r.set); }} onClose={() => { setFinding(false); setResult(null); }} />}
      {result && <Found r={result} place={place} />}
    </div>
  );
}

function FindPlace({ onFound, onClose }) {
  const [line, setLine] = useState("");
  const [note, setNote] = useState(null);
  const [busy, setBusy] = useState(false);
  const input = useRef(null);
  useEffect(() => input.current?.focus(), []);

  const submit = async (e) => {
    e.preventDefault();
    setBusy(true);
    setNote(null);
    try {
      const a = await call("locate", { line });
      if (a.status === "found") onFound({ ...a, set: a.bookmark });
      else setNote(a.status === "too_short" ? `Type at least ${a.min_words} words, copied from your page.`
        : a.status === "ambiguous" ? "Those words come up in more than one place. Add a few more from the same sentence."
          : "Couldn’t find those words. Copy a line exactly as it is on your page.");
    } catch (err) {
      setNote(`Something went wrong: ${err.message}`);
    } finally {
      setBusy(false);
    }
  };

  return (
    <form className="find-place" onSubmit={submit}>
      <label htmlFor="find-line">Type a line from where you stopped reading:</label>
      <div className="find-row">
        <input id="find-line" ref={input} value={line} onChange={(e) => setLine(e.target.value)}
               onKeyDown={(e) => e.key === "Escape" && onClose()} placeholder="a few words from your page" autoComplete="off" />
        <button type="submit" disabled={busy || !line.trim()}>Find my place</button>
        <button type="button" className="link" onClick={onClose}>Close</button>
      </div>
      {note && <p className="note">{note}</p>}
    </form>
  );
}

function Found({ r, place }) {
  const at = place(r.stopped_in);
  if (r.counted) {
    return <p className="find-result" role="status">Found it near the end of {at.label}. Your bookmark is set there.</p>;
  }
  if (r.bookmark === r.stopped_in) {
    return <p className="find-result" role="status">That line is in the book’s first passage, as early as the bookmark goes.</p>;
  }
  const set = place(r.bookmark);
  const before = set.chapter === at.chapter ? `${set.k}/${set.of}` : set.label;
  return (
    <p className="find-result" role="status">
      That line is partway through {at.label}, so your bookmark is set just before it, at {before}: nothing from
      the rest of that passage gets through. It has about {Math.round(r.words_left / 10) * 10 || r.words_left} words
      to go; when you finish it, move the bookmark on one.
    </p>
  );
}

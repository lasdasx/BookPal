import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import BookmarkStrip from "./components/BookmarkStrip.jsx";
import CharacterMap from "./components/CharacterMap.jsx";
import Chat from "./components/Chat.jsx";
import Library from "./components/Library.jsx";
import PassageReader from "./components/PassageReader.jsx";
import WhereAmI from "./components/WhereAmI.jsx";
import { Chapters, sentenceCase } from "./components/common.jsx";
import { BOOK } from "./client.js";
import { useAsk } from "./useAsk.js";

const STORE = `bookpal.${BOOK}.bookmark`;

export default function App() {
  return BOOK ? <Book /> : <Library />;
}

function Book() {
  const info = useAsk("open", { slug: BOOK });
  if (info.error) return <Splash>The book could not be opened: {info.error.message}. <a href="./">Back to your books</a></Splash>;
  if (!info.data) return <Splash>Opening the book…</Splash>;
  return <Reader info={info.data} />;
}

function Splash({ children }) {
  return <main className="splash"><p className="wordmark">BookPal</p><p>{children}</p></main>;
}

function Reader({ info }) {
  const { book, chapters, lastPassage } = info;
  const [bookmark, setBookmark] = useState(() => {
    const saved = Number(localStorage.getItem(STORE));
    return saved >= 1 && saved <= lastPassage ? saved : chapters[0].last_passage;
  });
  useEffect(() => localStorage.setItem(STORE, String(bookmark)), [bookmark]);

  const [request, setRequest] = useState(null);            // a question asked from the map: {text}
  const [reading, setReading] = useState(null);             // the passage open in the reader
  const [announce, setAnnounce] = useState([]);             // identity reveals just passed

  const view = useAsk("view", { bookmark });
  const map = view.data?.map;
  const reveals = view.data?.reveals ?? [];

  // Announce identity reveals the bookmark has just moved past (forwards only).
  const lastBookmark = useRef(bookmark);
  const lastReveals = useRef(null);
  useEffect(() => {
    if (!view.data || view.loading) return;
    const before = lastReveals.current;
    if (before && bookmark > lastBookmark.current) {
      const seen = new Set(before.map((r) => r.revealed_at + r.entity));
      const fresh = reveals.filter((r) => !seen.has(r.revealed_at + r.entity));
      if (fresh.length) setAnnounce(fresh);
    }
    if (bookmark < lastBookmark.current) setAnnounce([]);
    lastReveals.current = reveals;
    lastBookmark.current = bookmark;
  }, [view.data, view.loading]); // eslint-disable-line react-hooks/exhaustive-deps

  const people = useMemo(() => (map?.nodes ?? []).slice().sort((a, b) => a.name.localeCompare(b.name)), [map]);
  const [highlight, setHighlight] = useState([]);           // people or paths the chat lights up on the map

  const pick = useCallback((node) => setRequest({ text: `Who is ${node.name}?` }), []);

  const openPassage = useCallback((order) => setReading(order), []);
  const readOn = useCallback((order) => { setBookmark(order); setReading(order); }, []);

  return (
    <Chapters.Provider value={chapters}>
    <div className="app">
      <header className="masthead">
        <a className="wordmark" href="./" title="Your books">BookPal</a>
        <h1>{book.title}<span className="author">{book.author}</span></h1>
      </header>

      <section className="bookmark" aria-label="Your bookmark">
        <BookmarkStrip chapters={chapters} lastPassage={lastPassage} bookmark={bookmark} onChange={setBookmark} />
        <WhereAmI bookmark={bookmark} onBookmark={setBookmark} onPassage={openPassage} />
      </section>

      {announce.length > 0 && (
        <div className="reveal-banner" role="status">
          {announce.map((r) => (
            <p key={r.entity}>
              <span className="reveal-mark" aria-hidden="true" />
              Revealed in chapter {r.cite.chapter}: {sentenceCase(r.text)}.{" "}
              <button className="link" onClick={() => openPassage(r.cite.passage)}>Read the passage</button>
            </p>
          ))}
          <button className="dismiss" onClick={() => setAnnounce([])} aria-label="Dismiss">×</button>
        </div>
      )}

      <main className="workspace">
        <section className="map-area" aria-label="Character map">
          {map && <CharacterMap data={map} selectedId={null} pair={[null, null]} highlight={highlight} onPick={pick} />}
          <p className="map-caption">
            {map ? <>{map.nodes.length} characters and {map.edges.length} relationships so far.{" "}
              Click a person to ask who they are. Drag people to move them; double-click one to let it go.
              {highlight.length > 0 && <> <button className="link" onClick={() => setHighlight([])}>Show everyone</button></>}</>
              : "Drawing the map…"}
          </p>
        </section>

        <section className="panel" aria-label="Ask BookPal">
          <Chat bookmark={bookmark} people={people} request={request} onLight={setHighlight} onPassage={openPassage} />
        </section>
      </main>

      {reading != null && <PassageReader bookmark={bookmark} lastPassage={lastPassage} order={reading}
                                         onClose={() => setReading(null)} onOpen={setReading} onReadOn={readOn} />}
    </div>
    </Chapters.Provider>
  );
}

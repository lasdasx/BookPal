import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import BookmarkStrip from "./components/BookmarkStrip.jsx";
import CharacterMap from "./components/CharacterMap.jsx";
import Connect from "./components/Connect.jsx";
import PassageReader from "./components/PassageReader.jsx";
import Recap from "./components/Recap.jsx";
import Search from "./components/Search.jsx";
import WhoIs from "./components/WhoIs.jsx";
import { sentenceCase } from "./components/common.jsx";
import { useAsk } from "./useAsk.js";

const TABS = [
  { id: "who", label: "Who is this?" },
  { id: "connect", label: "Connections" },
  { id: "recap", label: "Recap" },
  { id: "search", label: "Find" },
];
const STORE = "bookpal.hound.bookmark";

export default function App() {
  const info = useAsk("info", {});
  if (info.error) return <Splash>The book could not be opened: {info.error.message}</Splash>;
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

  const [tab, setTab] = useState("who");
  const [selected, setSelected] = useState(null);          // {id, name} of the person shown in "Who is this?"
  const [pair, setPair] = useState([null, null]);           // the two people in "How are they connected?"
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
  const [highlight, setHighlight] = useState([]);

  const pick = useCallback((node) => {
    if (tab === "connect") {
      setPair(([a, b]) => (!a || (a && b) ? [node, null] : a.id === node.id ? [a, b] : [a, node]));
    } else {
      setSelected(node);
      setTab("who");
    }
  }, [tab]);

  const openPassage = useCallback((order) => setReading(order), []);
  const chapter = chapters.find((c) => c.first_passage <= bookmark && bookmark <= c.last_passage);

  return (
    <div className="app">
      <header className="masthead">
        <p className="wordmark">BookPal</p>
        <h1>{book.title}<span className="author">{book.author}</span></h1>
      </header>

      <section className="bookmark" aria-label="Your bookmark">
        <BookmarkStrip chapters={chapters} lastPassage={lastPassage} bookmark={bookmark} onChange={setBookmark}
                       reveals={reveals} />
        <p className="where">
          {bookmark === chapter.last_passage ? <>You’ve finished chapter {chapter.n}, <em>{chapter.title}</em>.</>
            : <>You’re in chapter {chapter.n}, <em>{chapter.title}</em>, passage {bookmark - chapter.first_passage + 1} of {chapter.last_passage - chapter.first_passage + 1}.</>}
          {" "}Everything below comes from the book up to here.
        </p>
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
          {map && <CharacterMap data={map} selectedId={tab === "who" ? selected?.id : null}
                                pair={tab === "connect" ? pair : [null, null]}
                                highlight={tab === "connect" ? highlight : []} onPick={pick} />}
          <p className="map-caption">
            {map ? <>{map.nodes.length} characters and {map.edges.length} relationships so far.{" "}
              {tab === "connect" ? "Click two people to connect them." : "Click a person to see what the book has said about them."}{" "}
              Drag people to move them; double-click one to let it go.</>
              : "Drawing the map…"}
          </p>
        </section>

        <section className="panel" aria-label="Questions">
          <nav className="tabs" role="tablist">
            {TABS.map((t) => (
              <button key={t.id} role="tab" aria-selected={tab === t.id} className={tab === t.id ? "tab on" : "tab"}
                      onClick={() => setTab(t.id)}>{t.label}</button>
            ))}
          </nav>
          <div className="panel-body" role="tabpanel">
            {tab === "who" && <WhoIs bookmark={bookmark} selected={selected} onSelect={setSelected}
                                     onPassage={openPassage} />}
            {tab === "connect" && <Connect bookmark={bookmark} people={people} pair={pair} onPair={setPair}
                                           onPath={setHighlight}
                                           onPassage={openPassage} />}
            {tab === "recap" && <Recap bookmark={bookmark} chapters={chapters} chapter={chapter.n}
                                       onPassage={openPassage} />}
            {tab === "search" && <Search bookmark={bookmark} onPassage={openPassage} />}
          </div>
        </section>
      </main>

      {reading != null && <PassageReader bookmark={bookmark} order={reading} chapters={chapters}
                                         onClose={() => setReading(null)} onOpen={setReading} />}
    </div>
  );
}

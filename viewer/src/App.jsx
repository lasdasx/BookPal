import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import BookmarkStrip from "./components/BookmarkStrip.jsx";
import CharacterMap, { Shape } from "./components/CharacterMap.jsx";
import Chat from "./components/Chat.jsx";
import Library from "./components/Library.jsx";
import PassageReader from "./components/PassageReader.jsx";
import WhereAmI from "./components/WhereAmI.jsx";
import { Chapters, sentenceCase } from "./components/common.jsx";
import Explore from "./components/explore/Explore.jsx";
import { BOOK, api } from "./client.js";
import { useAsk } from "./useAsk.js";

const MODE_STORE = "bookpal.mode";
const STORE = `bookpal.${BOOK}.bookmark`;
const SHOWN_STORE = "bookpal.shown";   // the kinds besides people the reader has put on the map
const KINDS = [["place", "places"], ["item", "things"], ["organisation", "organisations"], ["animal", "animals"]];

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
  // Two ways to read the book: "explore" (the graph's own answers, no model) and "ask" (the chat). A public copy
  // opens on explore, since its chat needs an access code; a reader's choice is remembered.
  const [mode, setMode] = useState(() => localStorage.getItem(MODE_STORE));
  const [tab, setTab] = useState("who");                    // the Explore tab
  const [selected, setSelected] = useState(null);           // {id, name} of the person shown in "Who is this?"
  const [pair, setPair] = useState([null, null]);           // the two people in "Connections"
  const [reading, setReading] = useState(null);             // the passage open in the reader
  const [factShown, setFactShown] = useState(null);         // the fact whose diamond opened it: {order, text}
  const [announce, setAnnounce] = useState([]);             // identity reveals just passed

  useEffect(() => {
    if (mode) return;
    api(`/api/info?book=${encodeURIComponent(BOOK)}`).then((i) => setMode(i.hosted ? "explore" : "ask"), () => setMode("ask"));
  }, [mode]);
  function chooseMode(next) {
    setMode(next);
    light([]);
    localStorage.setItem(MODE_STORE, next);
  }

  const view = useAsk("view", { bookmark });
  const map = view.data?.map;
  const extras = view.data?.extras;
  // Every kind is on at first; the reader turns off the ones they do not want.
  const [shown, setShown] = useState(() => new Set(JSON.parse(localStorage.getItem(SHOWN_STORE) ?? "null") ?? KINDS.map(([t]) => t)));
  useEffect(() => localStorage.setItem(SHOWN_STORE, JSON.stringify([...shown])), [shown]);
  const toggleKind = (t) => setShown((s) => { const n = new Set(s); n.has(t) ? n.delete(t) : n.add(t); return n; });
  // The map with the kinds the reader turned on: those of them linked to someone, and their links.
  const drawn = useMemo(() => {
    if (!map || !extras || !shown.size) return map;
    const add = extras.entities.filter((e) => shown.has(e.type));
    const ids = new Set([...map.nodes, ...add].map((n) => n.id));
    return { ...map, nodes: [...map.nodes, ...add], edges: [...map.edges, ...extras.links.filter((l) => ids.has(l.from) && ids.has(l.to))] };
  }, [map, extras, shown]);
  const counts = useMemo(() => {
    const c = {};
    for (const e of extras?.entities ?? []) c[e.type] = (c[e.type] ?? 0) + 1;
    return c;
  }, [extras]);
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
  const [marks, setMarks] = useState(null);                 // the facts and places on the lit connection
  const [factsOn, setFactsOn] = useState(true);             // a selected person's facts on the map
  // Light up people or paths; `extra` is what a connection adds (its facts, and places the map has no node for).
  const light = useCallback((paths, extra = null) => { setHighlight(paths); setMarks(extra); }, []);

  const pick = useCallback((node) => {
    if (mode !== "explore") return setRequest({ text: `Who is ${node.name}?` });
    if (tab === "connect") {
      setPair(([a, b]) => (!a || (a && b) ? [node, null] : a.id === node.id ? [a, b] : [a, node]));
    } else {
      setSelected(node);
      setTab("who");
    }
  }, [mode, tab]);

  // A click on empty map lets go of whoever is picked (the person in "Who is this?", or the pair being connected).
  const clear = useCallback(() => {
    if (mode !== "explore") return light([]);
    if (tab === "connect") setPair([null, null]);
    else if (tab === "who") setSelected(null);
  }, [mode, tab, light]);

  // `fact`: the statement this passage is opened to back up (a fact, a relationship), shown above it.
  const openPassage = useCallback((order, fact = null) => { setFactShown(fact ? { order, text: fact } : null); setReading(order); }, []);
  const openFact = useCallback((f) => { setFactShown({ order: f.passage, text: f.text }); setReading(f.passage); }, []);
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
          {drawn && <CharacterMap data={drawn} selectedId={mode === "explore" && tab === "who" ? selected?.id : null}
                                pair={mode === "explore" && tab === "connect" ? pair : [null, null]}
                                highlight={mode === "explore" && tab !== "connect" ? [] : highlight}
                                marks={mode === "explore" && tab !== "connect" && tab !== "who" ? null : marks?.around && !factsOn ? (marks.entities.length ? { ...marks, facts: [] } : null) : marks} onPick={pick} onClear={clear} onMark={openFact}>
            {/* What the map shows: people always; the other kinds, and a selected person's facts, as switches. */}
            <div className="show" role="group" aria-label="What the map shows">
              <span className="show-label">Show</span>
              <span className="kind fixed t-character" title="People are always on the map">
                <svg viewBox="-9 -9 18 18" width="12" height="12" aria-hidden="true"><Shape type="character" r={5.5} /></svg>people
              </span>
              {KINDS.map(([t, text]) => (
                <button key={t} type="button" className={`kind t-${t}`} aria-pressed={shown.has(t)} disabled={!counts[t]}
                        title={!counts[t] ? `No ${text} linked to anyone yet` : shown.has(t) ? `Hide the ${text}` : `Show the ${text} linked to people`}
                        onClick={() => toggleKind(t)}>
                  <svg viewBox="-9 -9 18 18" width="12" height="12" aria-hidden="true"><Shape type={t} r={5.5} /></svg>{text}
                  {counts[t] > 0 && <span className="count">{counts[t]}</span>}
                </button>
              ))}
              <button type="button" className="kind fact" aria-pressed={factsOn} disabled={!marks?.around}
                      title={!marks?.around ? "Pick a person to see their facts" : factsOn ? "Hide their facts" : "Show their facts on the map"}
                      onClick={() => setFactsOn((on) => !on)}>
                <svg viewBox="-9 -9 18 18" width="12" height="12" aria-hidden="true"><rect className="gem" x="-4" y="-4" width="8" height="8" transform="rotate(45)" /></svg>facts
                {marks?.around && marks.facts.length > 0 && <span className="count">{marks.facts.length}</span>}
              </button>
            </div>
          </CharacterMap>}
          <p className="map-caption">
            {map ? <>{map.nodes.length} characters{drawn.nodes.length > map.nodes.length && <>, {drawn.nodes.length - map.nodes.length} places and things,</>} and {drawn.edges.length} relationships so far.{" "}
              {mode === "explore" && tab === "connect" ? "Click two nodes to connect them." : "Click a node to learn about it."}{" "}
              Drag to move, scroll to zoom.
              {highlight.length > 0 && <> <button className="link" onClick={() => light([])}>Show everyone</button></>}</>
              : "Drawing the map…"}
          </p>
        </section>

        <section className="panel" aria-label="Questions">
          <nav className="tabs modes" role="tablist" aria-label="How to read">
            <button role="tab" aria-selected={mode === "ask"} className={mode === "ask" ? "tab on" : "tab"}
                    onClick={() => chooseMode("ask")}>Ask BookPal</button>
            <button role="tab" aria-selected={mode === "explore"} className={mode === "explore" ? "tab on" : "tab"}
                    onClick={() => chooseMode("explore")}>Explore the graph</button>
          </nav>
          {mode === "explore" && (
            <Explore bookmark={bookmark} people={people} tab={tab} onTab={(t) => { setTab(t); light([]); }}
                     selected={selected} onSelect={setSelected} pair={pair} onPair={setPair} onPath={light}
                     onPassage={openPassage} />
          )}
          {/* The chat stays mounted while Explore is open, so a conversation (or an answer being written) is not lost. */}
          {mode && (
            <div className="pane" hidden={mode !== "ask"}>
              <Chat bookmark={bookmark} people={people} request={request} onLight={light} onPassage={openPassage} />
            </div>
          )}
        </section>
      </main>

      {reading != null && <PassageReader bookmark={bookmark} lastPassage={lastPassage} order={reading}
                                         fact={factShown?.order === reading ? factShown.text : null}
                                         onClose={() => setReading(null)} onOpen={setReading} onReadOn={readOn} />}
    </div>
    </Chapters.Provider>
  );
}

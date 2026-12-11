import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../client.js";

// Hound with Haiku throughout: 59k words in about 32 minutes. Shown as a rough guide only.
const MINUTES_PER_1000_WORDS = 0.55;
const minutes = (words) => Math.max(1, Math.round((words / 1000) * MINUTES_PER_1000_WORDS));
const n = (x) => x.toLocaleString("en");
// What a build runs on: the reader's Claude plan (claude -p), or their OpenRouter key.
const runsOn = (backend) => (backend === "openrouter" ? "your OpenRouter key (paid per token)" : "your Claude plan");

/** The reader's books: open one, add one from an EPUB or text file, and follow a book being built. */
export default function Library() {
  const [lib, setLib] = useState(null);        // {books, building, model, backend, problem}
  const [error, setError] = useState(null);
  const [choosing, setChoosing] = useState(null);  // a book whose sections the reader is confirming

  const refresh = useCallback(() => api("/api/books").then((d) => { setLib(d); setError(null); },
                                                          (e) => setError(e)), []);
  useEffect(() => { refresh(); }, [refresh]);

  // While a book is being built, follow it.
  const building = lib?.books.some((b) => b.state === "building");
  useEffect(() => {
    if (!building) return;
    const t = setInterval(refresh, 2000);
    return () => clearInterval(t);
  }, [building, refresh]);

  if (error && !lib) {
    return <Shell><p className="notice problem">BookPal’s server is not answering. Start it with <code>uv run bookpal serve</code>, then reload this page.</p></Shell>;
  }
  if (!lib) return <Shell><p className="note">Opening your books…</p></Shell>;

  if (choosing) {
    return <Shell><Chooser book={choosing} problem={lib.problem} busy={lib.building} backend={lib.backend}
                           onDone={() => { setChoosing(null); refresh(); }} /></Shell>;
  }

  return (
    <Shell>
      {lib.problem && <p className="notice problem">{lib.problem} Building a book needs it; books already built open without it.</p>}
      <ul className="books">
        {lib.books.map((b) => <BookRow key={b.slug} b={b} busy={lib.building} backend={lib.backend} onChange={refresh}
                                       onChoose={() => api(`/api/books/${b.slug}`).then(setChoosing, alert)} />)}
      </ul>
      {lib.hosted
        ? <p className="note">This public demo has one book. To add your own EPUB, run BookPal on your computer
            (<code>uv run bookpal serve</code>, see the README).</p>
        : <AddBook backend={lib.backend} onAdded={setChoosing} />}
    </Shell>
  );
}

function Shell({ children }) {
  return (
    <div className="library">
      <header className="masthead">
        <p className="wordmark">BookPal</p>
        <h1>Your books</h1>
      </header>
      {children}
    </div>
  );
}

function BookRow({ b, busy, backend, onChange, onChoose }) {
  const [working, setWorking] = useState(false);
  const act = (path, body) => {
    setWorking(true);
    return api(`/api/books/${b.slug}/${path}`, { method: "POST", body: body ?? {} })
      .catch((e) => alert(e.message)).finally(() => { setWorking(false); onChange(); });
  };
  const remove = () => {
    if (confirm(`Remove ${b.title} from your books? Everything BookPal made from it is deleted; building it again would use ${runsOn(backend)} again.`)) act("remove");
  };

  let status, actions;
  if (b.state === "ready") {
    status = b.chapters ? `${b.chapters} chapters, ${n(b.words)} words` : "Ready";
    actions = <a className="button" href={`?book=${encodeURIComponent(b.slug)}`}>Open</a>;
  } else if (b.state === "building") {
    status = <Progress b={b} />;
    actions = <button onClick={() => act("stop")} disabled={working}>Stop</button>;
  } else if (b.state === "failed" || b.state === "stopped") {
    status = <span className="failed">{b.error && b.error !== "Stopped." ? b.error : `Stopped while ${(b.stage_label ?? "building").toLowerCase()}.`} Resuming
      picks up where it left off.</span>;
    actions = <button onClick={() => act("build")} disabled={working || !!busy}>Resume</button>;
  } else if (b.state === "choosing" || b.state === "ready_to_build") {
    status = "Waiting for you to confirm its chapters.";
    actions = <button onClick={onChoose}>Choose chapters</button>;
  } else {
    status = "Not built yet.";
    actions = <button onClick={() => act("build")} disabled={working || !!busy}>Build</button>;
  }
  return (
    <li className="book-row">
      <div className="book-name">
        {b.state === "ready" ? <a href={`?book=${encodeURIComponent(b.slug)}`}>{b.title}</a> : b.title}
        <span className="author">{b.author}</span>
      </div>
      <div className="book-status">{status}</div>
      <div className="book-actions">
        {actions}
        {b.added && b.state !== "building" && <button className="link" onClick={remove} disabled={working}>Remove</button>}
      </div>
    </li>
  );
}

function Progress({ b }) {
  const pct = Math.round((b.progress ?? 0) * 100);
  const step = b.steps ? `, chapter ${b.step} of ${b.steps}` : "";
  let left = "";
  if (b.started && b.progress > 0.04) {
    const elapsed = (Date.now() - new Date(b.started).getTime()) / 60000;
    const rest = Math.round((elapsed * (1 - b.progress)) / b.progress);
    left = rest >= 1 ? ` · about ${rest} min left` : " · almost done";
  }
  return (
    <div className="progress">
      <div className="bar" role="progressbar" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}>
        <span style={{ width: `${pct}%` }} />
      </div>
      <span>{b.stage_label ?? "Starting"}{step}{left}</span>
    </div>
  );
}

function AddBook({ backend, onAdded }) {
  const [reading, setReading] = useState(null);
  const [error, setError] = useState(null);
  const input = useRef(null);

  async function upload(file) {
    if (!file) return;
    setError(null);
    setReading(file.name);
    try {
      onAdded(await api("/api/books", { method: "POST", body: file,
                                        headers: { "X-Filename": encodeURIComponent(file.name) } }));
    } catch (e) {
      setError(e.message);
    } finally {
      setReading(null);
      if (input.current) input.current.value = "";
    }
  }

  return (
    <section className="add-book" aria-label="Add a book">
      <h2>Add a book</h2>
      <p>A DRM-free EPUB, or a plain-text file: from Project Gutenberg, Standard Ebooks, or your own. BookPal reads it
        chapter by chapter with Haiku on {runsOn(backend)}, which takes about half an hour for a short novel. The book
        and everything made from it stay on this computer.</p>
      <label className="file-pick">
        <input ref={input} type="file" accept=".epub,.txt,application/epub+zip,text/plain" disabled={!!reading}
               onChange={(e) => upload(e.target.files[0])} />
        <span>{reading ? `Reading ${reading}…` : "Choose a file"}</span>
      </label>
      {error && <p className="notice problem">{error}</p>}
    </section>
  );
}

/** The sections found in the file: the reader confirms which are the story before anything is spent. */
function Chooser({ book, problem, busy, backend, onDone }) {
  const [story, setStory] = useState(() => new Set(book.sections.filter((s) => s.story).map((s) => s.index)));
  const [title, setTitle] = useState(book.title);
  const [author, setAuthor] = useState(book.author);
  const [working, setWorking] = useState(false);
  const [error, setError] = useState(null);

  const chosen = book.sections.filter((s) => story.has(s.index));
  const words = chosen.reduce((a, s) => a + s.words, 0);
  const toggle = (i) => setStory((st) => { const next = new Set(st); next.has(i) ? next.delete(i) : next.add(i); return next; });

  async function build() {
    setWorking(true);
    setError(null);
    try {
      await api(`/api/books/${book.slug}/build`, { method: "POST", body: { story: [...story].sort((a, b) => a - b), title, author } });
      onDone();
    } catch (e) {
      setError(e.message);
      setWorking(false);
    }
  }

  return (
    <section className="chooser" aria-label="Choose the chapters">
      <h2>Which parts are the story?</h2>
      <p>BookPal found these sections in the file. Ticked ones become the book’s chapters, in this order. Contents pages,
        notes and introductions are unticked: introductions often give the plot away.</p>
      <div className="chooser-fields">
        <label>Title <input value={title} onChange={(e) => setTitle(e.target.value)} /></label>
        <label>Author <input value={author} onChange={(e) => setAuthor(e.target.value)} /></label>
      </div>
      <p className="chooser-tools">
        <button className="link" onClick={() => setStory(new Set(book.sections.map((s) => s.index)))}>Tick all</button>{" · "}
        <button className="link" onClick={() => setStory(new Set())}>Untick all</button>
      </p>
      <ol className="sections">
        {book.sections.map((s) => (
          <li key={s.index} className={story.has(s.index) ? "on" : "off"}>
            <label>
              <input type="checkbox" checked={story.has(s.index)} onChange={() => toggle(s.index)} />
              <span className="section-title">{s.title}</span>
              <span className="section-words">{n(s.words)} words{!s.story && s.reason ? ` · ${s.reason}` : ""}</span>
              <span className="section-preview">{s.preview}…</span>
            </label>
          </li>
        ))}
      </ol>
      <div className="chooser-foot">
        <p>{chosen.length} chapters, {n(words)} words. With Haiku this takes about {minutes(words)} minutes
          on {runsOn(backend)}; you can stop and resume it.</p>
        {problem && <p className="notice problem">{problem}</p>}
        {busy && <p className="notice">Another book is being built. One book is built at a time.</p>}
        {error && <p className="notice problem">{error}</p>}
        <div className="chooser-actions">
          <button className="primary" onClick={build} disabled={working || !chosen.length || !!busy || !!problem}>
            {working ? "Starting…" : `Build ${chosen.length} chapters`}</button>
          <button className="link" onClick={onDone}>Later</button>
        </div>
      </div>
    </section>
  );
}

import { useCallback, useEffect, useRef, useState } from "react";
import { BOOK, codeHeader, getCode, setCode } from "../client.js";
import ConnectCard from "./Connect.jsx";
import PassagesCard from "./Passages.jsx";
import RecapCard from "./Recap.jsx";
import { usePlace } from "./common.jsx";
import WhoIsCard from "./WhoIs.jsx";

// What each lookup is called while it runs, if the server sent no label. The model's own words for a lookup
// are never shown (they could name someone the reader has not met): the server's labels name only people
// the graph knows at the bookmark.
const DOING = {
  who_is: "Looking someone up",
  connect: "Tracing a connection",
  recap: "Going over what happened",
  search: "Searching the passages",
  read_passage: "Reading a passage",
  character_map: "Checking the character map",
  reading_position: "Checking your place in the book",
};
const CITES = /(\((?:ch(?:apter)?\.?\s*\d+[,;\s]*)?¶[^()]*\))/g;

/** Stream an answer from `bookpal serve`: one JSON event per line. */
async function streamChat(body, signal, onEvent) {
  const res = await fetch("/api/chat", {
    method: "POST", headers: { "Content-Type": "application/json", "X-BookPal": "1", ...codeHeader() },
    body: JSON.stringify({ book: BOOK, ...body }), signal,
  });
  if (!res.ok) throw new Error((await res.json().catch(() => ({}))).error ?? `the server answered ${res.status}`);
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let i;
    while ((i = buffer.indexOf("\n")) >= 0) {
      const line = buffer.slice(0, i).trim();
      buffer = buffer.slice(i + 1);
      if (line) onEvent(JSON.parse(line));
    }
  }
}

/** The conversation. Answers come from `bookpal serve`, which runs the agent with the gated tools; the cards
 * under each answer are drawn here, from the browser's own copy of the graph. */
export default function Chat({ bookmark, people, request, onLight, onPassage }) {
  const [messages, setMessages] = useState([]);
  const [typed, setTyped] = useState("");
  const [notice, setNotice] = useState(null);
  const [server, setServer] = useState(null);   // {model, problem} from /api/info, or {down: true}
  const blocked = server?.down ? "The chat needs `bookpal serve` running: start it with `uv run bookpal serve`."
    : server?.problem ?? null;                    // why the chat cannot answer, in the reader's words
  const busy = messages.at(-1)?.status === "thinking";
  const abort = useRef(null);
  const end = useRef(null);

  const loadInfo = useCallback(() => {
    fetch(`/api/info?book=${encodeURIComponent(BOOK)}`, { headers: codeHeader() })
      .then((r) => (r.ok ? r.json() : Promise.reject())).then(setServer, () => setServer({ down: true }));
  }, []);
  useEffect(loadInfo, [loadInfo]);
  // A public copy: the chat waits for the access code the visitor was given.
  const needsCode = !!server?.hosted && !!server.needs_code && !server.code_ok;

  const stopping = useRef(false);
  function stop() {
    stopping.current = true;
    abort.current?.abort();
  }
  function startOver() {
    if (busy) stop();
    setMessages([]);
    setNotice(null);
    onLight([]);
  }

  // Moving the bookmark back makes earlier answers spoilers for the new place: start the conversation again.
  useEffect(() => {
    if (messages.some((m) => m.bookmark > bookmark)) {
      abort.current?.abort();
      setMessages([]);
      onLight([]);
      setNotice("You moved your bookmark back, so the conversation started again: earlier answers knew more of the book.");
    }
  }, [bookmark]); // eslint-disable-line react-hooks/exhaustive-deps

  // Follow the lookups and the answer as they come in, but never scroll the question out of sight: once it
  // reaches the top, the reader scrolls on.
  const lastAsked = useRef(null);
  const log = useRef(null);
  useEffect(() => {
    const box = log.current, asked = lastAsked.current;
    if (!box) return;
    const bottom = box.scrollHeight - box.clientHeight;
    const top = asked ? Math.min(bottom, asked.offsetTop - 12) : bottom;
    if (Math.abs(box.scrollTop - top) > 2) box.scrollTo({ top, behavior: "smooth" });
  }, [messages]);

  const update = (fn) => setMessages((ms) => (ms.length ? [...ms.slice(0, -1), fn(ms.at(-1))] : ms));

  async function send(question) {
    question = question.trim();
    if (!question || busy || blocked || needsCode) return;
    setTyped("");
    setNotice(null);
    const history = [];
    for (let i = 0; i + 1 < messages.length; i += 2) {
      if (messages[i + 1].status === "done") history.push({ question: messages[i].text, answer: messages[i + 1].answer });
    }
    setMessages((ms) => [...ms, { role: "reader", text: question, bookmark },
                               { role: "bookpal", status: "thinking", lookups: [], bookmark }]);
    const ctrl = new AbortController();
    abort.current = ctrl;
    stopping.current = false;
    try {
      await streamChat({ bookmark, question, history }, ctrl.signal, (e) => {
        if (e.type === "tool") update((m) => ({ ...m, lookups: [...m.lookups, { id: e.id, name: e.name, label: e.label, done: false }] }));
        else if (e.type === "text") update((m) => ({ ...m, draft: (m.draft ?? "") + e.text }));
        else if (e.type === "text_reset") update((m) => ({ ...m, draft: "" }));
        else if (e.type === "tool_done") update((m) => ({ ...m, lookups: m.lookups.map((l) => (l.id === e.id ? { ...l, done: true } : l)) }));
        else if (e.type === "answer") {
          update((m) => ({ ...m, ...e, status: "done" }));
          onLight(e.mentioned.map((id) => [id]));
        } else if (e.type === "withheld") update((m) => ({ ...m, status: "withheld" }));
        else if (e.type === "error") update((m) => ({ ...m, status: "error", error: e.message }));
      });
      update((m) => (m.status === "thinking" ? { ...m, status: "error", error: "The answer stopped short. Try asking again." } : m));
    } catch (err) {
      if (ctrl.signal.aborted) {
        // Stopped by the reader: keep what was written so far. (A bookmark moved back clears everything.)
        if (stopping.current) update((m) => (m.status === "thinking" ? { ...m, status: "stopped" } : m));
        return;
      }
      if (/access code/i.test(err.message)) { loadInfo(); setMessages((ms) => ms.slice(0, -2)); return; }
      update((m) => ({ ...m, status: "error", error: err instanceof TypeError
        ? "BookPal’s server is not answering. Is `bookpal serve` still running?" : `Something went wrong: ${err.message}` }));
    }
  }

  // A question from elsewhere on the page (a click on the map).
  useEffect(() => {
    if (request) send(request.text);
  }, [request]); // eslint-disable-line react-hooks/exhaustive-deps

  const top = people.slice().sort((a, b) => (b.degree ?? 0) - (a.degree ?? 0))[0];
  const suggestions = ["What happened in the last chapter?", "Who are the main people so far?",
                       ...(top ? [`How do I know ${top.name}?`] : [])];

  return (
    <div className="chat">
      <div className="chat-log" aria-live="polite" ref={log}>
        {notice && <p className="notice">{notice}</p>}
        {blocked && <p className="notice problem"><Code text={blocked} /></p>}
        {needsCode && <AccessCode wrong={!!getCode()} onSaved={loadInfo} />}
        {!messages.length && (
          <div className="chat-empty">
            <p>Ask anything about what you’ve read. BookPal looks it up in the book, only up to your bookmark,
              and shows you where each answer comes from.</p>
            <ul className="suggestions">
              {suggestions.map((s) => <li key={s}><button onClick={() => send(s)} disabled={!!blocked || needsCode}>{s}</button></li>)}
            </ul>
            <p className="hint">Or click a person on the map. Enter sends; Shift+Enter starts a new line.</p>
          </div>
        )}
        {messages.map((m, i) => (m.role === "reader"
          ? <p key={i} className="msg asked" ref={i === messages.length - 2 ? lastAsked : null}>{m.text}</p>
          : <Reply key={i} m={m} current={bookmark} onLight={onLight} onPassage={onPassage} onAsk={send} />))}
        <div ref={end} />
      </div>

      <form className="chat-box" onSubmit={(e) => { e.preventDefault(); send(typed); }}>
        <textarea value={typed} onChange={(e) => setTyped(e.target.value)} rows={2} maxLength={2000} disabled={!!blocked || needsCode}
                  placeholder="Ask about anyone or anything you’ve read…"
                  aria-label="Your question"
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(typed); }
                  }} />
        {busy ? <button type="button" className="stop" onClick={stop}>Stop</button>
          : <button type="submit" disabled={!typed.trim() || !!blocked || needsCode}>Ask</button>}
      </form>
      <div className="chat-foot">
        <span>{server && !blocked ? <>Answers by {cap(server.model)}{server.hosted ? " (a demo with a daily limit)" : server.backend === "bedrock" ? " on Amazon Bedrock" : server.backend === "openrouter" ? " through OpenRouter" : " on your Claude plan"}, from the book up to your bookmark.</> : " "}</span>
        {messages.length > 0 && <button className="link" onClick={startOver}>New conversation</button>}
      </div>
    </div>
  );
}

/** The access code a public copy asks for, as given on the project page. */
function AccessCode({ wrong, onSaved }) {
  const [code, setTyped] = useState("");
  return (
    <form className="notice" onSubmit={(e) => { e.preventDefault(); setCode(code); onSaved(); }}>
      <p>{wrong ? "That access code did not work. Try the one on the project page."
        : "This demo’s chat needs the access code from the project page. The map and the book work without it."}</p>
      <input value={code} onChange={(e) => setTyped(e.target.value)} placeholder="Access code" aria-label="Access code"
             autoComplete="off" />
      <button type="submit" disabled={!code.trim()}>Use code</button>
    </form>
  );
}

function Reply({ m, current, onLight, onPassage, onAsk }) {
  const place = usePlace();
  if (m.status === "thinking") {
    const steps = m.lookups.map((l) => ({ key: l.id, text: l.label || DOING[l.name] || "Looking it up", done: l.done }));
    // Before the first lookup the model is reading the question; after each round of lookups it either looks up
    // more or writes the answer, so the last step says neither.
    if (!steps.length) steps.push({ key: "read", text: "Reading your question", done: false });
    else if (steps.every((x) => x.done)) steps.push({ key: "write", text: m.draft ? "Writing the answer" : "Thinking it over", done: false });
    // The answer as it is written: sentences the server has checked (none cites past the bookmark).
    return (
      <div className="msg bookpal">
        <ul className="thinking" aria-label="BookPal is working">
          {steps.map((x) => (
            <li key={x.key} className={x.done ? "step done" : "step"}>
              <span className={x.done ? "tickmark" : "spinner"} aria-hidden="true">{x.done ? "✓" : ""}</span>
              {x.text}{!x.done && "…"}
            </li>
          ))}
        </ul>
        {m.draft && <div className="draft"><AnswerText text={m.draft} onPassage={onPassage} /></div>}
      </div>
    );
  }
  if (m.status === "withheld") {
    return <div className="msg bookpal"><p className="note">That answer was held back: it pointed past your bookmark. Try asking another way.</p></div>;
  }
  if (m.status === "error") return <div className="msg bookpal"><p className="note"><Code text={m.error} /></p></div>;
  if (m.status === "stopped") {
    return (
      <div className="msg bookpal">
        {m.draft && <div className="draft"><AnswerText text={m.draft} onPassage={onPassage} /></div>}
        <p className="note">Stopped.</p>
      </div>
    );
  }
  return (
    <div className="msg bookpal" onClick={() => onLight(m.mentioned.map((id) => [id]))}
         title="Click to light up the people in this answer on the map">
      {m.bookmark < current && <p className="meta">Answered with your bookmark at {place(m.bookmark).label}.</p>}
      <AnswerText text={m.answer} onPassage={onPassage} />
      {m.cited.length > 0 && (
        <p className="verified">
          {m.unchecked_citations.length === 0
            ? <>✓ Every passage cited is before your bookmark and came from a lookup.</>
            : <>✓ Every passage cited is before your bookmark. Not from a lookup, so check them: {m.unchecked_citations.map((n) => place(n).label).join(", ")}.</>}
        </p>
      )}
      {m.cards.length > 0 && (
        <div className="cards">
          <p className="cards-head">What BookPal looked up</p>
          {m.cards.map((c, i) => <Card key={i} c={c} bookmark={m.bookmark} onLight={onLight} onPassage={onPassage} onAsk={onAsk} />)}
        </div>
      )}
    </div>
  );
}

function Card({ c, bookmark, onLight, onPassage, onAsk }) {
  const place = usePlace();
  const [open, setOpen] = useState(false);
  const box = useRef(null);
  const label = c.card === "who_is" ? `Who is ${c.name}`
    : c.card === "connect" ? `${c.names[0]} and ${c.names[1]}`
      : c.card === "recap" ? `What happened since chapter ${c.since}`
        : `${c.orders.length === 1 ? "Passage" : "Passages"} ${c.orders.map((n) => place(n).label).join(", ")}`;
  return (
    <details className="card" open={open} ref={box}
             onToggle={(e) => {
               setOpen(e.currentTarget.open);
               if (e.currentTarget.open) setTimeout(() => { box.current?.scrollIntoView({ behavior: "smooth", block: "start" }); }, 50);
             }}
             onClick={(e) => e.stopPropagation()}>
      <summary>{label}</summary>
      {open && (
        <div className="card-body">
          {c.card === "who_is" && <WhoIsCard bookmark={bookmark} id={c.id} name={c.name} onPassage={onPassage} onAsk={onAsk} />}
          {c.card === "connect" && <ConnectCard bookmark={bookmark} ids={c.ids} names={c.names} onPath={onLight} onPassage={onPassage} />}
          {c.card === "recap" && <RecapCard bookmark={bookmark} since={c.since} onPassage={onPassage} />}
          {c.card === "passages" && <PassagesCard bookmark={bookmark} orders={c.orders} onPassage={onPassage} />}
        </div>
      )}
    </details>
  );
}

/** The answer's paragraphs. The agent cites by whole-book passage number, "(ch 7 ¶128)" or "(¶176–177, ¶180)";
 * each citation is shown as the reader's places, "(ch 9 · 16/39–17/39, ch 9 · 20/39)", each a button that
 * opens the passage. */
function AnswerText({ text, onPassage }) {
  return text.split(/\n\s*\n/).map((para, i) => (
    <p key={i}>
      {para.split(CITES).map((part, j) => (j % 2 === 0 ? part : <Citation key={j} text={part} onPassage={onPassage} />))}
    </p>
  ));
}

function Citation({ text, onPassage }) {
  const place = usePlace();
  // Each ¶N, and each range end "–N" that comes straight after one.
  const items = [];
  for (const m of text.matchAll(/¶\s*(\d+)|([–—-])\s*¶?\s*(\d+)/g)) {
    const last = items[items.length - 1];
    if (m[1]) items.push({ order: Number(m[1]), rangeEnd: false, at: m.index + m[0].length });
    else if (last && /^\s*$/.test(text.slice(last.at, m.index))) items.push({ order: Number(m[3]), rangeEnd: true, at: m.index + m[0].length });
  }
  if (!items.length) return text;
  return (
    <span className="cites">
      (
      {items.map((it, k) => {
        const p = place(it.order);
        const prev = k > 0 ? place(items[k - 1].order) : null;
        const label = it.rangeEnd && prev?.chapter === p.chapter ? `${p.k}/${p.of}` : p.label;
        return (
          <span key={k}>
            {k > 0 && (it.rangeEnd ? "–" : ", ")}
            <button className="cite" onClick={(e) => { e.stopPropagation(); onPassage(it.order); }}
                    title={`Open chapter ${p.chapter}, passage ${p.k} of ${p.of}`}>{label}</button>
          </span>
        );
      })}
      )
    </span>
  );
}

/** Text with `backticked` commands shown as code. */
function Code({ text }) {
  return text.split(/`([^`]+)`/).map((bit, i) => (i % 2 ? <code key={i}>{bit}</code> : bit));
}

const cap = (s) => (s ? s.charAt(0).toUpperCase() + s.slice(1) : s);

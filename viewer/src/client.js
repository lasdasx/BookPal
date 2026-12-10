// The page's side of the worker: call(method, args) returns a promise of the result. And api(): requests to
// `bookpal serve`.

/** The book this page shows (?book=<slug>), or null for the library. */
export const BOOK = new URLSearchParams(location.search).get("book");

// A public copy asks for an access code before the chat answers. It comes from the link (?code=...), is kept
// in this browser, and goes to the server in a header. (The page's own code never holds it.)
const CODE_KEY = "bookpal.code";
const fromLink = new URLSearchParams(location.search).get("code");
if (fromLink) {
  localStorage.setItem(CODE_KEY, fromLink);
  const url = new URL(location.href);
  url.searchParams.delete("code");
  history.replaceState(null, "", url);
}
export const getCode = () => localStorage.getItem(CODE_KEY) ?? "";
export const setCode = (code) => localStorage.setItem(CODE_KEY, code.trim());
export const codeHeader = () => (getCode() ? { "X-Access-Code": getCode() } : {});

/** A JSON request to `bookpal serve`. Every POST carries X-BookPal, which pages from other sites cannot send. */
export async function api(path, { method = "GET", body, headers = {} } = {}) {
  const json = body !== undefined && !(body instanceof Blob);
  const res = await fetch(path, {
    method,
    headers: { ...codeHeader(), ...(method === "GET" ? {} : { "X-BookPal": "1" }), ...(json ? { "Content-Type": "application/json" } : {}), ...headers },
    body: json ? JSON.stringify(body) : body,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error ?? `the server answered ${res.status}`);
  return data;
}

const worker = new Worker(new URL("./worker.js", import.meta.url), { type: "module" });
const pending = new Map();
let next = 0;

const listeners = new Map();

worker.onmessage = ({ data: { id, result, error, event, state } }) => {
  if (event) {
    for (const f of listeners.get(event) ?? []) f(state);
    return;
  }
  const p = pending.get(id);
  pending.delete(id);
  if (!p) return;
  if (error) {
    const e = new Error(error.message ?? error.name);
    e.name = error.name;
    p.reject(e);
  } else p.resolve(result);
};

export function call(method, args) {
  const id = next++;
  return new Promise((resolve, reject) => {
    pending.set(id, { resolve, reject });
    worker.postMessage({ id, method, args });
  });
}

/** Hear the worker's `event` messages (now: "model", the embedding model's state). Returns an unsubscribe. */
export function listen(event, f) {
  if (!listeners.has(event)) listeners.set(event, new Set());
  listeners.get(event).add(f);
  return () => listeners.get(event).delete(f);
}

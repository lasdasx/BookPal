// The page's side of the worker: call(method, args) returns a promise of the result.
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

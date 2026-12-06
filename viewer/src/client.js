// The page's side of the worker: call(method, args) returns a promise of the result.
const worker = new Worker(new URL("./worker.js", import.meta.url), { type: "module" });
const pending = new Map();
let next = 0;

worker.onmessage = ({ data: { id, result, error } }) => {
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

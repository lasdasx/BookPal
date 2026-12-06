import { useEffect, useState } from "react";
import { call } from "./client.js";

/** Ask the worker; the latest args win, so a fast-moving bookmark never shows an older answer.
 * `args` null means: nothing to ask. */
export function useAsk(method, args) {
  const key = args == null ? null : JSON.stringify(args);
  const [state, setState] = useState({ data: null, error: null, key: null });
  useEffect(() => {
    if (key == null) return;
    let live = true;
    call(method, JSON.parse(key)).then(
      (data) => live && setState({ data, error: null, key }),
      (error) => live && setState({ data: null, error, key }));
    return () => { live = false; };
  }, [method, key]);
  if (key == null) return { data: null, error: null, loading: false };
  return { ...state, loading: state.key !== key };
}

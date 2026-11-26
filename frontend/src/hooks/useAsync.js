import { useCallback, useEffect, useRef, useState } from "react";
import { errorMessage } from "../services/api";

/** Load data once (and on demand). Returns { data, error, loading, reload }. */
export function useAsync(fn, deps = []) {
  // `key` identifies which inputs the current data belongs to. When the inputs change
  // (e.g. navigating /reports -> /reports/:id) React renders once BEFORE the effect
  // starts the new request; without this check that render would see stale
  // "loaded, data = null" state and pages would crash on data.something.
  const key = JSON.stringify(deps);
  const [state, setState] = useState({ data: null, error: null, loading: true, key });
  const alive = useRef(true);
  const run = useCallback(async () => {
    setState((s) => ({ ...s, loading: true, error: null, key }));
    try {
      const data = await fn();
      if (alive.current) setState({ data, error: null, loading: false, key });
    } catch (e) {
      if (alive.current) setState({ data: null, error: errorMessage(e), loading: false, key });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  useEffect(() => {
    alive.current = true;
    run();
    return () => {
      alive.current = false;
    };
  }, [run]);
  const stale = state.key !== key;
  return { data: stale ? null : state.data, error: stale ? null : state.error, loading: state.loading || stale, reload: run };
}

/** Poll `fn` every `interval` ms while `active` is true. */
export function usePolling(fn, { interval = 2500, active = true, deps = [] } = {}) {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const fnRef = useRef(fn);
  fnRef.current = fn;
  const tick = useCallback(async () => {
    try {
      const d = await fnRef.current();
      setData(d);
      setError(null);
      return d;
    } catch (e) {
      setError(errorMessage(e));
      return null;
    }
  }, []);
  useEffect(() => {
    if (!active) return undefined;
    let stop = false;
    let timer;
    const loop = async () => {
      await tick();
      if (!stop) timer = setTimeout(loop, interval);
    };
    loop();
    return () => {
      stop = true;
      clearTimeout(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [active, interval, tick, ...deps]);
  return { data, error, refresh: tick, setData };
}

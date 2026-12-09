import { useEffect, useRef, useState } from "react";

// Short-lived, bounded cache shared across simulator tab visits. Each key must
// include every parameter that changes the response. Only completed requests cache.
const TTL_MS = 60_000;
const MAX_ENTRIES = 128;
const cache = new Map<string, { data: unknown; expires: number }>();

function read<T>(key: string): T | null {
  const entry = cache.get(key);
  if (!entry) return null;
  if (entry.expires <= Date.now()) {
    cache.delete(key);
    return null;
  }
  cache.delete(key);
  cache.set(key, entry); // A hit updates recency without extending its expiry.
  return entry.data as T;
}

interface State<T> {
  key: string;
  data: T | null;
  error: string | null;
  loading: boolean;
}

/** Return cached selections immediately; abort requests when settings change.
 * Unlike useApi, never show the previous selection's data under new labels.
 * delayMs coalesces rapid slider changes without delaying cache hits.
 */
export function useCachedApi<T>(key: string, fn: (signal: AbortSignal) => Promise<T>, delayMs = 0, debounceKey: unknown = key) {
  const [state, setState] = useState<State<T>>({ key, data: null, error: null, loading: true });
  const [attempt, setAttempt] = useState(0);
  const previous = useRef({ key, debounceKey });

  useEffect(() => {
    // Initial loads, retries, and changes outside the debounced control start
    // immediately. Capture transitions in the effect, not during render.
    const delay = previous.current.key !== key && previous.current.debounceKey !== debounceKey ? delayMs : 0;
    previous.current = { key, debounceKey };
    const cached = read<T>(key);
    if (cached !== null) {
      setState({ key, data: cached, error: null, loading: false });
      return;
    }

    const controller = new AbortController();
    setState({ key, data: null, error: null, loading: true });
    const timer = setTimeout(() => {
      fn(controller.signal)
        .then((data) => {
          if (controller.signal.aborted) return;
          cache.delete(key);
          cache.set(key, { data, expires: Date.now() + TTL_MS });
          if (cache.size > MAX_ENTRIES) cache.delete(cache.keys().next().value!);
          setState({ key, data, error: null, loading: false });
        })
        .catch((error: unknown) => {
          if (controller.signal.aborted) return;
          setState({ key, data: null, error: error instanceof Error ? error.message : String(error), loading: false });
        });
    }, delay);

    return () => {
      clearTimeout(timer);
      controller.abort();
    };
    // The key completely describes fn's request; inline callbacks needn't refetch.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, delayMs, debounceKey, attempt]);

  const cached = read<T>(key);
  const current = cached !== null
    ? { data: cached, error: null, loading: false }
    : state.key === key ? state : { data: null, error: null, loading: true };

  const retry = () => {
    cache.delete(key);
    setState({ key, data: null, error: null, loading: true });
    setAttempt((n) => n + 1);
  };

  return { ...current, retry };
}

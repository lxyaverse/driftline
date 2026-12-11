/**
 * A small async hook.
 *
 * React Query would be overkill here: the API is cached server-side against
 * the warehouse build, there is no mutation to invalidate, and a dependency
 * that pulls its own runtime into the bundle works against the offline
 * requirement. What is needed is loading and error states that are always
 * handled and a request whose result is discarded if the inputs changed while
 * it was in flight.
 */

import { useCallback, useEffect, useRef, useState } from "react";

export interface AsyncState<T> {
  data: T | null;
  error: Error | null;
  loading: boolean;
  reload: () => void;
}

export function useAsync<T>(
  producer: () => Promise<T>,
  dependencies: unknown[],
  options: { enabled?: boolean } = {},
): AsyncState<T> {
  const enabled = options.enabled !== false;
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<Error | null>(null);
  const [loading, setLoading] = useState(enabled);
  const [nonce, setNonce] = useState(0);
  const generation = useRef(0);

  const reload = useCallback(() => setNonce((value) => value + 1), []);

  useEffect(() => {
    if (!enabled) {
      setLoading(false);
      return;
    }
    const current = ++generation.current;
    setLoading(true);
    setError(null);

    producer()
      .then((result) => {
        // Ignore a response that arrived after the inputs moved on.
        if (generation.current === current) {
          setData(result);
          setLoading(false);
        }
      })
      .catch((cause: unknown) => {
        if (generation.current === current) {
          setError(cause instanceof Error ? cause : new Error(String(cause)));
          setLoading(false);
        }
      });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...dependencies, nonce, enabled]);

  return { data, error, loading, reload };
}

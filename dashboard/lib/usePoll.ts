"use client";

import { useCallback, useEffect, useState } from "react";
import { getJSON } from "./api";

/** Fetch `path` from the API now and every `intervalMs` while the component is visible. */
export function usePoll<T>(path: string | null, intervalMs = 2000) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [version, setVersion] = useState(0);

  useEffect(() => {
    if (!path) return;
    let alive = true;
    const tick = () =>
      getJSON<T>(path)
        .then((d) => {
          if (alive) {
            setData(d);
            setError(null);
          }
        })
        .catch((e: unknown) => {
          if (alive) setError(e instanceof Error ? e.message : String(e));
        });
    tick();
    const id = setInterval(tick, intervalMs);
    return () => {
      alive = false;
      clearInterval(id);
    };
  }, [path, intervalMs, version]);

  const refresh = useCallback(() => setVersion((v) => v + 1), []);
  return { data, error, refresh };
}

"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./api";

type Query = Record<string, string | number | boolean | null | undefined>;

export interface ApiState<T> {
  data: T | undefined;
  error: string | null;
  loading: boolean;
  reload: () => void;
}

/** Fetches `path` (with `query`) and refetches whenever either changes. Pass null to skip.
 *  The previous data stays visible while a new request is in flight. */
export function useApi<T>(path: string | null, query?: Query): ApiState<T> {
  const [tick, setTick] = useState(0);
  const key = path === null ? null : `${path}|${JSON.stringify(query ?? {})}#${tick}`;
  const [settled, setSettled] = useState<{ key: string | null; data: T | undefined; error: string | null }>({ key: null, data: undefined, error: null });

  useEffect(() => {
    if (key === null || path === null) return;
    const ctrl = new AbortController();
    api<T>(path, { query, signal: ctrl.signal })
      .then((d) => setSettled({ key, data: d, error: null }))
      .catch((e: Error) => {
        if (e.name !== "AbortError") setSettled((s) => ({ key, data: s.data, error: e.message }));
      });
    return () => ctrl.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps -- `key` already encodes path, query and tick
  }, [key]);

  const reload = useCallback(() => setTick((t) => t + 1), []);
  return { data: settled.data, error: settled.error, loading: key !== null && settled.key !== key, reload };
}

/** Calls `reset` during render whenever `trigger` changes: React's pattern for adjusting state
 *  when a prop changes, without an extra effect-driven render. */
export function useResetOn(trigger: unknown, reset: () => void) {
  const [prev, setPrev] = useState(trigger);
  if (!Object.is(prev, trigger)) {
    setPrev(trigger);
    reset();
  }
}

/** Page number that returns to 1 whenever `filters` change. */
export function usePage(filters: unknown): [number, (page: number) => void] {
  const k = JSON.stringify(filters);
  const [state, setState] = useState({ k, page: 1 });
  return [state.k === k ? state.page : 1, (page: number) => setState({ k, page })];
}

export function useDebounced<T>(value: T, ms = 300): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const id = setTimeout(() => setV(value), ms);
    return () => clearTimeout(id);
  }, [value, ms]);
  return v;
}

/** Runs a mutation, tracking busy/error state. */
export function useMutation() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  const run = useCallback(async <T,>(fn: () => Promise<T>): Promise<T | undefined> => {
    setBusy(true);
    setError(null);
    try {
      return await fn();
    } catch (e) {
      if (mounted.current) setError((e as Error).message);
      return undefined;
    } finally {
      if (mounted.current) setBusy(false);
    }
  }, []);
  return { busy, error, setError, run };
}

import * as React from "react";
import { useSearchParams } from "react-router-dom";

export function useDebounced<T>(value: T, ms = 300): T {
  const [v, setV] = React.useState(value);
  React.useEffect(() => {
    const t = setTimeout(() => setV(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return v;
}

/**
 * Filters kept in the URL search params (bookmarkable, survive reload). Setting a value to
 * "" / null / undefined removes it. Changing any filter resets `offset` unless it is the key.
 */
export function useUrlState<K extends string>(keys: readonly K[]) {
  const [params, setParams] = useSearchParams();
  const values = React.useMemo(() => {
    const o = {} as Record<K, string | undefined>;
    keys.forEach((k) => {
      o[k] = params.get(k) ?? undefined;
    });
    return o;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [params, keys.join("|")]);
  const set = React.useCallback(
    (patch: Partial<Record<K | "offset", string | number | null | undefined>>) => {
      setParams(
        (prev) => {
          const next = new URLSearchParams(prev);
          Object.entries(patch).forEach(([k, v]) => {
            if (v === undefined || v === null || v === "") next.delete(k);
            else next.set(k, String(v));
          });
          if (!("offset" in patch)) next.delete("offset");
          return next;
        },
        { replace: true },
      );
    },
    [setParams],
  );
  return [values, set] as const;
}

/** Overlay param helpers: `?voucher=<id>` etc. */
export function useOverlayParam(name: string) {
  const [params, setParams] = useSearchParams();
  const value = params.get(name);
  const open = React.useCallback(
    (id: string) =>
      setParams((p) => {
        const n = new URLSearchParams(p);
        n.set(name, id);
        return n;
      }),
    [name, setParams],
  );
  const close = React.useCallback(
    () =>
      setParams((p) => {
        const n = new URLSearchParams(p);
        n.delete(name);
        return n;
      }),
    [name, setParams],
  );
  return [value, open, close] as const;
}

export function useKeySequence(map: Record<string, () => void>, enabled = true) {
  React.useEffect(() => {
    if (!enabled) return;
    let pending: string | null = null;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement | null;
      if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable))
        return;
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      if (pending === "g") {
        const fn = map[`g ${e.key}`];
        pending = null;
        clearTimeout(timer);
        if (fn) {
          e.preventDefault();
          fn();
        }
        return;
      }
      if (e.key === "g") {
        pending = "g";
        timer = setTimeout(() => (pending = null), 900);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
      clearTimeout(timer);
    };
  }, [map, enabled]);
}

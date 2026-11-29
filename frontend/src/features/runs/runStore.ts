/** Audit runs the user started in this browser, shown in the bottom-right run tray until dismissed. */
import { useSyncExternalStore } from "react";

export interface TrackedRun {
  runId: string;
  engagementId: string;
  label: string;
  startedAt: string;
  /** The finish toast was shown (survives reloads). */
  notified?: boolean;
}

const KEY = "arthai.trackedRuns";
const listeners = new Set<() => void>();

function read(): TrackedRun[] {
  try {
    return JSON.parse(sessionStorage.getItem(KEY) || "[]") as TrackedRun[];
  } catch {
    return [];
  }
}
let runs = read();

function save() {
  try {
    sessionStorage.setItem(KEY, JSON.stringify(runs));
  } catch {
    /* ignore */
  }
  listeners.forEach((l) => l());
}

export function trackRun(r: TrackedRun) {
  runs = [r, ...runs.filter((x) => x.runId !== r.runId)].slice(0, 5);
  save();
}

export function markNotified(runId: string) {
  runs = runs.map((r) => (r.runId === runId ? { ...r, notified: true } : r));
  save();
}

export function dismissRun(runId: string) {
  runs = runs.filter((r) => r.runId !== runId);
  save();
}

export function useTrackedRuns(): TrackedRun[] {
  return useSyncExternalStore(
    (cb) => {
      listeners.add(cb);
      return () => listeners.delete(cb);
    },
    () => runs,
  );
}

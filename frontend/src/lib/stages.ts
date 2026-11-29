/**
 * Stage → page map and status derivation (FRONTEND_PLAN §6.2). The list of stages always comes
 * from the API; this map only says where a KNOWN stage's results are shown.
 */
import type { StageStatus } from "@/api/types";
import type { StepState } from "@/components/data/display";

export const STAGE_PAGES: Record<string, string> = {
  "m4.trial_balance": "books/tb?view=run",
  "m4.opening_balances": "procedures/opening",
  "m4.inventory": "procedures/stock",
  "m4.party_balances": "procedures/parties",
  "m5.mapping_review": "mapping",
  "m6.scrutiny": "procedures/scrutiny",
  "m7.jet": "procedures/jet",
  "m8.statements": "statements/bs",
  "m9.gst": "tax/gst/data",
  "m10.tds": "tax/tds/overview",
  "m10.credits": "tax/tds/credits",
  "m11.form3cd": "tax/form3cd",
};

/** Hidden from the rail (shown in Runs only). */
export const HIDDEN_STAGES = new Set(["framework.selftest", "manual.leads"]);

export function stagePage(engagementId: string, stageKey: string): string {
  const p = STAGE_PAGES[stageKey];
  return p ? `/e/${engagementId}/${p}` : `/e/${engagementId}/runs`;
}

/** Module label from a stage key, e.g. "m6.scrutiny" -> "M6". */
export const moduleOf = (stageKey: string) => stageKey.split(".")[0].toUpperCase();

export function openHighMedium(st: StageStatus | undefined): number {
  if (!st?.head) return 0;
  const c = st.head.finding_counts || {};
  return (c.high ?? 0) + (c.medium ?? 0);
}

export function stageState(st: StageStatus | undefined): StepState {
  if (!st) return "todo";
  if (st.running) return "running";
  if (!st.head) return "todo";
  if (st.stale) return "stale";
  return "done";
}

/** Combine several stages (e.g. TDS = m10.tds + m10.credits): worst state wins. */
export function combinedState(statuses: (StageStatus | undefined)[]): StepState {
  const states = statuses.filter(Boolean).map(stageState);
  if (!states.length) return "todo";
  for (const s of ["running", "stale", "attention"] as StepState[]) if (states.includes(s)) return s;
  if (states.every((s) => s === "done")) return "done";
  if (states.some((s) => s === "done")) return "progress";
  return "todo";
}

/** Topologically order stage keys by depends_on (stable by key). */
export function orderStages<T extends { key?: string; stage_key?: string; depends_on: string[] }>(stages: T[]): T[] {
  const keyOf = (s: T) => (s.key ?? s.stage_key) as string;
  const byKey = new Map(stages.map((s) => [keyOf(s), s]));
  const out: T[] = [];
  const seen = new Set<string>();
  const visit = (k: string) => {
    if (seen.has(k)) return;
    seen.add(k);
    const s = byKey.get(k);
    if (!s) return;
    s.depends_on.forEach(visit);
    out.push(s);
  };
  [...byKey.keys()].sort().forEach(visit);
  return out;
}

/** All transitive dependencies of a set of stages. */
export function withDependencies(keys: string[], stages: { key: string; depends_on: string[] }[]): string[] {
  const byKey = new Map(stages.map((s) => [s.key, s]));
  const out = new Set<string>();
  const visit = (k: string) => {
    if (out.has(k)) return;
    out.add(k);
    byKey.get(k)?.depends_on.forEach(visit);
  };
  keys.forEach(visit);
  return [...out];
}

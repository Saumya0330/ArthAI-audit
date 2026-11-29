/**
 * Query keys: shape [area, engagementId, ...params] (FRONTEND_PLAN §6.5). Invalidation in the
 * mutation hooks targets these prefixes.
 */
export const qk = {
  me: ["me"] as const,
  dashboard: ["dashboard"] as const,
  firmUsers: ["firm-users"] as const,
  engagementList: (p: object) => ["engagement-list", p] as const,
  clients: (p: object) => ["clients", p] as const,
  client: (id: string) => ["client", id] as const,
  reference: (name: string) => ["reference", name] as const,

  engagement: (e: string) => ["engagement", e] as const,
  readiness: (e: string) => ["readiness", e] as const,
  profile: (e: string) => ["profile", e] as const,
  members: (e: string) => ["members", e] as const,
  inputs: (e: string) => ["inputs", e] as const,
  inputDefs: (e: string) => ["input-defs", e] as const,
  inputHistory: (e: string, key: string) => ["inputs", e, "history", key] as const,
  stageStatus: (e: string) => ["stage-status", e] as const,
  uploads: (e: string) => ["uploads", e] as const,
  jobs: (e: string) => ["jobs", e] as const,
  job: (id: string) => ["job", id] as const,
  jobReport: (id: string) => ["job", id, "report"] as const,
  issues: (id: string, p: object) => ["job", id, "issues", p] as const,
  snapshots: (e: string) => ["snapshots", e] as const,
  explorer: (e: string, ...rest: unknown[]) => ["explorer", e, ...rest] as const,
  runs: (e: string, p?: object) => ["runs", e, p ?? {}] as const,
  run: (id: string) => ["run", id] as const,
  runOutput: (runId: string, ...rest: unknown[]) => ["run-output", runId, ...rest] as const,
  findings: (e: string, p?: object) => ["findings", e, p ?? {}] as const,
  finding: (id: string, p?: object) => ["finding", id, p ?? {}] as const,
  mapping: (e: string) => ["mapping", e] as const,
  mappingVersions: (e: string) => ["mapping", e, "versions"] as const,
  mappingVersion: (id: string) => ["mapping-version", id] as const,
  mappingEntries: (id: string, p: object) => ["mapping-version", id, "entries", p] as const,
  fsAdjustments: (e: string, p?: object) => ["fs-adjustments", e, p ?? {}] as const,
  portalFiles: (e: string) => ["portal-files", e] as const,
  tdsFiles: (e: string) => ["tds-files", e] as const,
  form3cd: (e: string) => ["form3cd", e] as const,
  clause: (e: string, c: string) => ["form3cd", e, "clause", c] as const,
  particulars: (e: string) => ["form3cd", e, "particulars"] as const,
  review: (e: string) => ["review", e] as const,
  reviewNotes: (e: string, p?: object) => ["review", e, "notes", p ?? {}] as const,
  exports: (e: string) => ["exports", e] as const,
  exportJob: (id: string) => ["export-job", id] as const,
  suggestions: (e: string, p?: object) => ["suggestions", e, p ?? {}] as const,
  agentRuns: (e: string) => ["agent-runs", e] as const,
  savedQueries: (e: string) => ["saved-queries", e] as const,
  reviewOrder: (e: string) => ["review-order", e] as const,
  aiSettings: ["ai-settings"] as const,
  aiUsage: (p: object) => ["ai-usage", p] as const,
  library: (name: string, p?: object) => ["library", name, p ?? {}] as const,
  firmProfile: ["firm-profile"] as const,
  firmMembers: ["firm-members"] as const,
};

/** Polling interval: 2 s doubling to a 10 s maximum (FRONTEND_PLAN §6.5). */
export function backoffInterval(dataUpdateCount: number): number {
  return Math.min(10_000, 2_000 * 2 ** Math.min(3, Math.floor(dataUpdateCount / 3)));
}

export const REFERENCE_STALE = 60 * 60 * 1000; // 1 h for stages, constitutions, states, taxonomy, tags, catalogue

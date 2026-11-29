/** Gate / error code → message + fix link (FRONTEND_PLAN §6.4). */
export interface GateFix {
  message: string;
  action: string;
  to?: string;
  kind: "link" | "run" | "contact" | "none";
  /** For EXPORT_STAGE_* errors: the stage to preselect in the run dialog. */
  stageKey?: string;
}

/** Pull an input key like `fs.entity_level` out of a gate message. */
export function inputKeyFrom(message: string): string | null {
  // Backend wording: "m8.statements: input 'fs.entity_level' has no value"
  const quoted = /input\s+['`"]([^'`"]+)['`"]/i.exec(message);
  if (quoted) return quoted[1];
  const keys = message.match(/[a-z][a-z0-9_]*\.[a-z0-9_.]*[a-z0-9_]/gi) ?? [];
  const nonStage = keys.filter((k) => !/^(m\d+|framework|manual)\./i.test(k));
  return nonStage[nonStage.length - 1] ?? null;
}

function stageKeyFrom(message: string): string | undefined {
  const m = /\b(m\d+\.[a-z_0-9]+|framework\.[a-z_]+)\b/.exec(message);
  return m ? m[1] : undefined;
}

export function gateFix(code: string, message: string, engagementId: string, latestJobId?: string | null): GateFix {
  const e = `/e/${engagementId}`;
  const c = code || "";
  if (c === "ENGAGEMENT_LOCKED")
    return { message: message || "Engagement is signed off", action: "Open review", to: `${e}/review`, kind: "link" };
  if (c === "SNAPSHOT_WARNINGS_OPEN" || c === "READINESS_WARNINGS_DISPOSITIONED")
    return {
      message: message || "Acknowledge data warnings",
      action: "Review issues",
      to: latestJobId ? `${e}/data/jobs/${latestJobId}` : `${e}/data`,
      kind: "link",
    };
  if (c === "SNAPSHOT_MISSING" || c === "READINESS_SNAPSHOT_ACTIVE")
    return {
      message: message || "Upload and activate Tally data",
      action: "Open Tally data",
      to: `${e}/data`,
      kind: "link",
    };
  if (c.startsWith("READINESS_"))
    return { message, action: "Open readiness", to: `${e}/setup/readiness`, kind: "link" };
  if (c === "STAGE_REQUIREMENT_MAPPING_VERSION" || c === "STAGE_REQUIREMENT_MAPPING_COVERAGE")
    return {
      message: message || "Approve a ledger mapping covering all ledgers",
      action: "Open mapping",
      to: `${e}/mapping`,
      kind: "link",
    };
  if (c === "STAGE_REQUIREMENT_INPUT" || c === "STAGE_REQUIREMENT_INPUTS") {
    const key = inputKeyFrom(message);
    return {
      message,
      action: "Enter input",
      to: key ? `${e}/inputs?focus=${encodeURIComponent(key)}` : `${e}/inputs`,
      kind: "link",
    };
  }
  if (c.startsWith("STAGE_REQUIREMENT_")) return { message, action: "Open inputs", to: `${e}/inputs`, kind: "link" };
  if (c === "RUN_IN_PROGRESS")
    return { message: message || "A run is already in progress", action: "Open runs", to: `${e}/runs`, kind: "link" };
  if (c.startsWith("RULE_PACK_") || c === "STAGE_UNKNOWN") return { message, action: "", kind: "contact" };
  if (c === "EXPORT_STAGE_MISSING" || c === "EXPORT_STAGE_STALE")
    return {
      message: message || "Run or re-run the stage",
      action: c === "EXPORT_STAGE_MISSING" ? "Run it" : "Re-run it",
      kind: "run",
      stageKey: stageKeyFrom(message),
    };
  if (c === "TRANSITION_CONDITION") return { message, action: "Open review", to: `${e}/review`, kind: "link" };
  return { message, action: "", kind: "none" };
}

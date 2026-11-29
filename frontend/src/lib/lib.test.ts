import { describe, expect, it } from "vitest";
import { enumEntry, enumLabel } from "./enums";
import { gateFix, inputKeyFrom } from "./gateFix";
import { normaliseError } from "@/api/errors";
import { combinedState, orderStages, stageState, withDependencies } from "./stages";
import type { StageStatus } from "@/api/types";

describe("enums", () => {
  it("returns labels and tones", () => {
    expect(enumEntry("severity", "high")).toEqual({ label: "High", tone: "danger" });
    expect(enumLabel("rulePack", "it1961")).toBe("IT Act 1961");
  });
  it("falls back to a humanised label for unknown values", () => {
    expect(enumEntry("findingStatus", "under_query")).toEqual({ label: "Under query", tone: "neutral" });
    expect(enumLabel("severity", null)).toBe("–");
  });
});

describe("gateFix", () => {
  const e = "E1";
  it("maps readiness and snapshot codes", () => {
    expect(gateFix("READINESS_PROFILE", "Answer the profile", e).to).toBe("/e/E1/setup/readiness");
    expect(gateFix("SNAPSHOT_MISSING", "", e).to).toBe("/e/E1/data");
    expect(gateFix("SNAPSHOT_WARNINGS_OPEN", "", e, "J9").to).toBe("/e/E1/data/jobs/J9");
    expect(gateFix("ENGAGEMENT_LOCKED", "", e).to).toBe("/e/E1/review");
    expect(gateFix("RUN_IN_PROGRESS", "", e).to).toBe("/e/E1/runs");
  });
  it("maps mapping and input requirements", () => {
    expect(gateFix("STAGE_REQUIREMENT_MAPPING_COVERAGE", "", e).to).toBe("/e/E1/mapping");
    expect(gateFix("STAGE_REQUIREMENT_INPUTS", "m8.statements: input 'fs.entity_level' has no value", e).to).toBe(
      "/e/E1/inputs?focus=fs.entity_level",
    );
    expect(gateFix("STAGE_REQUIREMENT_TDS_TURNOVER", "x", e).to).toBe("/e/E1/inputs");
  });
  it("offers a run for export stage errors and no link for pack errors", () => {
    const f = gateFix("EXPORT_STAGE_STALE", "Stage m8.statements is stale", e);
    expect(f.kind).toBe("run");
    expect(f.stageKey).toBe("m8.statements");
    expect(gateFix("RULE_PACK_NOT_LOADED", "x", e).kind).toBe("contact");
  });
  it("extracts input keys", () => {
    expect(inputKeyFrom("Missing required input `tds.preceding_year_turnover`")).toBe("tds.preceding_year_turnover");
  });
});

describe("normaliseError", () => {
  it("handles {detail, errors[]}", () => {
    const err = normaliseError(422, {
      detail: "Validation failed",
      errors: [{ code: "PAN_FORMAT", field: "pan", message: "Bad PAN" }],
    });
    expect(err.detail).toBe("Validation failed");
    expect(err.forField("pan")[0].code).toBe("PAN_FORMAT");
  });
  it("handles FastAPI detail arrays", () => {
    const err = normaliseError(422, { detail: [{ loc: ["body", "email"], msg: "field required", type: "missing" }] });
    expect(err.fieldErrors).toEqual([{ code: "missing", field: "email", message: "field required" }]);
    expect(err.detail).toContain("email");
  });
  it("handles M13 {detail, code}", () => {
    const err = normaliseError(403, { detail: "AI is off", code: "LLMDisabled" });
    expect(err.code).toBe("LLMDisabled");
  });
  it("falls back to a status message", () => {
    expect(normaliseError(503, null).detail).toBe("The server is busy. Try again.");
  });
});

const st = (p: Partial<StageStatus>): StageStatus => ({
  stage_key: "m4.trial_balance",
  module: "M4",
  title: "TB",
  depends_on: [],
  head: null,
  stale: false,
  stale_reasons: [],
  running: false,
  newer_rule_pack_available: false,
  ...p,
});

describe("stages", () => {
  const head = { audit_run_id: "r", finished_at: null, finding_counts: {} };
  it("derives item state", () => {
    expect(stageState(undefined)).toBe("todo");
    expect(stageState(st({}))).toBe("todo");
    expect(stageState(st({ running: true }))).toBe("running");
    expect(stageState(st({ head, stale: true }))).toBe("stale");
    expect(stageState(st({ head }))).toBe("done");
    expect(combinedState([st({ head }), st({})])).toBe("progress");
  });
  it("orders by dependencies and expands them", () => {
    const stages = [
      { key: "b", depends_on: ["a"] },
      { key: "a", depends_on: [] },
      { key: "c", depends_on: ["b"] },
    ];
    expect(orderStages(stages).map((s) => s.key)).toEqual(["a", "b", "c"]);
    expect(withDependencies(["c"], stages).sort()).toEqual(["a", "b", "c"]);
  });
});

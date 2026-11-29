import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, unwrap } from "@/api/client";
import { backoffInterval, qk, REFERENCE_STALE } from "@/api/queryKeys";
import type { AuditRun, Page, Stage, StageStatus } from "@/api/types";

export const TERMINAL_RUN = new Set(["completed", "partial", "failed", "cancelled"]);

export function useStages() {
  return useQuery({
    queryKey: qk.reference("stages"),
    queryFn: () => unwrap<Stage[]>(api.GET("/api/v1/stages")),
    staleTime: REFERENCE_STALE,
  });
}

export function useStageStatus(engagementId: string | undefined) {
  return useQuery({
    queryKey: qk.stageStatus(engagementId ?? ""),
    queryFn: () =>
      unwrap<{ stages: StageStatus[] }>(
        api.GET("/api/v1/engagements/{engagement_id}/stage-status", {
          params: { path: { engagement_id: engagementId! } },
        }),
      ),
    enabled: !!engagementId,
    refetchInterval: (q) => (q.state.data?.stages.some((s) => s.running) ? 15_000 : false),
  });
}

/** Head run id of a stage (for run-pinned pages). */
export function useStageHead(engagementId: string, stageKey: string) {
  const q = useStageStatus(engagementId);
  const st = q.data?.stages.find((s) => s.stage_key === stageKey);
  return { ...q, status: st, runId: st?.head?.audit_run_id ?? null };
}

export function useRuns(engagementId: string, p: { limit?: number; offset?: number } = {}) {
  return useQuery({
    queryKey: qk.runs(engagementId, p),
    queryFn: () =>
      unwrap<Page<AuditRun>>(
        api.GET("/api/v1/engagements/{engagement_id}/audit-runs", {
          params: { path: { engagement_id: engagementId }, query: p },
        }),
      ),
    placeholderData: keepPreviousData,
  });
}

export function useRun(runId: string | undefined, poll = true) {
  return useQuery({
    queryKey: qk.run(runId ?? ""),
    queryFn: () => unwrap<AuditRun>(api.GET("/api/v1/audit-runs/{run_id}", { params: { path: { run_id: runId! } } })),
    enabled: !!runId,
    refetchInterval: (q) =>
      poll && q.state.data && !TERMINAL_RUN.has(q.state.data.status) ? backoffInterval(q.state.dataUpdateCount) : false,
  });
}

/** Invalidate everything a finished run can change (FRONTEND_PLAN §6.5). */
export function useInvalidateAfterRun() {
  const qc = useQueryClient();
  return (engagementId: string) => {
    for (const key of [
      qk.stageStatus(engagementId),
      ["findings", engagementId],
      ["run-output"],
      qk.review(engagementId),
      ["runs", engagementId],
      qk.form3cd(engagementId),
      qk.dashboard,
    ]) {
      void qc.invalidateQueries({ queryKey: key });
    }
  };
}

export function useStartRun(engagementId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { stages: string[]; include_dependencies: boolean }) =>
      unwrap<{ audit_run_id: string; stages_planned: string[] }>(
        api.POST("/api/v1/engagements/{engagement_id}/audit-runs", {
          params: { path: { engagement_id: engagementId } },
          body: body as never,
        }),
      ),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: qk.stageStatus(engagementId) });
      void qc.invalidateQueries({ queryKey: ["runs", engagementId] });
    },
  });
}

export function useCancelRun() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (runId: string) =>
      unwrap<AuditRun>(api.POST("/api/v1/audit-runs/{run_id}/cancel", { params: { path: { run_id: runId } } })),
    onSuccess: (r) => void qc.invalidateQueries({ queryKey: qk.run(r.id) }),
  });
}

export function useReproduceRun(engagementId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (runId: string) =>
      unwrap<{ audit_run_id: string }>(
        api.POST("/api/v1/audit-runs/{run_id}/reproduce", { params: { path: { run_id: runId } } }),
      ),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["runs", engagementId] }),
  });
}

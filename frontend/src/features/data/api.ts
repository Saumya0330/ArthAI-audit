import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, unwrap } from "@/api/client";
import { uploadFile } from "@/api/download";
import { backoffInterval, qk } from "@/api/queryKeys";
import type {
  BulkResult,
  IngestionJob,
  IngestionReport,
  Issue,
  Page,
  Snapshot,
  SnapshotDiff,
  UploadListItem,
  UploadResult,
} from "@/api/types";

export const TERMINAL_JOB = new Set(["completed", "failed"]);
export const JOB_STEPS = [
  "queued",
  "parsing",
  "staging",
  "resolving",
  "loading",
  "aggregating",
  "checking",
  "completed",
] as const;

const ep = (engagement_id: string) => ({ params: { path: { engagement_id } } });

export function useUploads(id: string, p: { limit?: number; offset?: number } = {}) {
  return useQuery({
    queryKey: [...qk.uploads(id), p],
    queryFn: () =>
      unwrap<Page<UploadListItem>>(
        api.GET("/api/v1/engagements/{engagement_id}/uploads", { params: { path: { engagement_id: id }, query: p } }),
      ),
    placeholderData: keepPreviousData,
    refetchInterval: (q) =>
      q.state.data?.items.some(
        (u) => u.status === "ingesting" || (u.latest_job && !TERMINAL_JOB.has(u.latest_job.status)),
      )
        ? 4000
        : false,
  });
}

export function useJobs(id: string, p: { limit?: number; offset?: number } = {}) {
  return useQuery({
    queryKey: [...qk.jobs(id), p],
    queryFn: () =>
      unwrap<Page<IngestionJob>>(
        api.GET("/api/v1/engagements/{engagement_id}/ingestion-jobs", {
          params: { path: { engagement_id: id }, query: p },
        }),
      ),
    placeholderData: keepPreviousData,
  });
}

export function useJob(jobId: string | undefined) {
  return useQuery({
    queryKey: qk.job(jobId ?? ""),
    queryFn: () =>
      unwrap<IngestionJob>(api.GET("/api/v1/ingestion-jobs/{job_id}", { params: { path: { job_id: jobId! } } })),
    enabled: !!jobId,
    refetchInterval: (q) =>
      q.state.data && TERMINAL_JOB.has(q.state.data.status) ? false : backoffInterval(q.state.dataUpdateCount),
  });
}

export function useJobReport(jobId: string | undefined, enabled: boolean) {
  return useQuery({
    queryKey: qk.jobReport(jobId ?? ""),
    queryFn: () =>
      unwrap<IngestionReport>(
        api.GET("/api/v1/ingestion-jobs/{job_id}/report", { params: { path: { job_id: jobId! } } }),
      ),
    enabled: !!jobId && enabled,
  });
}

export function useIssues(jobId: string, p: { severity?: string; code?: string }) {
  return useQuery({
    queryKey: qk.issues(jobId, p),
    queryFn: () =>
      unwrap<Issue[]>(
        api.GET("/api/v1/ingestion-jobs/{job_id}/issues", {
          params: { path: { job_id: jobId }, query: { ...p, limit: 5000 } },
        }),
      ),
    placeholderData: keepPreviousData,
  });
}

export function useSnapshots(id: string) {
  return useQuery({
    queryKey: qk.snapshots(id),
    queryFn: () => unwrap<Snapshot[]>(api.GET("/api/v1/engagements/{engagement_id}/snapshots", ep(id))),
  });
}

export function useSnapshotDiff(a: string | null, b: string | null) {
  return useQuery({
    queryKey: ["snapshot-diff", a, b],
    queryFn: () =>
      unwrap<SnapshotDiff>(api.GET("/api/v1/snapshots/{a}/diff/{b}", { params: { path: { a: a!, b: b! } } })),
    enabled: !!a && !!b,
  });
}

/** Everything that depends on the loaded data (FRONTEND_PLAN §6.5). */
export function useInvalidateData() {
  const qc = useQueryClient();
  return (id: string) => {
    for (const k of [
      qk.uploads(id),
      qk.jobs(id),
      qk.snapshots(id),
      qk.readiness(id),
      qk.stageStatus(id),
      ["explorer", id],
      qk.mapping(id),
      qk.dashboard,
      ["engagement-list"],
    ])
      void qc.invalidateQueries({ queryKey: k });
  };
}

export const uploadTally = (id: string, file: File, onProgress?: (f: number) => void, signal?: AbortSignal) =>
  uploadFile<UploadResult>(`/api/v1/engagements/${id}/uploads`, file, { onProgress, signal });

export function useIngest(id: string) {
  const inv = useInvalidateData();
  return useMutation({
    mutationFn: ({ fileId, force }: { fileId: string; force?: boolean }) =>
      unwrap<{ job_id: string }>(
        api.POST("/api/v1/uploads/{file_id}/ingest", {
          params: { path: { file_id: fileId } },
          body: (force ? { force: true } : {}) as never,
        }),
      ),
    onSuccess: () => inv(id),
  });
}

export function useActivateSnapshot(id: string) {
  const inv = useInvalidateData();
  return useMutation({
    mutationFn: (snapshotId: string) =>
      unwrap<Snapshot>(
        api.POST("/api/v1/snapshots/{snapshot_id}/activate", { params: { path: { snapshot_id: snapshotId } } }),
      ),
    onSuccess: () => inv(id),
  });
}

export function useDisposition(id: string, jobId: string) {
  const qc = useQueryClient();
  const after = () => {
    void qc.invalidateQueries({ queryKey: ["job", jobId, "issues"] });
    void qc.invalidateQueries({ queryKey: qk.readiness(id) });
    void qc.invalidateQueries({ queryKey: qk.dashboard });
  };
  const one = useMutation({
    mutationFn: ({ issueId, disposition, note }: { issueId: string; disposition: string; note?: string }) =>
      unwrap<Issue>(
        api.POST("/api/v1/ingestion-issues/{issue_id}/disposition", {
          params: { path: { issue_id: issueId } },
          body: { disposition, note } as never,
        }),
      ),
    onSuccess: after,
  });
  const bulk = useMutation({
    mutationFn: (body: {
      issue_ids?: string[];
      filter?: { severity?: string; code?: string };
      disposition: string;
      note?: string;
    }) =>
      unwrap<BulkResult>(
        api.POST("/api/v1/ingestion-jobs/{job_id}/issues/bulk-disposition", {
          params: { path: { job_id: jobId } },
          body: body as never,
        }),
      ),
    onSuccess: after,
  });
  return { one, bulk };
}

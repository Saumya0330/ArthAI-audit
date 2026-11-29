import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, unwrap } from "@/api/client";
import { backoffInterval, qk } from "@/api/queryKeys";
import type { ExportJob } from "@/api/types";

export const TERMINAL_EXPORT = new Set(["completed", "failed"]);

export function useExports(id: string) {
  return useQuery({
    queryKey: qk.exports(id),
    queryFn: () =>
      unwrap<ExportJob[] | { items: ExportJob[] }>(
        api.GET("/api/v1/engagements/{engagement_id}/exports", { params: { path: { engagement_id: id } } }),
      ),
    select: (d) => (Array.isArray(d) ? d : d.items),
    refetchInterval: (q) => {
      const d = q.state.data;
      const items = d ? (Array.isArray(d) ? d : d.items) : [];
      return items.some((j) => !TERMINAL_EXPORT.has(j.status)) ? backoffInterval(q.state.dataUpdateCount) : false;
    },
  });
}

export function useExportJob(jobId: string | undefined) {
  return useQuery({
    queryKey: qk.exportJob(jobId ?? ""),
    queryFn: () => unwrap<ExportJob>(api.GET("/api/v1/export-jobs/{job_id}", { params: { path: { job_id: jobId! } } })),
    enabled: !!jobId,
    refetchInterval: (q) =>
      q.state.data && TERMINAL_EXPORT.has(q.state.data.status) ? false : backoffInterval(q.state.dataUpdateCount),
  });
}

export function useStartExport(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { type: string; options?: Record<string, unknown> }) =>
      unwrap<{ export_job_id: string; status: string; draft: boolean }>(
        api.POST("/api/v1/engagements/{engagement_id}/exports", {
          params: { path: { engagement_id: id } },
          body: body as never,
        }),
      ),
    onSuccess: () => void qc.invalidateQueries({ queryKey: qk.exports(id) }),
  });
}

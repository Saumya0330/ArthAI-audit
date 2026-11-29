import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, unwrap } from "@/api/client";
import { qk } from "@/api/queryKeys";
import type { BulkResult, Finding, FindingDetail, Page, ReviewOrder } from "@/api/types";

import type { paths } from "@/api/schema";

/** Query filters, typed from the generated OpenAPI schema. */
export type FindingFilters = NonNullable<
  paths["/api/v1/engagements/{engagement_id}/findings"]["get"]["parameters"]["query"]
>;

export function useFindings(id: string, f: FindingFilters, enabled = true) {
  return useQuery({
    queryKey: qk.findings(id, f),
    queryFn: () =>
      unwrap<Page<Finding>>(
        api.GET("/api/v1/engagements/{engagement_id}/findings", { params: { path: { engagement_id: id }, query: f } }),
      ),
    placeholderData: keepPreviousData,
    enabled,
  });
}

export function useFinding(findingId: string | null, p: { evidence_offset?: number; evidence_limit?: number } = {}) {
  return useQuery({
    queryKey: qk.finding(findingId ?? "", p),
    queryFn: () =>
      unwrap<FindingDetail>(
        api.GET("/api/v1/findings/{finding_id}", { params: { path: { finding_id: findingId! }, query: p } }),
      ),
    enabled: !!findingId,
    placeholderData: keepPreviousData,
  });
}

export function useReviewOrder(id: string, enabled = true) {
  return useQuery({
    queryKey: qk.reviewOrder(id),
    queryFn: () =>
      unwrap<ReviewOrder>(
        api.GET("/api/v1/engagements/{engagement_id}/review-order", { params: { path: { engagement_id: id } } }),
      ),
    enabled,
    retry: false,
  });
}

/** Finding actions invalidate list, detail, stage-status counts and review (§6.5). */
export function useFindingMutations(id: string) {
  const qc = useQueryClient();
  const inv = () => {
    for (const k of [["findings", id], ["finding"], qk.stageStatus(id), qk.review(id), qk.dashboard])
      void qc.invalidateQueries({ queryKey: k });
  };
  return {
    transition: useMutation({
      mutationFn: ({
        findingId,
        body,
      }: {
        findingId: string;
        body: { to_status: string; conclusion?: string; note?: string };
      }) =>
        unwrap<Finding>(
          api.POST("/api/v1/findings/{finding_id}/transition", {
            params: { path: { finding_id: findingId } },
            body: body as never,
          }),
        ),
      onSuccess: inv,
    }),
    bulk: useMutation({
      mutationFn: (body: { finding_ids: string[]; to_status: string; conclusion?: string; note?: string }) =>
        unwrap<BulkResult>(api.POST("/api/v1/findings/bulk-transition", { body: body as never })),
      onSuccess: inv,
    }),
    comment: useMutation({
      mutationFn: ({ findingId, note }: { findingId: string; note: string }) =>
        unwrap<unknown>(
          api.POST("/api/v1/findings/{finding_id}/comments", {
            params: { path: { finding_id: findingId } },
            body: { note } as never,
          }),
        ),
      onSuccess: inv,
    }),
    assign: useMutation({
      mutationFn: ({ findingId, userId }: { findingId: string; userId: string | null }) =>
        unwrap<unknown>(
          api.POST("/api/v1/findings/{finding_id}/assign", {
            params: { path: { finding_id: findingId } },
            body: { user_id: userId } as never,
          }),
        ),
      onSuccess: inv,
    }),
  };
}

/** Valid transitions as implemented (contract §6A.1). */
export const TRANSITIONS: Record<string, { to: string; label: string; note: boolean; conclusion: boolean }[]> = {
  open: [
    { to: "investigating", label: "Start investigating", note: false, conclusion: false },
    { to: "escalated", label: "Escalate", note: true, conclusion: false },
  ],
  investigating: [
    { to: "escalated", label: "Escalate", note: true, conclusion: false },
    { to: "closed", label: "Close finding", note: true, conclusion: true },
  ],
  escalated: [{ to: "closed", label: "Close finding", note: true, conclusion: true }],
  closed: [{ to: "open", label: "Reopen", note: true, conclusion: false }],
};

export const TRANSITION_TOAST: Record<string, string> = {
  investigating: "Investigation started",
  escalated: "Finding escalated",
  closed: "Finding closed",
  open: "Finding reopened",
};

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, unwrap } from "@/api/client";
import { qk } from "@/api/queryKeys";
import type { ReviewDashboard, ReviewNote } from "@/api/types";

const ep = (engagement_id: string) => ({ params: { path: { engagement_id } } });

export function useReview(id: string) {
  return useQuery({
    queryKey: qk.review(id),
    queryFn: () => unwrap<ReviewDashboard>(api.GET("/api/v1/engagements/{engagement_id}/review", ep(id))),
  });
}

function useInvalidateReview(id: string) {
  const qc = useQueryClient();
  return () => {
    for (const k of [qk.review(id), qk.engagement(id), qk.stageStatus(id), qk.dashboard, ["engagement-list"]])
      void qc.invalidateQueries({ queryKey: k });
  };
}

export function useReviewMutations(id: string) {
  const inv = useInvalidateReview(id);
  return {
    prepare: useMutation({
      mutationFn: ({ stage, note }: { stage: string; note?: string }) =>
        unwrap<unknown>(
          api.POST("/api/v1/engagements/{engagement_id}/review/stages/{stage_key}/prepare", {
            params: { path: { engagement_id: id, stage_key: stage } },
            body: { note } as never,
          }),
        ),
      onSuccess: inv,
    }),
    review: useMutation({
      mutationFn: ({ stage, carry_open_note }: { stage: string; carry_open_note?: string }) =>
        unwrap<unknown>(
          api.POST("/api/v1/engagements/{engagement_id}/review/stages/{stage_key}/review", {
            params: { path: { engagement_id: id, stage_key: stage } },
            body: { carry_open_note } as never,
          }),
        ),
      onSuccess: inv,
    }),
    transition: useMutation({
      mutationFn: (body: { to: string; note?: string }) =>
        unwrap<{ from: string; to: string }>(
          api.POST("/api/v1/engagements/{engagement_id}/transitions", { ...ep(id), body: body as never }),
        ),
      onSuccess: inv,
    }),
  };
}

export function useReviewNotes(id: string, p: { status?: string; object_type?: string } = {}) {
  return useQuery({
    queryKey: qk.reviewNotes(id, p),
    queryFn: () =>
      unwrap<ReviewNote[] | { items: ReviewNote[] }>(
        api.GET("/api/v1/engagements/{engagement_id}/review-notes", {
          params: { path: { engagement_id: id }, query: p },
        }),
      ),
    select: (d) => (Array.isArray(d) ? d : d.items),
  });
}

export function useReviewNoteMutations(id: string) {
  const qc = useQueryClient();
  const inv = () => {
    void qc.invalidateQueries({ queryKey: ["review", id] });
    void qc.invalidateQueries({ queryKey: qk.dashboard });
  };
  return {
    create: useMutation({
      mutationFn: (body: {
        object_type?: string;
        object_id?: string;
        text: string;
        assignee_id?: string | null;
        thread_id?: string;
      }) =>
        unwrap<ReviewNote>(
          api.POST("/api/v1/engagements/{engagement_id}/review-notes", { ...ep(id), body: body as never }),
        ),
      onSuccess: inv,
    }),
    patch: useMutation({
      mutationFn: ({ noteId, body }: { noteId: string; body: { status?: string; assignee_id?: string | null } }) =>
        unwrap<ReviewNote>(
          api.PATCH("/api/v1/review-notes/{note_id}", { params: { path: { note_id: noteId } }, body: body as never }),
        ),
      onSuccess: inv,
    }),
  };
}

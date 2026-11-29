import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, unwrap } from "@/api/client";
import { qk } from "@/api/queryKeys";
import type {
  Engagement,
  InputDefinition,
  InputsResponse,
  InputValue,
  Json,
  Member,
  Profile,
  Readiness,
} from "@/api/types";
import { uploadFile } from "@/api/download";

const path = (engagement_id: string) => ({ params: { path: { engagement_id } } });

export function useEngagement(id: string | undefined) {
  return useQuery({
    queryKey: qk.engagement(id ?? ""),
    queryFn: () => unwrap<Engagement>(api.GET("/api/v1/engagements/{engagement_id}", path(id!))),
    enabled: !!id,
  });
}

export function useReadiness(id: string) {
  return useQuery({
    queryKey: qk.readiness(id),
    queryFn: () => unwrap<Readiness>(api.GET("/api/v1/engagements/{engagement_id}/readiness", path(id))),
  });
}

/** After profile/members/team/input changes (FRONTEND_PLAN §6.5). */
export function useInvalidateSetup() {
  const qc = useQueryClient();
  return (id: string) => {
    for (const k of [
      qk.readiness(id),
      qk.inputs(id),
      qk.stageStatus(id),
      qk.profile(id),
      qk.members(id),
      qk.dashboard,
      qk.review(id),
    ])
      void qc.invalidateQueries({ queryKey: k });
  };
}

export function useProfile(id: string) {
  return useQuery({
    queryKey: qk.profile(id),
    queryFn: () => unwrap<Profile>(api.GET("/api/v1/engagements/{engagement_id}/profile", path(id))),
  });
}

export function useSaveProfile(id: string) {
  const inv = useInvalidateSetup();
  return useMutation({
    mutationFn: (body: Partial<Profile>) =>
      unwrap<Profile>(api.PUT("/api/v1/engagements/{engagement_id}/profile", { ...path(id), body: body as never })),
    onSuccess: () => inv(id),
  });
}

export function useMembers(id: string) {
  return useQuery({
    queryKey: qk.members(id),
    queryFn: () => unwrap<Member[]>(api.GET("/api/v1/engagements/{engagement_id}/members", path(id))),
  });
}

export function useMemberMutations(id: string) {
  const inv = useInvalidateSetup();
  const create = useMutation({
    mutationFn: (body: Partial<Member>) =>
      unwrap<Member>(api.POST("/api/v1/engagements/{engagement_id}/members", { ...path(id), body: body as never })),
    onSuccess: () => inv(id),
  });
  const patch = useMutation({
    mutationFn: ({ memberId, body }: { memberId: string; body: Partial<Member> }) =>
      unwrap<Member>(
        api.PATCH("/api/v1/engagement-members/{member_id}", {
          params: { path: { member_id: memberId } },
          body: body as never,
        }),
      ),
    onSuccess: () => inv(id),
  });
  const remove = useMutation({
    mutationFn: (memberId: string) =>
      unwrap<void>(api.DELETE("/api/v1/engagement-members/{member_id}", { params: { path: { member_id: memberId } } })),
    onSuccess: () => inv(id),
  });
  return { create, patch, remove };
}

// ------------------------------------------------------------------ inputs (§6A)
export function useInputDefinitions(id: string) {
  return useQuery({
    queryKey: qk.inputDefs(id),
    queryFn: () =>
      unwrap<InputDefinition[]>(api.GET("/api/v1/engagements/{engagement_id}/input-definitions", path(id))),
    staleTime: 10 * 60_000,
  });
}

export function useInputs(id: string) {
  return useQuery({
    queryKey: qk.inputs(id),
    queryFn: () => unwrap<InputsResponse>(api.GET("/api/v1/engagements/{engagement_id}/inputs", path(id))),
  });
}

export function useInputHistory(id: string, key: string, enabled: boolean) {
  return useQuery({
    queryKey: qk.inputHistory(id, key),
    queryFn: () =>
      unwrap<InputValue[]>(
        api.GET("/api/v1/engagements/{engagement_id}/inputs/{key}/history", {
          params: { path: { engagement_id: id, key } },
        }),
      ),
    enabled,
  });
}

export function useSaveInput(id: string) {
  const inv = useInvalidateSetup();
  return useMutation({
    mutationFn: ({ key, value, file_id, note }: { key: string; value?: Json; file_id?: string; note?: string }) =>
      unwrap<InputValue>(
        api.PUT("/api/v1/engagements/{engagement_id}/inputs/{key}", {
          params: { path: { engagement_id: id, key } },
          body: (file_id ? { file_id, note } : { value, note }) as never,
        }),
      ),
    onSuccess: () => inv(id),
  });
}

export const uploadInputFile = (id: string, file: File, onProgress?: (f: number) => void) =>
  uploadFile<{ file_id: string; sha256: string; size_bytes: number }>(`/api/v1/engagements/${id}/input-files`, file, {
    onProgress,
  });

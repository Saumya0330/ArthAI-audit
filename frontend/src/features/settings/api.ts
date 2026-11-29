import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, unwrap } from "@/api/client";
import { qk } from "@/api/queryKeys";
import type { AiSettings, AiUsage, FirmMember, FirmProfile } from "@/api/types";

export function useAiSettings() {
  return useQuery({
    queryKey: qk.aiSettings,
    queryFn: () => unwrap<AiSettings>(api.GET("/api/v1/firm/ai-settings")),
    staleTime: 5 * 60_000,
  });
}

export function useSaveAiSettings() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: Partial<AiSettings>) =>
      unwrap<AiSettings>(api.PUT("/api/v1/firm/ai-settings", { body: body as never })),
    onSuccess: (d) => qc.setQueryData(qk.aiSettings, d),
  });
}

export function useAiUsage(p: { from?: string; to?: string }) {
  return useQuery({
    queryKey: qk.aiUsage(p),
    queryFn: () => unwrap<AiUsage>(api.GET("/api/v1/firm/ai-usage", { params: { query: p } })),
  });
}

export function useFirmProfile() {
  return useQuery({ queryKey: qk.firmProfile, queryFn: () => unwrap<FirmProfile>(api.GET("/api/v1/firm-profile")) });
}

export function useSaveFirmProfile() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: FirmProfile) => unwrap<FirmProfile>(api.PUT("/api/v1/firm-profile", { body: body as never })),
    onSuccess: (d) => qc.setQueryData(qk.firmProfile, d),
  });
}

export function useFirmMembers() {
  return useQuery({ queryKey: qk.firmMembers, queryFn: () => unwrap<FirmMember[]>(api.GET("/api/v1/firm-members")) });
}

export function useSaveFirmMembers() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: FirmMember[]) => unwrap<FirmMember[]>(api.PUT("/api/v1/firm-members", { body: body as never })),
    onSuccess: (d) => qc.setQueryData(qk.firmMembers, d),
  });
}

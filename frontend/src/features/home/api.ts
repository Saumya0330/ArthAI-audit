import { useMutation, useQuery, useQueryClient, keepPreviousData } from "@tanstack/react-query";
import { api, unwrap } from "@/api/client";
import { qk } from "@/api/queryKeys";
import type { Dashboard, EngagementListItem, FirmUser, Page, SessionView } from "@/api/types";

export function useDevLogin() {
  return useMutation({
    mutationFn: (email: string) => unwrap<SessionView>(api.POST("/api/v1/session/dev-login", { body: { email } })),
  });
}

export function useMe(enabled = true) {
  return useQuery({
    queryKey: qk.me,
    queryFn: () => unwrap<SessionView>(api.GET("/api/v1/me")),
    enabled,
    staleTime: 5 * 60_000,
  });
}

export function useDashboard() {
  return useQuery({ queryKey: qk.dashboard, queryFn: () => unwrap<Dashboard>(api.GET("/api/v1/dashboard")) });
}

export interface EngagementListParams {
  search?: string;
  status?: string;
  fy_label?: string;
  limit?: number;
  offset?: number;
}
export function useEngagementList(p: EngagementListParams) {
  return useQuery({
    queryKey: qk.engagementList(p),
    queryFn: () => unwrap<Page<EngagementListItem>>(api.GET("/api/v1/engagements", { params: { query: p } })),
    placeholderData: keepPreviousData,
  });
}

export function useFirmUsers() {
  return useQuery({
    queryKey: qk.firmUsers,
    queryFn: () => unwrap<FirmUser[]>(api.GET("/api/v1/firm/users")),
    staleTime: 5 * 60_000,
  });
}

export function useCreateFirmUser() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { email: string; role?: string }) => unwrap<FirmUser>(api.POST("/api/v1/firm/users", { body })),
    onSuccess: () => qc.invalidateQueries({ queryKey: qk.firmUsers }),
  });
}

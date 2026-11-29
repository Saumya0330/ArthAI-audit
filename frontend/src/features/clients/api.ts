import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, unwrap } from "@/api/client";
import { qk, REFERENCE_STALE } from "@/api/queryKeys";
import type {
  Client,
  ClientDetail,
  ConstitutionRef,
  Engagement,
  GstinValidation,
  GstRegistration,
  GstState,
  LookupResult,
  Page,
  PanValidation,
} from "@/api/types";

type Body = Record<string, unknown>;

export function useClients(p: { search?: string; status?: string; limit?: number; offset?: number }) {
  return useQuery({
    queryKey: qk.clients(p),
    queryFn: () => unwrap<Page<Client>>(api.GET("/api/v1/clients", { params: { query: p } })),
    placeholderData: keepPreviousData,
  });
}

export function useClient(id: string | undefined) {
  return useQuery({
    queryKey: qk.client(id ?? ""),
    queryFn: () =>
      unwrap<ClientDetail>(api.GET("/api/v1/clients/{client_id}", { params: { path: { client_id: id! } } })),
    enabled: !!id,
  });
}

function useInvalidateClients() {
  const qc = useQueryClient();
  return (id?: string) => {
    void qc.invalidateQueries({ queryKey: ["clients"] });
    if (id) void qc.invalidateQueries({ queryKey: qk.client(id) });
    void qc.invalidateQueries({ queryKey: qk.dashboard });
    void qc.invalidateQueries({ queryKey: ["engagement-list"] });
  };
}

export function useCreateClient() {
  const inv = useInvalidateClients();
  return useMutation({
    mutationFn: (body: Body) => unwrap<Client>(api.POST("/api/v1/clients", { body: body as never })),
    onSuccess: (c) => inv(c.id),
  });
}

export function usePatchClient() {
  const inv = useInvalidateClients();
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: Body }) =>
      unwrap<Client>(
        api.PATCH("/api/v1/clients/{client_id}", { params: { path: { client_id: id } }, body: body as never }),
      ),
    onSuccess: (c) => inv(c.id),
  });
}

export function useArchiveClient() {
  const inv = useInvalidateClients();
  return useMutation({
    mutationFn: (id: string) =>
      unwrap<Client>(api.POST("/api/v1/clients/{client_id}/archive", { params: { path: { client_id: id } } })),
    onSuccess: (c) => inv(c.id),
  });
}

export function useAddGstRegistration() {
  const inv = useInvalidateClients();
  return useMutation({
    mutationFn: ({ clientId, body }: { clientId: string; body: Body }) =>
      unwrap<GstRegistration>(
        api.POST("/api/v1/clients/{client_id}/gst-registrations", {
          params: { path: { client_id: clientId } },
          body: body as never,
        }),
      ),
    onSuccess: (r) => inv(r.client_id),
  });
}

export function usePatchGstRegistration() {
  const inv = useInvalidateClients();
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: Body }) =>
      unwrap<GstRegistration>(
        api.PATCH("/api/v1/gst-registrations/{registration_id}", {
          params: { path: { registration_id: id } },
          body: body as never,
        }),
      ),
    onSuccess: (r) => inv(r.client_id),
  });
}

export function useCreateEngagement() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ clientId, body }: { clientId: string; body: Body }) =>
      unwrap<Engagement>(
        api.POST("/api/v1/clients/{client_id}/engagements", {
          params: { path: { client_id: clientId } },
          body: body as never,
        }),
      ),
    onSuccess: (e) => {
      void qc.invalidateQueries({ queryKey: qk.client(e.client_id) });
      void qc.invalidateQueries({ queryKey: ["engagement-list"] });
      void qc.invalidateQueries({ queryKey: qk.dashboard });
    },
  });
}

// --------------------------------------------------------------- validation & reference
export const validatePan = (pan: string, constitution?: string) =>
  unwrap<PanValidation>(api.POST("/api/v1/onboarding/pan/validate", { body: { pan, constitution } as never }));

export const validateGstin = (gstin: string, pan?: string) =>
  unwrap<GstinValidation>(api.POST("/api/v1/onboarding/gstin/validate", { body: { gstin, pan } as never }));

export const lookupPan = (pan: string) =>
  unwrap<LookupResult>(api.POST("/api/v1/onboarding/lookup", { body: { pan } as never }));

export function useConstitutions() {
  return useQuery({
    queryKey: qk.reference("constitutions"),
    queryFn: () => unwrap<ConstitutionRef[]>(api.GET("/api/v1/reference/constitutions")),
    staleTime: REFERENCE_STALE,
  });
}

export function useGstStates() {
  return useQuery({
    queryKey: qk.reference("gst-states"),
    queryFn: () => unwrap<GstState[]>(api.GET("/api/v1/reference/gst-states")),
    staleTime: REFERENCE_STALE,
  });
}

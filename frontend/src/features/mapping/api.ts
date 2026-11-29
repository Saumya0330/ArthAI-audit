import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, unwrap } from "@/api/client";
import { uploadFile } from "@/api/download";
import { qk, REFERENCE_STALE } from "@/api/queryKeys";
import type {
  FsHead,
  HeadTotals,
  MappingChange,
  MappingEntry,
  MappingPreview,
  MappingSummary,
  MappingValidation,
  MappingVersion,
  Page,
  TaxTag,
} from "@/api/types";

export function useMappingSummary(id: string) {
  return useQuery({
    queryKey: qk.mapping(id),
    queryFn: () =>
      unwrap<MappingSummary>(
        api.GET("/api/v1/engagements/{engagement_id}/mapping", { params: { path: { engagement_id: id } } }),
      ),
  });
}

export function useMappingVersions(id: string) {
  return useQuery({
    queryKey: qk.mappingVersions(id),
    queryFn: () =>
      unwrap<MappingVersion[] | Page<MappingVersion>>(
        api.GET("/api/v1/engagements/{engagement_id}/mapping-versions", { params: { path: { engagement_id: id } } }),
      ),
    select: (d) => (Array.isArray(d) ? d : d.items),
  });
}

export function useMappingVersion(versionId: string | undefined) {
  return useQuery({
    queryKey: qk.mappingVersion(versionId ?? ""),
    queryFn: () =>
      unwrap<MappingVersion>(
        api.GET("/api/v1/mapping-versions/{version_id}", { params: { path: { version_id: versionId! } } }),
      ),
    enabled: !!versionId,
  });
}

export interface EntryFilters {
  filter?: string;
  head?: string;
  tag?: string;
  group_id?: string;
  provenance?: string;
  search?: string;
  limit?: number;
  offset?: number;
}
export function useMappingEntries(versionId: string, f: EntryFilters) {
  return useQuery({
    queryKey: qk.mappingEntries(versionId, f),
    queryFn: () =>
      unwrap<Page<MappingEntry>>(
        api.GET("/api/v1/mapping-versions/{version_id}/entries", {
          params: { path: { version_id: versionId }, query: f },
        }),
      ),
    placeholderData: keepPreviousData,
  });
}

export function useHeadTotals(versionId: string, enabled = true) {
  return useQuery({
    queryKey: [...qk.mappingVersion(versionId), "head-totals"],
    queryFn: () =>
      unwrap<HeadTotals>(
        api.GET("/api/v1/mapping-versions/{version_id}/head-totals", { params: { path: { version_id: versionId } } }),
      ),
    enabled,
  });
}

export function useMappingChanges(
  versionId: string,
  p: { ledger_key?: string; limit?: number; offset?: number },
  enabled = true,
) {
  return useQuery({
    queryKey: [...qk.mappingVersion(versionId), "changes", p],
    queryFn: () =>
      unwrap<Page<MappingChange>>(
        api.GET("/api/v1/mapping-versions/{version_id}/changes", {
          params: { path: { version_id: versionId }, query: p },
        }),
      ),
    enabled,
    placeholderData: keepPreviousData,
  });
}

export function useMappingDiff(a: string | undefined, b: string | undefined) {
  return useQuery({
    queryKey: ["mapping-diff", a, b],
    queryFn: () =>
      unwrap<unknown>(api.GET("/api/v1/mapping-versions/{a}/diff/{b}", { params: { path: { a: a!, b: b! } } })),
    enabled: !!a && !!b,
  });
}

export function useTaxonomies() {
  return useQuery({
    queryKey: qk.reference("fs-taxonomies"),
    queryFn: () =>
      unwrap<{ code: string; version: string; title: string; review_status: string }[]>(
        api.GET("/api/v1/fs-taxonomies"),
      ),
    staleTime: REFERENCE_STALE,
  });
}

export function useTaxonomyHeads(code: string | undefined, version: string | undefined) {
  return useQuery({
    queryKey: qk.reference(`heads-${code}-${version}`),
    queryFn: () =>
      unwrap<{ code: string; version: string; heads: FsHead[] }>(
        api.GET("/api/v1/fs-taxonomies/{code}/{version}/heads", {
          params: { path: { code: code!, version: version! } },
        }),
      ),
    enabled: !!code && !!version,
    staleTime: REFERENCE_STALE,
  });
}

export function useTaxTags() {
  return useQuery({
    queryKey: qk.reference("tax-tags"),
    queryFn: () => unwrap<TaxTag[]>(api.GET("/api/v1/tax-tags")),
    staleTime: REFERENCE_STALE,
  });
}

/** Mapping edits invalidate summary, versions, entries, head totals and stage status (§6.5). */
export function useInvalidateMapping(engagementId: string) {
  const qc = useQueryClient();
  return (versionId?: string) => {
    void qc.invalidateQueries({ queryKey: qk.mapping(engagementId) });
    void qc.invalidateQueries({ queryKey: qk.stageStatus(engagementId) });
    void qc.invalidateQueries({ queryKey: qk.dashboard });
    if (versionId) void qc.invalidateQueries({ queryKey: qk.mappingVersion(versionId) });
    else void qc.invalidateQueries({ queryKey: ["mapping-version"] });
  };
}

type Body = Record<string, unknown>;
const vp = (version_id: string) => ({ params: { path: { version_id } } });

export function useMappingMutations(engagementId: string, versionId?: string) {
  const inv = useInvalidateMapping(engagementId);
  const done = () => inv(versionId);
  return {
    createDraft: useMutation({
      mutationFn: (from: "latest_approved" | "scratch") =>
        unwrap<MappingVersion>(
          api.POST("/api/v1/engagements/{engagement_id}/mapping-versions", {
            params: { path: { engagement_id: engagementId } },
            body: { from } as never,
          }),
        ),
      onSuccess: () => inv(),
    }),
    patchEntry: useMutation({
      mutationFn: ({ entryId, body }: { entryId: string; body: Body }) =>
        unwrap<MappingEntry>(
          api.PATCH("/api/v1/mapping-entries/{entry_id}", {
            params: { path: { entry_id: entryId } },
            body: body as never,
          }),
        ),
      onSuccess: done,
    }),
    bulk: useMutation({
      mutationFn: (body: { entry_ids: string[]; changes: Body }) =>
        unwrap<{ results: { entry_id: string; status: string; problems: unknown }[] }>(
          api.POST("/api/v1/mapping-versions/{version_id}/entries/bulk", { ...vp(versionId!), body: body as never }),
        ),
      onSuccess: done,
    }),
    autoMap: useMutation({
      mutationFn: (scope: "unmapped" | "auto_unreviewed") =>
        unwrap<{ created: number; updated: number; unchanged: number }>(
          api.POST("/api/v1/mapping-versions/{version_id}/auto-map", { ...vp(versionId!), body: { scope } as never }),
        ),
      onSuccess: done,
    }),
    preview: useMutation({
      mutationFn: (changes: Body[]) =>
        unwrap<MappingPreview>(
          api.POST("/api/v1/mapping-versions/{version_id}/preview", { ...vp(versionId!), body: { changes } as never }),
        ),
    }),
    validate: useMutation({
      mutationFn: () =>
        unwrap<MappingValidation>(api.POST("/api/v1/mapping-versions/{version_id}/validate", vp(versionId!))),
      onSuccess: done,
    }),
    approve: useMutation({
      mutationFn: (note: string) =>
        unwrap<MappingVersion>(
          api.POST("/api/v1/mapping-versions/{version_id}/approve", { ...vp(versionId!), body: { note } as never }),
        ),
      onSuccess: done,
    }),
    discard: useMutation({
      mutationFn: () =>
        unwrap<MappingVersion>(api.POST("/api/v1/mapping-versions/{version_id}/discard", vp(versionId!))),
      onSuccess: done,
    }),
  };
}

export const importMappingCsv = (versionId: string, file: File, onProgress?: (f: number) => void) =>
  uploadFile<unknown>(`/api/v1/mapping-versions/${versionId}/import`, file, { onProgress });

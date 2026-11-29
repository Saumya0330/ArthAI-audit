import { keepPreviousData, useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { api, unwrap } from "@/api/client";
import { qk } from "@/api/queryKeys";
import type {
  CursorPage,
  GroupNode,
  JsonObject,
  LedgerDetail,
  Page,
  StatementPage,
  StockItem,
  TbLine,
  VoucherDetail,
  VoucherRow,
} from "@/api/types";

export interface ExplorerToggles {
  include_optional?: boolean;
  include_cancelled?: boolean;
  snapshot_id?: string;
}
const clean = <T extends object>(o: T) =>
  Object.fromEntries(Object.entries(o).filter(([, v]) => v !== undefined && v !== "" && v !== false)) as T;

export function useGroups(id: string, t: ExplorerToggles) {
  return useQuery({
    queryKey: qk.explorer(id, "groups", t),
    queryFn: () =>
      unwrap<{ snapshot_id: string; groups: GroupNode[] }>(
        api.GET("/api/v1/engagements/{engagement_id}/explorer/groups", {
          params: { path: { engagement_id: id }, query: clean(t) },
        }),
      ),
  });
}

export function useLedgers(
  id: string,
  p: ExplorerToggles & {
    search?: string;
    group_id?: string;
    nature?: string;
    nonzero?: boolean;
    limit?: number;
    offset?: number;
  },
) {
  return useQuery({
    queryKey: qk.explorer(id, "ledgers", p),
    queryFn: () =>
      unwrap<Page<TbLine>>(
        api.GET("/api/v1/engagements/{engagement_id}/explorer/ledgers", {
          params: { path: { engagement_id: id }, query: clean(p) },
        }),
      ),
    placeholderData: keepPreviousData,
  });
}

export function useLedger(id: string, ledgerId: string, t: ExplorerToggles) {
  return useQuery({
    queryKey: qk.explorer(id, "ledger", ledgerId, t),
    queryFn: () =>
      unwrap<LedgerDetail>(
        api.GET("/api/v1/engagements/{engagement_id}/explorer/ledgers/{ledger_id}", {
          params: { path: { engagement_id: id, ledger_id: ledgerId }, query: clean(t) },
        }),
      ),
  });
}

export function useStatement(id: string, ledgerId: string, p: ExplorerToggles & { from?: string; to?: string }) {
  return useInfiniteQuery({
    queryKey: qk.explorer(id, "statement", ledgerId, p),
    initialPageParam: undefined as string | undefined,
    queryFn: ({ pageParam }) =>
      unwrap<StatementPage>(
        api.GET("/api/v1/engagements/{engagement_id}/explorer/ledgers/{ledger_id}/statement", {
          params: {
            path: { engagement_id: id, ledger_id: ledgerId },
            query: clean({ ...p, cursor: pageParam, limit: 200 }),
          },
        }),
      ),
    getNextPageParam: (last) => last.next_cursor ?? undefined,
  });
}

export interface VoucherFilters extends ExplorerToggles {
  type?: string;
  from?: string;
  to?: string;
  ledger_id?: string;
  min_amount?: string;
  max_amount?: string;
  narration?: string;
  flags?: string;
}
export function useVouchers(id: string, f: VoucherFilters) {
  return useInfiniteQuery({
    queryKey: qk.explorer(id, "vouchers", f),
    initialPageParam: undefined as string | undefined,
    queryFn: ({ pageParam }) =>
      unwrap<CursorPage<VoucherRow>>(
        api.GET("/api/v1/engagements/{engagement_id}/explorer/vouchers", {
          params: { path: { engagement_id: id }, query: clean({ ...f, cursor: pageParam, limit: 200 }) },
        }),
      ),
    getNextPageParam: (last) => last.next_cursor ?? undefined,
  });
}

export function useVoucher(id: string, voucherId: string | null) {
  return useQuery({
    queryKey: qk.explorer(id, "voucher", voucherId),
    queryFn: () =>
      unwrap<VoucherDetail>(
        api.GET("/api/v1/engagements/{engagement_id}/explorer/vouchers/{voucher_id}", {
          params: { path: { engagement_id: id, voucher_id: voucherId! } },
        }),
      ),
    enabled: !!voucherId,
  });
}

export function useSourceRecord(id: string, recordId: string | null) {
  return useQuery({
    queryKey: qk.explorer(id, "source", recordId),
    queryFn: () =>
      unwrap<JsonObject>(
        api.GET("/api/v1/engagements/{engagement_id}/explorer/source-records/{source_record_id}", {
          params: { path: { engagement_id: id, source_record_id: recordId! } },
        }),
      ),
    enabled: !!recordId,
  });
}

export function useStockItems(id: string, search?: string) {
  return useQuery({
    queryKey: qk.explorer(id, "stock", search),
    queryFn: () =>
      unwrap<StockItem[] | Page<StockItem>>(
        api.GET("/api/v1/engagements/{engagement_id}/explorer/stock-items", {
          params: { path: { engagement_id: id }, query: clean({ search }) },
        }),
      ),
    select: (d) => (Array.isArray(d) ? d : d.items),
  });
}

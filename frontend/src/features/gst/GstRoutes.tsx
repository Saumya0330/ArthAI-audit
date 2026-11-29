/** GST (FRONTEND_PLAN §8.13): portal data and coverage, ITC / outward reconciliation, summary, clause 44. */
import * as React from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import type { ColumnDef } from "@tanstack/react-table";
import { toast } from "sonner";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError } from "@/api/errors";
import { api, unwrap } from "@/api/client";
import { uploadFile } from "@/api/download";
import { qk } from "@/api/queryKeys";
import type {
  Clause44,
  GstMatch,
  GstMatches,
  GstSourceAmounts,
  GstSummary,
  GstSummaryPeriod,
  Page,
  PortalDocument,
  PortalFile,
  PortalFiles,
} from "@/api/types";
import { Button } from "@/components/ui/button";
import { Field, Input, NativeSelect } from "@/components/ui/form-controls";
import { Drawer } from "@/components/ui/overlay";
import { LinkTabs } from "@/components/ui/tabs";
import { Panel, Skeleton } from "@/components/ui/misc";
import { DataTable } from "@/components/data/DataTable";
import { AuditTick, Chip, DateText, EnumChip } from "@/components/data/display";
import { FilterChips, SearchBox } from "@/components/data/filters";
import { Banner, ErrorPanel } from "@/components/feedback/feedback";
import { enumLabel } from "@/lib/enums";
import { formatDateTime, formatMoney, formatMonth, humanize } from "@/lib/format";
import { cn } from "@/lib/utils";
import { EPage } from "@/features/engagement/EPage";
import { useEngagementCtx } from "@/features/engagement/context";
import { InputsSection } from "@/features/inputs/InputsPage";
import { FilePicker } from "@/features/data/components";
import { RunPinned, useRunOutput } from "@/features/procedures/RunPinned";

const KINDS: { value: string; label: string; accept: string }[] = [
  { value: "gstr2b", label: "GSTR-2B", accept: ".xlsx,.xls" },
  { value: "gstr2a", label: "GSTR-2A", accept: ".xlsx,.xls" },
  { value: "gstr1", label: "GSTR-1", accept: ".xlsx,.xls" },
  { value: "gstr3b", label: "GSTR-3B", accept: ".json" },
];
const kindLabel = (k: string) => KINDS.find((x) => x.value === k)?.label ?? k.toUpperCase();
const z = (v: string | null | undefined) => formatMoney(v, { zero: "–" });

function usePortalFiles(id: string) {
  return useQuery({
    queryKey: qk.portalFiles(id),
    queryFn: () =>
      unwrap<PortalFiles>(
        api.GET("/api/v1/engagements/{engagement_id}/portal-files", { params: { path: { engagement_id: id } } }),
      ),
  });
}

// ------------------------------------------------------------------ data + coverage
function DocumentsDrawer({ file, onClose }: { file: PortalFile | null; onClose: () => void }) {
  const [offset, setOffset] = React.useState(0);
  const q = useQuery({
    queryKey: ["portal-docs", file?.portal_file_id, offset],
    queryFn: () =>
      unwrap<Page<PortalDocument>>(
        api.GET("/api/v1/portal-files/{portal_file_id}/documents", {
          params: { path: { portal_file_id: file!.portal_file_id }, query: { limit: 100, offset } },
        }),
      ),
    enabled: !!file,
  });
  const columns = React.useMemo<ColumnDef<PortalDocument, unknown>[]>(
    () => [
      { header: "Section", id: "s", cell: ({ row }) => row.original.section },
      {
        header: "Party",
        id: "p",
        cell: ({ row }) => (
          <span className="block max-w-[12rem] truncate">
            {row.original.counterparty_name ?? row.original.counterparty_gstin ?? "–"}
          </span>
        ),
      },
      { header: "Document", id: "d", cell: ({ row }) => `${row.original.doc_type ?? ""} ${row.original.doc_no ?? ""}` },
      { header: "Date", id: "dt", cell: ({ row }) => <DateText value={row.original.doc_date} /> },
      { header: "Taxable", id: "t", meta: { align: "right" }, cell: ({ row }) => z(row.original.taxable_value) },
      { header: "IGST", id: "i", meta: { align: "right" }, cell: ({ row }) => z(row.original.igst) },
      { header: "CGST", id: "c", meta: { align: "right" }, cell: ({ row }) => z(row.original.cgst) },
      { header: "SGST", id: "sg", meta: { align: "right" }, cell: ({ row }) => z(row.original.sgst) },
    ],
    [],
  );
  return (
    <Drawer
      open={!!file}
      onOpenChange={(o) => !o && onClose()}
      title={file ? `${kindLabel(file.kind)} ${file.period ? formatMonth(file.period) : ""}` : "File"}
      subtitle={file?.filename}
      width="w-[min(960px,100vw)]"
    >
      <DataTable
        caption="Portal documents"
        columns={columns}
        data={q.data?.items}
        loading={q.isLoading}
        error={q.error}
        rowId={(r) => r.id}
        paging={q.data ? { total: q.data.total, limit: 100, offset, onChange: setOffset } : undefined}
        hideToolbar
        emptyTitle="No documents in this file"
      />
    </Drawer>
  );
}

function DataView() {
  const { id, locked } = useEngagementCtx();
  const qc = useQueryClient();
  const q = usePortalFiles(id);
  const [kind, setKind] = React.useState("gstr2b");
  const [period, setPeriod] = React.useState("");
  const [gstin, setGstin] = React.useState("");
  const [file, setFile] = React.useState<File | null>(null);
  const [busy, setBusy] = React.useState(false);
  const [open, setOpen] = React.useState<PortalFile | null>(null);
  const upload = async () => {
    if (!file) return;
    setBusy(true);
    try {
      const r = await uploadFile<PortalFile>(`/api/v1/engagements/${id}/portal-files`, file, {
        fields: { kind, period: period || undefined, gstin: gstin || undefined },
      });
      if (r.status === "failed") toast.error(`Stored but not usable: ${r.error ?? "unreadable file"}`);
      else toast.success(`${kindLabel(kind)} uploaded`);
      setFile(null);
      void qc.invalidateQueries({ queryKey: qk.portalFiles(id) });
      void qc.invalidateQueries({ queryKey: qk.stageStatus(id) });
    } catch (e) {
      toast.error(e instanceof ApiError ? e.detail : "Upload failed");
    } finally {
      setBusy(false);
    }
  };
  const columns = React.useMemo<ColumnDef<PortalFile, unknown>[]>(
    () => [
      { header: "Return", id: "k", cell: ({ row }) => kindLabel(row.original.kind) },
      { header: "Period", id: "p", cell: ({ row }) => (row.original.period ? formatMonth(row.original.period) : "–") },
      { header: "GSTIN", id: "g", cell: ({ row }) => <span className="ids">{row.original.gstin ?? "–"}</span> },
      {
        header: "File",
        id: "f",
        cell: ({ row }) => <span className="block max-w-[14rem] truncate">{row.original.filename}</span>,
      },
      {
        header: "Status",
        id: "s",
        cell: ({ row }) => (
          <span className="flex items-center gap-1.5">
            <EnumChip table="portalFileStatus" value={row.original.status} />
            {!row.original.is_current && <Chip icon={false}>Superseded</Chip>}
          </span>
        ),
      },
      {
        header: "Error",
        id: "e",
        cell: ({ row }) => (
          <span className="block max-w-[18rem] truncate text-muted" title={row.original.error ?? ""}>
            {row.original.error ?? ""}
          </span>
        ),
      },
      { header: "Uploaded", id: "u", cell: ({ row }) => formatDateTime(row.original.uploaded_at) },
    ],
    [],
  );
  if (q.error) return <ErrorPanel error={q.error} />;
  const d = q.data;
  return (
    <div className="flex flex-col gap-5">
      {!locked && (
        <Panel
          title="Upload a portal file"
          description="GSTR-2B, 2A and 1 as the portal Excel workbook; GSTR-3B as the return JSON. Portal files stay when new Tally data is loaded."
        >
          <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
            <Field label="Return">
              <NativeSelect value={kind} onChange={(e) => setKind(e.target.value)}>
                {KINDS.map((k) => (
                  <option key={k.value} value={k.value}>
                    {k.label}
                  </option>
                ))}
              </NativeSelect>
            </Field>
            <Field label="Period" help="Month of the return, if the file does not say.">
              <Input type="month" value={period} onChange={(e) => setPeriod(e.target.value)} />
            </Field>
            <Field label="GSTIN" help="Only if the client has several.">
              <Input
                className="ids"
                maxLength={15}
                value={gstin}
                onChange={(e) => setGstin(e.target.value.toUpperCase())}
              />
            </Field>
          </div>
          <div className="mt-3 flex flex-col gap-3">
            <FilePicker
              file={file}
              onFile={setFile}
              onClear={() => setFile(null)}
              accept={KINDS.find((k) => k.value === kind)?.accept}
              hint={kind === "gstr3b" ? "GSTR-3B return JSON" : "Portal Excel workbook"}
            />
            {file && (
              <div>
                <Button variant="primary" loading={busy} onClick={() => void upload()}>
                  Upload {kindLabel(kind)}
                </Button>
              </div>
            )}
          </div>
        </Panel>
      )}
      {!d ? (
        <Skeleton className="h-40 w-full" />
      ) : (
        <Panel
          title="Coverage"
          description="Which returns are uploaded for which month. A gap means that month is not reconciled."
          bodyClassName="p-0 overflow-x-auto"
        >
          <table className="w-full text-table">
            <caption className="sr-only">Coverage by return and month</caption>
            <thead className="bg-sunk text-meta text-muted">
              <tr>
                <th className="h-8 px-3 text-left font-medium">Return</th>
                {d.periods.map((p) => (
                  <th key={p} className="whitespace-nowrap px-2 text-center font-medium">
                    {formatMonth(p).replace(" 20", " ’")}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {KINDS.map((k) => (
                <tr key={k.value} className="h-row border-t border-rule">
                  <td className="px-3 text-ink">{k.label}</td>
                  {d.periods.map((p) => {
                    const c = d.coverage[k.value]?.[p];
                    const f = c ? d.items.find((x) => x.portal_file_id === c.portal_file_id) : undefined;
                    return (
                      <td key={p} className="px-2 text-center">
                        {c ? (
                          <button
                            onClick={() => f && setOpen(f)}
                            aria-label={`${k.label} ${p} documents`}
                            className="inline-flex rounded-input p-0.5 hover:bg-sunk"
                          >
                            <AuditTick className="h-3.5 w-3.5" />
                          </button>
                        ) : (
                          <span className="text-rule" aria-label="Not uploaded">
                            ·
                          </span>
                        )}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </Panel>
      )}
      <DataTable
        caption="Portal files"
        columns={columns}
        data={d?.items}
        loading={q.isLoading}
        rowId={(r) => r.portal_file_id}
        onRowClick={setOpen}
        emptyTitle="No portal files uploaded"
        hideToolbar
        maxHeight="none"
      />
      <DocumentsDrawer file={open} onClose={() => setOpen(null)} />
    </div>
  );
}

// ------------------------------------------------------------------ reconciliation
const BUCKETS = ["matched", "matched_with_differences", "probable", "only_in_books", "only_in_portal"];

function useDecision(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { kind: string; books_key: string; portal_key: string; decision: string; note?: string }) =>
      unwrap<unknown>(
        api.POST("/api/v1/engagements/{engagement_id}/gst-match-decisions", {
          params: { path: { engagement_id: id } },
          body: body as never,
        }),
      ),
    onSuccess: () => void qc.invalidateQueries({ queryKey: qk.stageStatus(id) }),
  });
}

function ReconView({ runId, kind }: { runId: string; kind: "itc" | "outward" }) {
  const { id, locked } = useEngagementCtx();
  const [bucket, setBucket] = React.useState("only_in_books");
  const [supplier, setSupplier] = React.useState("");
  const [offset, setOffset] = React.useState(0);
  const [decided, setDecided] = React.useState<Record<string, string>>({});
  const decide = useDecision(id);
  const q = useRunOutput(runId, ["m9-matches", kind, bucket, supplier, offset], () =>
    unwrap<GstMatches>(
      api.GET("/api/v1/audit-runs/{run_id}/m9/matches", {
        params: {
          path: { run_id: runId },
          query: { kind, bucket, supplier: supplier || undefined, limit: 100, offset },
        },
      }),
    ),
  );
  const columns = React.useMemo<ColumnDef<GstMatch, unknown>[]>(
    () => [
      {
        header: kind === "itc" ? "Supplier" : "Customer",
        id: "party",
        cell: ({ row }) => (
          <div className="max-w-[14rem] py-1">
            <div className="truncate">{row.original.party ?? "–"}</div>
            <div className="ids text-meta text-muted">{row.original.gstin}</div>
          </div>
        ),
      },
      {
        header: "Books document",
        id: "bn",
        cell: ({ row }) =>
          row.original.books ? (
            <div className="py-1">
              {row.original.books.number}
              <div className="text-meta text-muted">
                <DateText value={row.original.books.date} />
              </div>
            </div>
          ) : (
            <span className="text-muted">–</span>
          ),
      },
      {
        header: "Books taxable",
        id: "bt",
        meta: { align: "right" },
        cell: ({ row }) => z(row.original.books?.taxable),
      },
      { header: "Books tax", id: "btx", meta: { align: "right" }, cell: ({ row }) => z(row.original.books?.tax) },
      {
        header: "Portal document",
        id: "pn",
        cell: ({ row }) =>
          row.original.portal ? (
            <div className="py-1">
              {row.original.portal.number}
              <div className="text-meta text-muted">
                <DateText value={row.original.portal.date} />{" "}
                {row.original.portal.period ? `(${formatMonth(row.original.portal.period)})` : ""}
              </div>
            </div>
          ) : (
            <span className="text-muted">–</span>
          ),
      },
      {
        header: "Portal taxable",
        id: "pt",
        meta: { align: "right" },
        cell: ({ row }) => z(row.original.portal?.taxable),
      },
      { header: "Portal tax", id: "ptx", meta: { align: "right" }, cell: ({ row }) => z(row.original.portal?.tax) },
      {
        header: "Differences",
        id: "diff",
        cell: ({ row }) => (
          <span className="flex flex-wrap gap-1 py-1">
            {Object.entries(row.original.differences ?? {}).map(([k, v]) => (
              <Chip key={k} tone="warn" icon={false}>
                {k.toUpperCase()} {formatMoney(v.difference, { parens: true })}
              </Chip>
            ))}
          </span>
        ),
      },
      {
        header: "",
        id: "act",
        meta: { fixed: true, align: "right" },
        cell: ({ row }) => {
          const m = row.original;
          const key = `${m.books_key}|${m.portal_key}`;
          if (m.bucket !== "probable" || !m.books_key || !m.portal_key)
            return m.decision_applied ? <Chip tone="ok">Accepted</Chip> : null;
          if (decided[key])
            return (
              <Chip tone={decided[key] === "accept" ? "ok" : "neutral"}>
                {decided[key] === "accept" ? "Accepted" : "Rejected"}
              </Chip>
            );
          if (locked) return null;
          const send = (decision: string) =>
            decide.mutate(
              { kind, books_key: m.books_key!, portal_key: m.portal_key!, decision },
              {
                onSuccess: () => {
                  setDecided((p) => ({ ...p, [key]: decision }));
                  toast.success(decision === "accept" ? "Match accepted" : "Match rejected", {
                    description: "Decisions apply on the next run.",
                  });
                },
                onError: (e) => toast.error(e instanceof ApiError ? e.detail : "Could not save"),
              },
            );
          return (
            <span className="inline-flex gap-1">
              <Button size="sm" onClick={() => send("accept")}>
                Accept
              </Button>
              <Button size="sm" variant="subtle" onClick={() => send("reject")}>
                Reject
              </Button>
            </span>
          );
        },
      },
    ],
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [kind, locked, decided],
  );
  const counts = q.data?.bucket_counts ?? {};
  return (
    <div className="flex flex-col gap-3">
      <FilterChips
        value={bucket}
        onChange={(b) => {
          setBucket(b);
          setOffset(0);
        }}
        options={BUCKETS.map((b) => ({ value: b, label: enumLabel("gstBucket", b), count: counts[b] ?? 0 }))}
      />
      {bucket === "probable" && (
        <Banner tone="info" title="Probable matches are never accepted automatically">
          Decisions apply on the next run.
        </Banner>
      )}
      <DataTable
        caption={`${kind === "itc" ? "ITC" : "Outward"} reconciliation`}
        columns={columns}
        data={q.data?.items}
        loading={q.isLoading}
        error={q.error}
        rowId={(r) => r.id}
        paging={q.data ? { total: q.data.total, limit: 100, offset, onChange: setOffset } : undefined}
        emptyTitle={`Nothing ${enumLabel("gstBucket", bucket).toLowerCase()}`}
        toolbar={
          <SearchBox
            value={supplier}
            onChange={(v) => {
              setSupplier(v);
              setOffset(0);
            }}
            placeholder="Party name or GSTIN"
          />
        }
      />
    </div>
  );
}

// ------------------------------------------------------------------ summary
const SRC_COLS = ["taxable", "igst", "cgst", "sgst", "cess"] as const;
function SourceCells({ v }: { v: GstSourceAmounts }) {
  if (!v)
    return (
      <td colSpan={SRC_COLS.length} className="px-3 text-center text-meta text-muted">
        Not uploaded
      </td>
    );
  if (v.tax !== undefined && v.taxable === undefined)
    return (
      <td colSpan={SRC_COLS.length} className="num px-3">
        {z(v.tax)}
      </td>
    );
  return (
    <>
      {SRC_COLS.map((c) => (
        <td key={c} className="num px-3">
          {z(v[c] ?? null)}
        </td>
      ))}
    </>
  );
}

function SummaryView({ runId }: { runId: string }) {
  const q = useRunOutput(runId, ["m9-summary"], () =>
    unwrap<GstSummary>(api.GET("/api/v1/audit-runs/{run_id}/m9/summary", { params: { path: { run_id: runId } } })),
  );
  const [section, setSection] = React.useState("outward");
  if (q.error) return <ErrorPanel error={q.error} />;
  if (!q.data) return <Skeleton className="h-64 w-full" />;
  const periods: GstSummaryPeriod[] = [...q.data.monthly, q.data.annual];
  const sources = Object.keys(periods[0]?.rows[section] ?? {});
  return (
    <div className="flex flex-col gap-3">
      <FilterChips
        value={section}
        onChange={setSection}
        options={["outward", "itc", "rcm"].map((s) => ({
          value: s,
          label: s === "itc" ? "Input tax credit" : s === "rcm" ? "Reverse charge" : "Outward supplies",
        }))}
      />
      <div className="overflow-x-auto rounded-panel border border-rule bg-surface">
        <table className="w-full text-table">
          <caption className="sr-only">GST monthly summary</caption>
          <thead className="bg-sunk text-meta text-muted">
            <tr>
              <th className="h-8 px-3 text-left font-medium">Period</th>
              <th className="px-3 text-left font-medium">Source</th>
              {section === "rcm" ? (
                <th className="px-3 text-right font-medium">Tax</th>
              ) : (
                SRC_COLS.map((c) => (
                  <th key={c} className="px-3 text-right font-medium">
                    {c === "taxable" ? "Taxable" : c.toUpperCase()}
                  </th>
                ))
              )}
            </tr>
          </thead>
          <tbody>
            {periods.map((p) =>
              sources.map((s, i) => (
                <tr
                  key={`${p.period}-${s}`}
                  className={cn(
                    "h-row",
                    i === 0 ? "border-t-2 border-rule" : "border-t border-rule/60",
                    p.period === "FY" && "font-medium",
                  )}
                >
                  <td className="px-3 text-ink">
                    {i === 0 ? (p.period === "FY" ? "Whole year" : formatMonth(p.period)) : ""}
                  </td>
                  <td className="px-3 text-muted">
                    {s === "books" ? "Books" : s.toUpperCase().replace("GSTR", "GSTR-")}
                  </td>
                  <SourceCells v={(p.rows[section] ?? {})[s] ?? null} />
                </tr>
              )),
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ clause 44
function Clause44View({ runId }: { runId: string }) {
  const q = useRunOutput(runId, ["m9-c44"], () =>
    unwrap<Clause44>(api.GET("/api/v1/audit-runs/{run_id}/m9/clause44", { params: { path: { run_id: runId } } })),
  );
  if (q.error) return <ErrorPanel error={q.error} />;
  if (!q.data) return <Skeleton className="h-64 w-full" />;
  const t = q.data.table;
  const labels: [string, string][] = [
    ["total", "Total expenditure"],
    ["exempt_nil", "Exempt or nil-rated"],
    ["composition", "From composition dealers"],
    ["other_registered", "From other registered entities"],
    ["total_registered", "Total from registered entities"],
    ["unregistered", "From unregistered entities"],
  ];
  return (
    <div className="flex flex-col gap-5">
      <Panel title="Clause 44: break-up of expenditure" bodyClassName="p-0">
        <table className="w-full text-table">
          <tbody>
            {labels.map(([k, l]) => (
              <tr key={k} className="h-row border-t border-rule first:border-0">
                <td className="px-4 text-ink">{l}</td>
                <td className="num px-4">{formatMoney(t[k] ?? null)}</td>
              </tr>
            ))}
            <tr className="h-row border-t border-rule">
              <td className="px-4 text-meta text-muted">of which unregistered, registration type unknown</td>
              <td className="num px-4 text-muted">{formatMoney(t.unregistered_unknown ?? null)}</td>
            </tr>
            <tr className="h-row border-t border-rule">
              <td className="px-4 text-meta text-muted">
                memo: registered supplier, no GST on the voucher, ledger not listed as exempt
              </td>
              <td className="num px-4 text-muted">{formatMoney(t.registered_no_gst_unclassified ?? null)}</td>
            </tr>
          </tbody>
        </table>
      </Panel>
      <DataTable
        caption="Clause 44 by party"
        columns={[
          { header: "Party", id: "n", cell: ({ row }) => row.original.party_name },
          {
            header: "Registration",
            id: "r",
            cell: ({ row }) => enumLabel("partyGstType", row.original.registration_type),
          },
          { header: "Column", id: "c", cell: ({ row }) => humanize(row.original.column) },
          { header: "Vouchers", id: "v", meta: { align: "right" }, cell: ({ row }) => row.original.vouchers },
          { header: "Amount", id: "a", meta: { align: "right" }, cell: ({ row }) => formatMoney(row.original.amount) },
        ]}
        data={q.data.parties}
        rowId={(r) => r.party_key}
        emptyTitle="No party expenditure"
        hideToolbar
        maxHeight="50vh"
      />
      {q.data.excluded.length > 0 && (
        <section className="flex flex-col gap-2">
          <h2 className="text-section font-medium text-ink">Left out of clause 44</h2>
          <DataTable
            caption="Excluded ledgers"
            columns={[
              { header: "Ledger", id: "l", cell: ({ row }) => row.original.ledger },
              { header: "Head", id: "h", cell: ({ row }) => row.original.head ?? "–" },
              { header: "Reason", id: "r", cell: ({ row }) => row.original.reason },
              {
                header: "Amount",
                id: "a",
                meta: { align: "right" },
                cell: ({ row }) => formatMoney(row.original.amount),
              },
            ]}
            data={q.data.excluded}
            rowId={(r) => r.ledger_key}
            hideToolbar
            maxHeight="40vh"
          />
        </section>
      )}
    </div>
  );
}

export default function GstRoutes() {
  const { id } = useEngagementCtx();
  const base = `/e/${id}/tax/gst`;
  const pinned = (node: (r: string) => React.ReactNode) => (
    <RunPinned stageKey="m9.gst" label="GST reconciliation">
      {node}
    </RunPinned>
  );
  return (
    <EPage
      title="GST"
      subtitle="Books reconciled to the returns on the portal, and the clause 44 break-up of expenditure."
      wide
    >
      <LinkTabs
        tabs={[
          { to: `${base}/data`, label: "Portal data" },
          { to: `${base}/itc`, label: "Input tax credit" },
          { to: `${base}/outward`, label: "Outward supplies" },
          { to: `${base}/summary`, label: "Monthly summary" },
          { to: `${base}/clause44`, label: "Clause 44" },
          { to: `${base}/settings`, label: "Settings" },
        ]}
      />
      <Routes>
        <Route index element={<Navigate to={`${base}/data`} replace />} />
        <Route path="data" element={<DataView />} />
        <Route
          path="itc"
          element={pinned((r) => (
            <ReconView runId={r} kind="itc" />
          ))}
        />
        <Route
          path="outward"
          element={pinned((r) => (
            <ReconView runId={r} kind="outward" />
          ))}
        />
        <Route
          path="summary"
          element={pinned((r) => (
            <SummaryView runId={r} />
          ))}
        />
        <Route
          path="clause44"
          element={pinned((r) => (
            <Clause44View runId={r} />
          ))}
        />
        <Route path="settings" element={<InputsSection prefixes={["m9."]} />} />
      </Routes>
    </EPage>
  );
}

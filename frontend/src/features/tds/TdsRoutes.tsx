/** TDS (FRONTEND_PLAN §8.14): deductor side (payees, deposits, clause 34) and 26AS / AIS credits. */
import * as React from "react";
import { Link, Navigate, Route, Routes } from "react-router-dom";
import type { ColumnDef } from "@tanstack/react-table";
import { toast } from "sonner";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError } from "@/api/errors";
import { api, unwrap } from "@/api/client";
import { uploadFile } from "@/api/download";
import { qk } from "@/api/queryKeys";
import type {
  Json,
  JsonObject,
  TdsCredit,
  TdsDeposits,
  TdsEvent,
  TdsFile,
  TdsPayeeSections,
  TdsRow,
} from "@/api/types";
import { Button } from "@/components/ui/button";
import { Field, NativeSelect } from "@/components/ui/form-controls";
import { Drawer } from "@/components/ui/overlay";
import { LinkTabs } from "@/components/ui/tabs";
import { Panel, Skeleton } from "@/components/ui/misc";
import { DataTable } from "@/components/data/DataTable";
import { Chip, DateText, EnumChip } from "@/components/data/display";
import { FilterChips, FilterSelect, SearchBox } from "@/components/data/filters";
import { EmptyState, ErrorPanel, ReadOnlyNote } from "@/components/feedback/feedback";
import { enumLabel, enumOptions } from "@/lib/enums";
import { formatDateTime, formatMoney, formatMonth, formatPct, humanize } from "@/lib/format";
import { useOverlayParam } from "@/lib/hooks";
import { EPage } from "@/features/engagement/EPage";
import { useEngagementCtx } from "@/features/engagement/context";
import { InputsSection } from "@/features/inputs/InputsPage";
import { FilePicker } from "@/features/data/components";
import { RunPinned, useRunOutput } from "@/features/procedures/RunPinned";

const z = (v: string | null | undefined) => formatMoney(v, { zero: "–" });
const SECTIONS = ["194A", "194C", "194H", "194I_a", "194I_b", "194J_a", "194J_b", "194Q", "194R", "194T", "195"];
const sectionLabel = (s: string) => s.replace("_a", "(a)").replace("_b", "(b)");

function usePayees(runId: string, p: { section?: string; status?: string; search?: string; offset?: number }) {
  return useRunOutput(runId, ["m10-payees", p], () =>
    unwrap<TdsPayeeSections>(
      api.GET("/api/v1/audit-runs/{run_id}/m10/payee-sections", {
        params: { path: { run_id: runId }, query: { ...p, limit: 100 } },
      }),
    ),
  );
}

function Totals({ t }: { t: Record<string, string> }) {
  const items: [string, string, React.ReactNode?][] = [
    ["base_total", "Payments and credits"],
    ["expected_tds", "TDS expected"],
    ["deducted_tds", "TDS deducted"],
    ["short_tds", "Short deducted"],
    ["not_deducted_tds", "Not deducted"],
    ["interest_estimate", "Interest", <ReadOnlyNote key="e">Estimate</ReadOnlyNote>],
    ["lead_amount_40a", "40(a)(ia) amount", <ReadOnlyNote key="l">Lead</ReadOnlyNote>],
  ];
  return (
    <dl className="grid grid-cols-2 gap-px overflow-hidden rounded-panel border border-rule bg-rule md:grid-cols-4 xl:grid-cols-7">
      {items.map(([k, l, note]) => (
        <div key={k} className="flex flex-col gap-1 bg-surface px-4 py-3">
          <dt className="flex items-center gap-1.5 text-meta text-muted">
            {l} {note}
          </dt>
          <dd className="tabular text-lead text-ink">₹{formatMoney(t[k] ?? "0.00")}</dd>
        </div>
      ))}
    </dl>
  );
}

function EventsDrawer({ runId }: { runId: string }) {
  const [key, , close] = useOverlayParam("payee");
  const [, openVoucher] = useOverlayParam("voucher");
  const [payee, section] = (key ?? "").split("|");
  const q = useRunOutput(
    runId,
    ["m10-events", key],
    () =>
      unwrap<{ items: TdsEvent[] }>(
        api.GET("/api/v1/audit-runs/{run_id}/m10/events", {
          params: { path: { run_id: runId }, query: { payee_key: payee, section } },
        }),
      ),
    !!key,
  );
  const columns = React.useMemo<ColumnDef<TdsEvent, unknown>[]>(
    () => [
      { header: "Date", id: "d", cell: ({ row }) => <DateText value={row.original.event_date} /> },
      { header: "Event", id: "t", cell: ({ row }) => humanize(row.original.event_type) },
      {
        header: "Ledger",
        id: "l",
        cell: ({ row }) => <span className="block max-w-[10rem] truncate">{row.original.expense_ledger ?? "–"}</span>,
      },
      { header: "Base", id: "b", meta: { align: "right" }, cell: ({ row }) => z(row.original.deductible_base) },
      { header: "Rate", id: "r", meta: { align: "right" }, cell: ({ row }) => formatPct(row.original.rate_pct) },
      { header: "Expected", id: "e", meta: { align: "right" }, cell: ({ row }) => z(row.original.expected_tds) },
      { header: "Deducted", id: "x", meta: { align: "right" }, cell: ({ row }) => z(row.original.tds_deducted) },
      {
        header: "",
        id: "f",
        cell: ({ row }) => (row.original.allocation_estimated ? <ReadOnlyNote>Estimate</ReadOnlyNote> : null),
      },
    ],
    [],
  );
  return (
    <Drawer
      open={!!key}
      onOpenChange={(o) => !o && close()}
      title={q.data?.items[0]?.payee_name ?? payee}
      subtitle={section ? `Section ${sectionLabel(section)}` : undefined}
      width="w-[min(900px,100vw)]"
    >
      <DataTable
        caption="TDS events"
        columns={columns}
        data={q.data?.items}
        loading={q.isLoading}
        error={q.error}
        rowId={(_r, i) => String(i)}
        onRowClick={(r) => r.voucher_id && openVoucher(r.voucher_id)}
        hideToolbar
        emptyTitle="No events"
        maxHeight="70vh"
      />
    </Drawer>
  );
}

function PayeesView({ runId, overview }: { runId: string; overview?: boolean }) {
  const { id } = useEngagementCtx();
  const [section, setSection] = React.useState("");
  const [status, setStatus] = React.useState("");
  const [search, setSearch] = React.useState("");
  const [offset, setOffset] = React.useState(0);
  const [, openPayee] = useOverlayParam("payee");
  const q = usePayees(runId, {
    section: section || undefined,
    status: status || undefined,
    search: search || undefined,
    offset,
  });
  const noOutput = q.error instanceof ApiError && q.error.status === 404;
  const columns = React.useMemo<ColumnDef<TdsRow, unknown>[]>(
    () => [
      {
        header: "Payee",
        id: "p",
        meta: { fixed: true },
        cell: ({ row }) => (
          <div className="max-w-[16rem] py-1">
            <div className="truncate font-medium">{row.original.payee_name}</div>
            <div className="ids text-meta text-muted">{row.original.pan ?? "No PAN"}</div>
          </div>
        ),
      },
      { header: "Section", id: "s", cell: ({ row }) => sectionLabel(row.original.section) },
      {
        header: "Applicability",
        id: "a",
        cell: ({ row }) => <EnumChip table="tdsApplicability" value={row.original.applicability} icon={false} />,
      },
      { header: "Base", id: "b", meta: { align: "right" }, cell: ({ row }) => z(row.original.deductible_base) },
      { header: "Expected", id: "e", meta: { align: "right" }, cell: ({ row }) => z(row.original.expected_tds) },
      { header: "Deducted", id: "d", meta: { align: "right" }, cell: ({ row }) => z(row.original.deducted_tds) },
      { header: "Deposited", id: "dp", meta: { align: "right" }, cell: ({ row }) => z(row.original.deposited_tds) },
      {
        header: "Interest (estimate)",
        id: "i",
        meta: { align: "right" },
        cell: ({ row }) => z(row.original.interest_estimate),
      },
      {
        header: "Issues",
        id: "iss",
        cell: ({ row }) => (
          <span className="flex max-w-[16rem] flex-wrap gap-1 py-1">
            {row.original.issues.map((x) => (
              <EnumChip key={x} table="tdsIssue" value={x} />
            ))}
          </span>
        ),
      },
    ],
    [],
  );
  if (noOutput)
    return (
      <EmptyState
        title="No TDS-relevant payments in this run"
        body="The TDS procedure ran, but no ledger carries a decided TDS section tag (for example tds:194C). Set the sections in the ledger mapping, approve it, and run TDS again."
        action={
          <Link to={`/e/${id}/mapping`} className="text-ink-blue hover:underline">
            Open ledger mapping
          </Link>
        }
      />
    );
  return (
    <div className="flex flex-col gap-4">
      {overview && q.data && <Totals t={q.data.totals} />}
      {overview && (
        <p className="text-meta text-muted">
          Interest figures are estimates and 40(a)(ia) amounts are leads for your review. Rates, thresholds and due
          dates come from the rule pack and are marked [VERIFY] until a CA confirms them.
        </p>
      )}
      <DataTable
        caption="TDS by payee and section"
        columns={columns}
        data={q.data?.items}
        loading={q.isLoading}
        error={q.error}
        rowId={(r) => `${r.payee_key}|${r.section}`}
        onRowClick={(r) => openPayee(`${r.payee_key}|${r.section}`)}
        paging={q.data ? { total: q.data.total, limit: 100, offset, onChange: setOffset } : undefined}
        emptyTitle="No payees match"
        toolbar={
          <>
            <SearchBox
              value={search}
              onChange={(v) => {
                setSearch(v);
                setOffset(0);
              }}
              placeholder="Payee or PAN"
            />
            <FilterSelect
              label="Section"
              value={section}
              onChange={(v) => {
                setSection(v);
                setOffset(0);
              }}
              options={SECTIONS.map((s) => ({ value: s, label: sectionLabel(s) }))}
            />
            <FilterSelect
              label="Status"
              value={status}
              onChange={(v) => {
                setStatus(v);
                setOffset(0);
              }}
              options={[
                ...enumOptions("tdsApplicability"),
                ...["not_deducted", "short", "excess", "not_deposited", "late_deposit", "has_lead"].map((x) => ({
                  value: x,
                  label: humanize(x),
                })),
              ]}
            />
          </>
        }
      />
      <EventsDrawer runId={runId} />
    </div>
  );
}

function DepositsView({ runId }: { runId: string }) {
  const q = useRunOutput(runId, ["m10-deposits"], () =>
    unwrap<TdsDeposits>(api.GET("/api/v1/audit-runs/{run_id}/m10/deposits", { params: { path: { run_id: runId } } })),
  );
  if (q.error) return <ErrorPanel error={q.error} />;
  if (!q.data) return <Skeleton className="h-64 w-full" />;
  return (
    <div className="flex flex-col gap-5">
      <Panel
        title="By month of deduction"
        description="Deposits are matched to deductions oldest first."
        bodyClassName="p-0 overflow-x-auto"
      >
        <table className="w-full text-table">
          <caption className="sr-only">Deposit calendar</caption>
          <thead className="bg-sunk text-meta text-muted">
            <tr>
              {["Month", "Deducted", "Covered", "Uncovered", "Due", "Paid on", "Delay", "Status"].map((h, i) => (
                <th key={h} className={`h-8 px-3 font-medium ${i > 0 && i < 4 ? "text-right" : "text-left"}`}>
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {q.data.calendar.map((c) => (
              <tr key={c.month} className="h-row border-t border-rule">
                <td className="px-3 text-ink">{formatMonth(c.month)}</td>
                <td className="num px-3">{z(c.deducted)}</td>
                <td className="num px-3">{z(c.covered)}</td>
                <td className="num px-3">{z(c.uncovered)}</td>
                <td className="px-3">
                  <DateText value={c.due_date} />
                </td>
                <td className="px-3">
                  <DateText value={c.paid_on} />
                </td>
                <td className="px-3 tabular">{c.delay_days ? `${c.delay_days} days` : "–"}</td>
                <td className="px-3">
                  <EnumChip table="depositStatus" value={c.status} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </Panel>
      <DataTable
        caption="Deposits"
        columns={[
          { header: "Month", id: "m", cell: ({ row }) => formatMonth(row.original.month) },
          { header: "Section", id: "s", cell: ({ row }) => sectionLabel(row.original.section) },
          { header: "Amount", id: "a", meta: { align: "right" }, cell: ({ row }) => formatMoney(row.original.amount) },
          { header: "Paid on", id: "p", cell: ({ row }) => <DateText value={row.original.paid_on} /> },
          { header: "Challan", id: "c", cell: ({ row }) => row.original.challan_no ?? "–" },
          { header: "Source", id: "src", cell: ({ row }) => humanize(row.original.source) },
        ]}
        data={q.data.items}
        rowId={(_r, i) => String(i)}
        emptyTitle="No TDS deposits found"
        hideToolbar
        maxHeight="50vh"
      />
    </div>
  );
}

function Clause34View({ runId }: { runId: string }) {
  const q = useRunOutput(runId, ["m10-c34"], () =>
    unwrap<Record<string, Json>>(
      api.GET("/api/v1/audit-runs/{run_id}/m10/clause34", { params: { path: { run_id: runId } } }),
    ),
  );
  const [tab, setTab] = React.useState("34a");
  if (q.error) return <ErrorPanel error={q.error} />;
  if (!q.data) return <Skeleton className="h-64 w-full" />;
  const rows = (q.data[tab] ?? []) as JsonObject[];
  const cols = rows.length ? Object.keys(rows[0]) : [];
  return (
    <div className="flex flex-col gap-3">
      <FilterChips
        value={tab}
        onChange={setTab}
        options={[
          { value: "34a", label: "34(a) deduction and deposit" },
          { value: "34b", label: "34(b) statements" },
          { value: "34c", label: "34(c) interest" },
        ]}
      />
      {tab === "34c" && <ReadOnlyNote className="self-start">Estimate</ReadOnlyNote>}
      <div className="overflow-x-auto rounded-panel border border-rule bg-surface">
        {rows.length === 0 ? (
          <p className="px-4 py-5 text-body text-muted">Nothing to report.</p>
        ) : (
          <table className="w-full text-table">
            <caption className="sr-only">Clause {tab}</caption>
            <thead className="bg-sunk text-meta text-muted">
              <tr>
                {cols.map((c) => (
                  <th key={c} className="h-8 whitespace-nowrap px-3 text-left font-medium">
                    {humanize(c)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((r, i) => (
                <tr key={i} className="h-row border-t border-rule">
                  {cols.map((c) => {
                    const v = r[c];
                    const money = typeof v === "string" && /^-?\d+\.\d{2}$/.test(v);
                    return (
                      <td key={c} className={money ? "num px-3" : "px-3 text-ink"}>
                        {money
                          ? formatMoney(v as string, { zero: "–" })
                          : v === null || v === undefined
                            ? "–"
                            : typeof v === "object"
                              ? JSON.stringify(v)
                              : String(v)}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
      {q.data.note ? <p className="text-meta text-muted">{String(q.data.note)}</p> : null}
    </div>
  );
}

// ------------------------------------------------------------------ 26AS / AIS
function CreditsView() {
  const { id, locked } = useEngagementCtx();
  const qc = useQueryClient();
  const files = useQuery({
    queryKey: qk.tdsFiles(id),
    queryFn: () =>
      unwrap<{ items: TdsFile[] }>(
        api.GET("/api/v1/engagements/{engagement_id}/tds-files", { params: { path: { engagement_id: id } } }),
      ),
  });
  const [kind, setKind] = React.useState("26as");
  const [file, setFile] = React.useState<File | null>(null);
  const [busy, setBusy] = React.useState(false);
  const upload = async () => {
    if (!file) return;
    setBusy(true);
    try {
      const r = await uploadFile<TdsFile>(`/api/v1/engagements/${id}/tds-files`, file, { fields: { kind } });
      if (r.status === "failed") toast.error(`Stored but not usable: ${r.error ?? "unreadable file"}`);
      else toast.success(`${kind === "26as" ? "Form 26AS" : "AIS"} uploaded`);
      setFile(null);
      void qc.invalidateQueries({ queryKey: qk.tdsFiles(id) });
      void qc.invalidateQueries({ queryKey: qk.stageStatus(id) });
    } catch (e) {
      toast.error(e instanceof ApiError ? e.detail : "Upload failed");
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="flex flex-col gap-5">
      {!locked && (
        <Panel
          title="Upload Form 26AS or AIS"
          description="The text download from the portal. A PDF cannot be read; a file for another PAN or year is stored as failed with the reason."
        >
          <div className="flex flex-col gap-3">
            <Field label="File type">
              <NativeSelect value={kind} onChange={(e) => setKind(e.target.value)} className="w-56">
                <option value="26as">Form 26AS (text)</option>
                <option value="ais">AIS / TIS (text)</option>
              </NativeSelect>
            </Field>
            <FilePicker
              file={file}
              onFile={setFile}
              onClear={() => setFile(null)}
              accept=".txt,.csv"
              hint="Text download from the income-tax portal"
            />
            {file && (
              <div>
                <Button variant="primary" loading={busy} onClick={() => void upload()}>
                  Upload
                </Button>
              </div>
            )}
          </div>
        </Panel>
      )}
      <DataTable
        caption="26AS and AIS files"
        columns={[
          { header: "Type", id: "k", cell: ({ row }) => (row.original.kind === "26as" ? "Form 26AS" : "AIS") },
          { header: "PAN", id: "p", cell: ({ row }) => <span className="ids">{row.original.pan ?? "–"}</span> },
          { header: "Year", id: "y", cell: ({ row }) => row.original.financial_year ?? "–" },
          { header: "File", id: "f", cell: ({ row }) => row.original.filename },
          {
            header: "Status",
            id: "s",
            cell: ({ row }) => (
              <span className="flex gap-1.5">
                <EnumChip table="portalFileStatus" value={row.original.status} />
                {!row.original.is_current && <Chip icon={false}>Superseded</Chip>}
              </span>
            ),
          },
          {
            header: "Error",
            id: "e",
            cell: ({ row }) => <span className="text-muted">{row.original.error ?? ""}</span>,
          },
          { header: "Uploaded", id: "u", cell: ({ row }) => formatDateTime(row.original.uploaded_at) },
        ]}
        data={files.data?.items}
        loading={files.isLoading}
        rowId={(r) => r.tds_file_id}
        emptyTitle="No 26AS or AIS uploaded"
        hideToolbar
        maxHeight="none"
      />
      <section className="flex flex-col gap-2">
        <h2 className="text-section font-medium text-ink">Reconciliation with the books</h2>
        <RunPinned stageKey="m10.credits" label="TDS credits">
          {(runId) => <CreditsRecon runId={runId} />}
        </RunPinned>
      </section>
    </div>
  );
}

function CreditsRecon({ runId }: { runId: string }) {
  const [bucket, setBucket] = React.useState("variance");
  const q = useRunOutput(runId, ["m10-credits", bucket], () =>
    unwrap<{ items: TdsCredit[]; bucket_counts: Record<string, number>; total: number }>(
      api.GET("/api/v1/audit-runs/{run_id}/m10/credits", { params: { path: { run_id: runId }, query: { bucket } } }),
    ),
  );
  return (
    <div className="flex flex-col gap-3">
      <FilterChips
        value={bucket}
        onChange={setBucket}
        options={["matched", "variance", "books_only", "26as_only"].map((b) => ({
          value: b,
          label: enumLabel("creditBucket", b),
          count: q.data?.bucket_counts[b] ?? null,
        }))}
      />
      <DataTable
        caption="TDS credits"
        columns={[
          { header: "Deductor", id: "d", cell: ({ row }) => row.original.deductor_name },
          { header: "TAN", id: "t", cell: ({ row }) => <span className="ids">{row.original.portal?.tan ?? "–"}</span> },
          {
            header: "Income in books",
            id: "bi",
            meta: { align: "right" },
            cell: ({ row }) => z(row.original.books?.income),
          },
          { header: "TDS in books", id: "bt", meta: { align: "right" }, cell: ({ row }) => z(row.original.books?.tds) },
          {
            header: "Amount per portal",
            id: "pa",
            meta: { align: "right" },
            cell: ({ row }) => z(row.original.portal?.amount),
          },
          {
            header: "TDS per portal",
            id: "pt",
            meta: { align: "right" },
            cell: ({ row }) => z(row.original.portal?.tds),
          },
          {
            header: "TDS difference",
            id: "dt",
            meta: { align: "right" },
            cell: ({ row }) => formatMoney(row.original.differences?.tds ?? null, { parens: true, zero: "–" }),
          },
        ]}
        data={q.data?.items}
        loading={q.isLoading}
        error={q.error}
        rowId={(r) => r.deductor_key}
        emptyTitle="Nothing in this bucket"
        hideToolbar
      />
    </div>
  );
}

export default function TdsRoutes() {
  const { id } = useEngagementCtx();
  const base = `/e/${id}/tax/tds`;
  const pinned = (node: (r: string) => React.ReactNode) => (
    <RunPinned stageKey="m10.tds" label="TDS compliance">
      {node}
    </RunPinned>
  );
  return (
    <EPage
      title="TDS"
      subtitle="Deduction and deposit as the deductor, clause 34, and TDS credits as the deductee."
      wide
    >
      <LinkTabs
        tabs={[
          { to: `${base}/overview`, label: "Overview" },
          { to: `${base}/payees`, label: "Payees" },
          { to: `${base}/deposits`, label: "Deposits" },
          { to: `${base}/clause34`, label: "Clause 34" },
          { to: `${base}/credits`, label: "26AS and AIS" },
          { to: `${base}/settings`, label: "Settings" },
        ]}
      />
      <Routes>
        <Route index element={<Navigate to={`${base}/overview`} replace />} />
        <Route
          path="overview"
          element={pinned((r) => (
            <PayeesView runId={r} overview />
          ))}
        />
        <Route
          path="payees"
          element={pinned((r) => (
            <PayeesView runId={r} />
          ))}
        />
        <Route
          path="deposits"
          element={pinned((r) => (
            <DepositsView runId={r} />
          ))}
        />
        <Route
          path="clause34"
          element={pinned((r) => (
            <Clause34View runId={r} />
          ))}
        />
        <Route path="credits" element={<CreditsView />} />
        <Route path="settings" element={<InputsSection prefixes={["tds."]} />} />
      </Routes>
    </EPage>
  );
}

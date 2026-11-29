/** Audit procedures (FRONTEND_PLAN §8.10): M4 outputs, cash, M6 scrutiny, M7 journal entry testing. */
import * as React from "react";
import { Navigate, Route, Routes, useNavigate } from "react-router-dom";
import type { ColumnDef } from "@tanstack/react-table";
import { Download, Plus } from "lucide-react";
import Big from "big.js";
import { toast } from "sonner";
import { Bar, BarChart, Legend, ResponsiveContainer, Tooltip as RTooltip, XAxis, YAxis } from "recharts";
import { api, unwrap } from "@/api/client";
import { downloadFile } from "@/api/download";
import type { CashSummaryRow, Finding, Json, JetEntry, JetProfile, OpeningRow, Page } from "@/api/types";
import { useQuery } from "@tanstack/react-query";
import { Button } from "@/components/ui/button";
import { NativeSelect, Segmented } from "@/components/ui/form-controls";
import { LinkTabs } from "@/components/ui/tabs";
import { Panel, Skeleton } from "@/components/ui/misc";
import { DataTable } from "@/components/data/DataTable";
import { AuditTick, Chip, DateText, EnumChip, NetAmount } from "@/components/data/display";
import { FilterChips, FilterSelect, SearchBox } from "@/components/data/filters";
import { Banner, ErrorPanel } from "@/components/feedback/feedback";
import { enumLabel, enumOptions, JET_ATTRIBUTES } from "@/lib/enums";
import { formatCount, formatMoney, formatMonth, humanize } from "@/lib/format";
import { useOverlayParam } from "@/lib/hooks";
import { cn } from "@/lib/utils";
import { tokenColor } from "@/app/theme";
import { EPage } from "@/features/engagement/EPage";
import { useEngagementCtx } from "@/features/engagement/context";
import { useInputs, useSaveInput } from "@/features/engagement/api";
import { useFindings } from "@/features/findings/api";
import { InputsSection } from "@/features/inputs/InputsPage";
import { rowsOf } from "@/features/inputs/InputField";
import { RunPinned, useRunOutput } from "./RunPinned";

type Row = Record<string, Json>;
const z = (v: Json | undefined) => formatMoney(v === null || v === undefined ? null : String(v), { zero: "–" });
const big = (v: Json | undefined) => {
  try {
    return new Big(String(v ?? "0") || "0");
  } catch {
    return new Big(0);
  }
};

/** Local view switcher (results / settings) for a procedure page. */
function useSubTabs(tabs: [string, string][]) {
  const [active, setActive] = React.useState(tabs[0][0]);
  const node = (
    <nav className="flex gap-5 border-b border-rule" aria-label="Views">
      {tabs.map(([k, l]) => (
        <button
          key={k}
          onClick={() => setActive(k)}
          className={cn(
            "-mb-px border-b-2 px-0.5 pb-2 pt-1 text-body",
            active === k ? "border-ink font-medium text-ink" : "border-transparent text-muted hover:text-ink",
          )}
        >
          {l}
        </button>
      ))}
    </nav>
  );
  return { active, node };
}

// ------------------------------------------------------------------ opening balances
function LinkHelper() {
  const { id, locked } = useEngagementCtx();
  const q = useQuery({
    queryKey: ["prior-year-candidates", id],
    queryFn: () =>
      unwrap<{
        candidates: { engagement_id: string; fy_label: string; has_active_snapshot: boolean }[];
        selected_engagement_id: string | null;
        unlinked_prior_year: { ledger_name: string; closing_net: string }[];
        unlinked_current_year: { ledger_name: string; opening_net: string }[];
      }>(
        api.GET("/api/v1/engagements/{engagement_id}/prior-year/candidates", {
          params: { path: { engagement_id: id } },
        }),
      ),
  });
  const inputs = useInputs(id);
  const save = useSaveInput(id);
  const [py, setPy] = React.useState("");
  const [cy, setCy] = React.useState("");
  const existing = rowsOf(inputs.data?.items.find((i) => i.key === "prior_year.ledger_links")?.value ?? null);
  if (!q.data) return <Skeleton className="h-24 w-full" />;
  const d = q.data;
  return (
    <Panel
      title="Link prior-year ledgers"
      description="When a ledger was renamed, link last year's name to this year's so the balances are compared."
    >
      {d.candidates.length === 0 ? (
        <p className="text-body text-muted">
          No earlier engagement of this client in the app. Use an uploaded prior-year trial balance in the settings tab
          instead.
        </p>
      ) : d.unlinked_prior_year.length === 0 && d.unlinked_current_year.length === 0 ? (
        <p className="flex items-center gap-2 text-body text-ink">
          <AuditTick /> Every balance-sheet ledger is linked.
        </p>
      ) : (
        <div className="flex flex-col gap-3">
          <div className="flex flex-wrap items-end gap-2">
            <label className="flex flex-col gap-1 text-meta text-muted">
              Prior-year ledger
              <NativeSelect value={py} onChange={(e) => setPy(e.target.value)} className="w-64">
                <option value="">Choose</option>
                {d.unlinked_prior_year.map((l) => (
                  <option key={l.ledger_name} value={l.ledger_name}>
                    {l.ledger_name} ({formatMoney(l.closing_net)})
                  </option>
                ))}
              </NativeSelect>
            </label>
            <label className="flex flex-col gap-1 text-meta text-muted">
              This year's ledger
              <NativeSelect value={cy} onChange={(e) => setCy(e.target.value)} className="w-64">
                <option value="">Choose</option>
                {d.unlinked_current_year.map((l) => (
                  <option key={l.ledger_name} value={l.ledger_name}>
                    {l.ledger_name} ({formatMoney(l.opening_net)})
                  </option>
                ))}
              </NativeSelect>
            </label>
            <Button
              disabled={!py || !cy || locked}
              loading={save.isPending}
              onClick={() =>
                save.mutate(
                  {
                    key: "prior_year.ledger_links",
                    value: { rows: [...existing, { py_ledger_name: py, cy_ledger_name: cy }] } as Json,
                  },
                  {
                    onSuccess: () => {
                      toast.success("Link saved. Re-run opening balances to use it.");
                      setPy("");
                      setCy("");
                      void q.refetch();
                    },
                  },
                )
              }
            >
              <Plus /> Link
            </Button>
          </div>
          <p className="text-meta text-muted">
            {d.unlinked_prior_year.length} prior-year and {d.unlinked_current_year.length} current-year ledgers are
            unlinked.
          </p>
        </div>
      )}
    </Panel>
  );
}

function OpeningPage() {
  const [status, setStatus] = React.useState<string>("");
  const { active, node } = useSubTabs([
    ["results", "Comparison"],
    ["settings", "Prior-year source"],
  ]);
  const columns = React.useMemo<ColumnDef<OpeningRow, unknown>[]>(
    () => [
      {
        header: "Ledger (this year)",
        id: "cy",
        cell: ({ row }) => row.original.cy_ledger_key ?? <span className="text-muted">–</span>,
      },
      {
        header: "Ledger (prior year)",
        id: "py",
        cell: ({ row }) => row.original.py_ledger_key ?? <span className="text-muted">–</span>,
      },
      {
        header: "Linked by",
        id: "link",
        cell: ({ row }) => <span className="text-muted">{humanize(row.original.link_method)}</span>,
      },
      {
        header: "Opening this year",
        id: "cyo",
        meta: { align: "right" },
        cell: ({ row }) => <NetAmount value={row.original.cy_opening_net} />,
      },
      {
        header: "Closing prior year",
        id: "pyc",
        meta: { align: "right" },
        cell: ({ row }) => <NetAmount value={row.original.py_closing_net} />,
      },
      {
        header: "Difference",
        id: "diff",
        meta: { align: "right" },
        cell: ({ row }) => formatMoney(row.original.difference_net, { parens: true, zero: "–" }),
      },
      {
        header: "Status",
        id: "status",
        cell: ({ row }) => <EnumChip table="openingStatus" value={row.original.status} />,
      },
    ],
    [],
  );
  return (
    <div className="flex flex-col gap-4">
      {node}
      {active === "settings" ? (
        <InputsSection
          prefixes={["prior_year.", "m4.opening_tolerance"]}
          description="Where last year's closing balances come from. Download the template to upload a prior-year trial balance."
        />
      ) : (
        <RunPinned stageKey="m4.opening_balances" label="Opening balances">
          {(runId) => <OpeningTable runId={runId} status={status} setStatus={setStatus} columns={columns} />}
        </RunPinned>
      )}
      {active === "settings" && (
        <div>
          <Button
            variant="subtle"
            onClick={() => void downloadFile("/api/v1/m4/templates/prior-year-tb.csv", "prior-year-tb.csv")}
          >
            <Download /> Prior-year trial balance template
          </Button>
        </div>
      )}
      {active === "results" && <LinkHelper />}
    </div>
  );
}

function OpeningTable({
  runId,
  status,
  setStatus,
  columns,
}: {
  runId: string;
  status: string;
  setStatus: (s: string) => void;
  columns: ColumnDef<OpeningRow, unknown>[];
}) {
  const q = useRunOutput(runId, ["m4-opening", status], () =>
    unwrap<{ items: OpeningRow[] }>(
      api.GET("/api/v1/audit-runs/{run_id}/m4/opening-comparison", {
        params: { path: { run_id: runId }, query: { status: status || undefined } },
      }),
    ),
  );
  return (
    <DataTable
      caption="Opening balance comparison"
      columns={columns}
      data={q.data?.items}
      loading={q.isLoading}
      error={q.error}
      rowId={(_r, i) => String(i)}
      rowClassName={(r) => (r.status === "differs" ? "bg-danger/5" : undefined)}
      emptyTitle="Nothing to compare"
      emptyBody="No prior-year balances were available for this run."
      toolbar={
        <FilterSelect label="Status" value={status} onChange={setStatus} options={enumOptions("openingStatus")} />
      }
    />
  );
}

// ------------------------------------------------------------------ parties and ageing
function PartiesPage() {
  const [side, setSide] = React.useState<"receivable" | "payable">("receivable");
  const [search, setSearch] = React.useState("");
  const [ledger, setLedger] = React.useState<string | null>(null);
  return (
    <RunPinned stageKey="m4.party_balances" label="Party balances">
      {(runId) => (
        <PartiesBody
          runId={runId}
          side={side}
          setSide={setSide}
          search={search}
          setSearch={setSearch}
          ledger={ledger}
          setLedger={setLedger}
        />
      )}
    </RunPinned>
  );
}

function PartiesBody({
  runId,
  side,
  setSide,
  search,
  setSearch,
  ledger,
  setLedger,
}: {
  runId: string;
  side: "receivable" | "payable";
  setSide: (s: "receivable" | "payable") => void;
  search: string;
  setSearch: (s: string) => void;
  ledger: string | null;
  setLedger: (l: string | null) => void;
}) {
  const parties = useRunOutput(runId, ["m4-parties", side, search], () =>
    unwrap<{ items: Row[] }>(
      api.GET("/api/v1/audit-runs/{run_id}/m4/party-balances", {
        params: { path: { run_id: runId }, query: { side, search: search || undefined } },
      }),
    ),
  );
  const bills = useRunOutput(runId, ["m4-bills"], () =>
    unwrap<{ items: Row[] }>(
      api.GET("/api/v1/audit-runs/{run_id}/m4/open-bills", { params: { path: { run_id: runId } } }),
    ),
  );
  const buckets = React.useMemo(
    () => [...new Set((bills.data?.items ?? []).map((b) => String(b.age_bucket)))],
    [bills.data],
  );
  const byLedger = React.useMemo(() => {
    const m = new Map<string, Record<string, Big>>();
    (bills.data?.items ?? []).forEach((b) => {
      const k = String(b.ledger_id);
      const e = m.get(k) ?? {};
      e[String(b.age_bucket)] = (e[String(b.age_bucket)] ?? new Big(0)).plus(big(b.outstanding_amount));
      m.set(k, e);
    });
    return m;
  }, [bills.data]);
  const columns = React.useMemo<ColumnDef<Row, unknown>[]>(
    () => [
      {
        header: "Party",
        id: "name",
        meta: { fixed: true },
        cell: ({ row }) => <span className="font-medium">{String(row.original.ledger_name)}</span>,
      },
      {
        header: "Closing",
        id: "closing",
        meta: { align: "right" },
        cell: ({ row }) => <NetAmount value={String(row.original.closing_net)} />,
      },
      {
        header: "Bill-wise outstanding",
        id: "bw",
        meta: { align: "right" },
        cell: ({ row }) =>
          row.original.is_bill_wise ? (
            <NetAmount value={String(row.original.billwise_outstanding_net)} />
          ) : (
            <span className="text-meta text-muted">Not bill-wise</span>
          ),
      },
      {
        header: "Unallocated",
        id: "un",
        meta: { align: "right" },
        cell: ({ row }) => <NetAmount value={String(row.original.unallocated_net)} />,
      },
      {
        header: "Advance",
        id: "adv",
        meta: { align: "right" },
        cell: ({ row }) => <NetAmount value={String(row.original.advance_net)} />,
      },
      ...buckets.map(
        (b): ColumnDef<Row, unknown> => ({
          header: b,
          id: `bucket-${b}`,
          meta: { align: "right" },
          cell: ({ row }) =>
            formatMoney(byLedger.get(String(row.original.ledger_id))?.[b]?.toFixed(2) ?? null, { zero: "–" }),
        }),
      ),
    ],
    [buckets, byLedger],
  );
  const billCols = React.useMemo<ColumnDef<Row, unknown>[]>(
    () => [
      { header: "Bill", id: "bill", cell: ({ row }) => String(row.original.bill_name) },
      { header: "Bill date", id: "bd", cell: ({ row }) => <DateText value={row.original.bill_date as string} /> },
      { header: "Due", id: "due", cell: ({ row }) => <DateText value={row.original.due_date as string} /> },
      { header: "Original", id: "orig", meta: { align: "right" }, cell: ({ row }) => z(row.original.original_amount) },
      {
        header: "Outstanding",
        id: "out",
        meta: { align: "right" },
        cell: ({ row }) => z(row.original.outstanding_amount),
      },
      {
        header: "Age",
        id: "age",
        meta: { align: "right" },
        cell: ({ row }) => (row.original.age_days !== null ? `${row.original.age_days} days` : "–"),
      },
      { header: "Bucket", id: "bucket", cell: ({ row }) => String(row.original.age_bucket) },
      {
        header: "Origin",
        id: "origin",
        cell: ({ row }) => <span className="text-muted">{humanize(String(row.original.origin))}</span>,
      },
    ],
    [],
  );
  const chosen = parties.data?.items.find((p) => String(p.ledger_id) === ledger);
  return (
    <div className="flex flex-col gap-4">
      <DataTable
        caption="Party balances"
        columns={columns}
        data={parties.data?.items}
        loading={parties.isLoading}
        error={parties.error}
        rowId={(r) => String(r.ledger_id)}
        onRowClick={(r) => setLedger(String(r.ledger_id))}
        activeRowId={ledger}
        emptyTitle={`No ${side === "receivable" ? "receivables" : "payables"}`}
        toolbar={
          <>
            <Segmented
              value={side}
              onChange={(v) => {
                setSide(v);
                setLedger(null);
              }}
              options={[
                { value: "receivable", label: "Receivables" },
                { value: "payable", label: "Payables" },
              ]}
            />
            <SearchBox value={search} onChange={setSearch} placeholder="Search parties" />
          </>
        }
        maxHeight="50vh"
      />
      {chosen && (
        <section className="flex flex-col gap-2">
          <h2 className="text-section font-medium text-ink">Open bills of {String(chosen.ledger_name)}</h2>
          <DataTable
            caption="Open bills"
            columns={billCols}
            data={(bills.data?.items ?? []).filter((b) => String(b.ledger_id) === ledger)}
            rowId={(_r, i) => String(i)}
            emptyTitle="No open bills"
            hideToolbar
            maxHeight="40vh"
          />
        </section>
      )}
    </div>
  );
}

// ------------------------------------------------------------------ stock
function StockPage() {
  const { active, node } = useSubTabs([
    ["results", "Roll-forward"],
    ["settings", "Closing stock"],
  ]);
  return (
    <div className="flex flex-col gap-4">
      {node}
      {active === "settings" ? (
        <InputsSection
          prefixes={["inventory."]}
          description="The closing stock value and how it was valued, as certified by management."
        />
      ) : (
        <RunPinned stageKey="m4.inventory" label="Inventory roll-forward">
          {(runId) => <StockBody runId={runId} />}
        </RunPinned>
      )}
    </div>
  );
}

function StockBody({ runId }: { runId: string }) {
  const q = useRunOutput(runId, ["m4-stock"], () =>
    unwrap<{ items: Row[]; totals: Row | null }>(
      api.GET("/api/v1/audit-runs/{run_id}/m4/stock-summary", { params: { path: { run_id: runId } } }),
    ),
  );
  const columns = React.useMemo<ColumnDef<Row, unknown>[]>(
    () => [
      {
        header: "Item",
        id: "item",
        meta: { fixed: true },
        cell: ({ row }) => <span className="font-medium">{String(row.original.item_name)}</span>,
      },
      { header: "Unit", id: "unit", cell: ({ row }) => String(row.original.unit ?? "–") },
      {
        header: "Opening qty",
        id: "oq",
        meta: { align: "right" },
        cell: ({ row }) => String(row.original.opening_qty),
      },
      { header: "Opening value", id: "ov", meta: { align: "right" }, cell: ({ row }) => z(row.original.opening_value) },
      { header: "Inward qty", id: "iq", meta: { align: "right" }, cell: ({ row }) => String(row.original.inward_qty) },
      {
        header: "Outward qty",
        id: "uq",
        meta: { align: "right" },
        cell: ({ row }) => String(row.original.outward_qty),
      },
      {
        header: "Closing qty (computed)",
        id: "cq",
        meta: { align: "right" },
        cell: ({ row }) => String(row.original.computed_closing_qty),
      },
      {
        header: "Closing qty (Tally)",
        id: "eq",
        meta: { align: "right" },
        cell: ({ row }) => String(row.original.export_closing_qty ?? "–"),
      },
      {
        header: "Closing value (Tally)",
        id: "ev",
        meta: { align: "right" },
        cell: ({ row }) => z(row.original.export_closing_value),
      },
    ],
    [],
  );
  const t = q.data?.totals;
  return (
    <div className="flex flex-col gap-4">
      {t && (
        <dl className="grid grid-cols-2 divide-x divide-rule rounded-panel border border-rule bg-surface md:grid-cols-4">
          {[
            ["Opening per items", t.opening_per_items],
            ["Opening per ledgers", t.opening_per_ledgers],
            ["Closing per input", t.closing_per_input],
            ["Closing per Tally", t.closing_per_export],
          ].map(([l, v]) => (
            <div key={String(l)} className="px-4 py-3">
              <dt className="text-meta text-muted">{String(l)}</dt>
              <dd className="tabular text-lead text-ink">
                {v === null || v === undefined ? "Not available" : `₹${formatMoney(String(v))}`}
              </dd>
            </div>
          ))}
        </dl>
      )}
      {t &&
        (big(t.opening_difference).eq(0) ? null : (
          <Banner
            tone="warn"
            title={`Opening stock per items differs from the ledgers by ${formatMoney(String(t.opening_difference))}`}
          />
        ))}
      <DataTable
        caption="Stock roll-forward"
        columns={columns}
        data={q.data?.items}
        loading={q.isLoading}
        error={q.error}
        rowId={(r) => String(r.stock_item_id)}
        emptyTitle="No stock items"
      />
    </div>
  );
}

// ------------------------------------------------------------------ cash
function CashPage() {
  const tb = (
    <RunPinned stageKey="m4.trial_balance" label="Trial balance">
      {(runId) => <CashDays runId={runId} />}
    </RunPinned>
  );
  return (
    <div className="flex flex-col gap-8">
      <section className="flex flex-col gap-3">
        <h2 className="text-section font-medium text-ink">Daily cash balances</h2>
        {tb}
      </section>
      <section className="flex flex-col gap-3">
        <h2 className="text-section font-medium text-ink">Cash by month and head</h2>
        <RunPinned stageKey="m6.scrutiny" label="Transaction scrutiny">
          {(runId) => <CashGrid runId={runId} />}
        </RunPinned>
      </section>
    </div>
  );
}

function CashDays({ runId }: { runId: string }) {
  const [negOnly, setNegOnly] = React.useState(true);
  const q = useRunOutput(runId, ["m4-cash", negOnly], () =>
    unwrap<{ items: Row[] }>(
      api.GET("/api/v1/audit-runs/{run_id}/m4/cash-day-balances", {
        params: { path: { run_id: runId }, query: { negative_only: negOnly } },
      }),
    ),
  );
  const items = q.data?.items ?? [];
  const columns = React.useMemo<ColumnDef<Row, unknown>[]>(
    () => [
      { header: "Cash ledger", id: "l", cell: ({ row }) => String(row.original.ledger_key) },
      { header: "Day", id: "d", cell: ({ row }) => <DateText value={String(row.original.day)} /> },
      {
        header: "Opening",
        id: "o",
        meta: { align: "right" },
        cell: ({ row }) => <NetAmount value={String(row.original.opening_net)} />,
      },
      { header: "Receipts", id: "dr", meta: { align: "right" }, cell: ({ row }) => z(row.original.debit) },
      { header: "Payments", id: "cr", meta: { align: "right" }, cell: ({ row }) => z(row.original.credit) },
      {
        header: "Closing",
        id: "c",
        meta: { align: "right" },
        cell: ({ row }) => <NetAmount value={String(row.original.closing_net)} />,
      },
    ],
    [],
  );
  return (
    <div className="flex flex-col gap-3">
      {!negOnly && items.length > 0 && (
        <div
          className="flex h-6 w-full gap-px overflow-hidden rounded-input"
          role="img"
          aria-label="Days with a negative cash balance are marked"
        >
          {items.slice(0, 366).map((d, i) => (
            <span
              key={i}
              className={cn("h-full flex-1", big(d.closing_net).lt(0) ? "bg-danger" : "bg-ok/30")}
              title={`${String(d.day)}: ${formatMoney(String(d.closing_net))}`}
            />
          ))}
        </div>
      )}
      <DataTable
        caption="Cash day balances"
        columns={columns}
        data={items}
        loading={q.isLoading}
        error={q.error}
        rowId={(_r, i) => String(i)}
        rowClassName={(r) => (big(r.closing_net).lt(0) ? "bg-danger/5" : undefined)}
        emptyTitle={negOnly ? "No day ended with a negative cash balance" : "No cash ledgers"}
        toolbar={
          <Segmented
            size="sm"
            value={negOnly ? "neg" : "all"}
            onChange={(v) => setNegOnly(v === "neg")}
            options={[
              { value: "neg", label: "Negative days" },
              { value: "all", label: "All days" },
            ]}
          />
        }
        maxHeight="45vh"
      />
    </div>
  );
}

function CashGrid({ runId }: { runId: string }) {
  const q = useRunOutput(runId, ["m6-cash"], () =>
    unwrap<{ items: CashSummaryRow[] }>(
      api.GET("/api/v1/audit-runs/{run_id}/m6/cash-summary", { params: { path: { run_id: runId } } }),
    ),
  );
  const [measure, setMeasure] = React.useState<"cash_payments" | "cash_receipts">("cash_payments");
  if (q.error) return <ErrorPanel error={q.error} />;
  if (!q.data) return <Skeleton className="h-40 w-full" />;
  const months = [...new Set(q.data.items.map((r) => r.month))].sort();
  const headsList = [...new Set(q.data.items.map((r) => r.head_code))].sort();
  const cell = (m: string, h: string) =>
    q
      .data!.items.filter((r) => r.month === m && r.head_code === h)
      .reduce((a, r) => a.plus(big(r[measure])), new Big(0));
  return (
    <div className="flex flex-col gap-2">
      <Segmented
        size="sm"
        value={measure}
        onChange={setMeasure}
        options={[
          { value: "cash_payments", label: "Cash payments" },
          { value: "cash_receipts", label: "Cash receipts" },
        ]}
      />
      {months.length === 0 ? (
        <p className="text-body text-muted">No cash movement.</p>
      ) : (
        <div className="overflow-x-auto rounded-panel border border-rule bg-surface">
          <table className="w-full text-table">
            <caption className="sr-only">Cash by month and head</caption>
            <thead className="bg-sunk text-meta text-muted">
              <tr>
                <th className="h-8 px-3 text-left font-medium">Head</th>
                {months.map((m) => (
                  <th key={m} className="whitespace-nowrap px-3 text-right font-medium">
                    {formatMonth(m)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {headsList.map((h) => (
                <tr key={h} className="h-row border-t border-rule">
                  <td className="whitespace-nowrap px-3 text-ink">
                    {h === "CONTRA" ? "Cash and bank transfers" : h === "UNMAPPED" ? "Unmapped" : h}
                  </td>
                  {months.map((m) => (
                    <td key={m} className="num px-3">
                      {z(cell(m, h).toFixed(2))}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

// ------------------------------------------------------------------ scrutiny
const FAMILIES: { key: string; title: string; prefixes: string[]; body: string }[] = [
  {
    key: "cash",
    title: "Cash and statutory limits",
    prefixes: ["M6.CASH.", "M6.LOAN.", "M6.MODE."],
    body: "40A(3), 40A(3A), 43(1), 269SS, 269T and 269ST.",
  },
  { key: "dup", title: "Duplicates", prefixes: ["M6.DUP."], body: "Possible duplicate and split entries." },
  {
    key: "pat",
    title: "Patterns",
    prefixes: ["M6.PAT."],
    body: "Round amounts, weekend and holiday entries, large items, wrong-direction postings.",
  },
  {
    key: "int",
    title: "Entry integrity",
    prefixes: ["M6.INT."],
    body: "Back-dated, altered later, post-dated, generic narrations.",
  },
  {
    key: "sub",
    title: "Substance",
    prefixes: ["M6.SUB."],
    body: "Personal expenses, capital items in revenue, cash concentration.",
  },
];

function ScrutinyPage() {
  const { id } = useEngagementCtx();
  const navigate = useNavigate();
  const { active, node } = useSubTabs([
    ["results", "Families"],
    ["settings", "Settings"],
  ]);
  const q = useFindings(id, { stage: "m6.scrutiny", limit: 500 });
  return (
    <div className="flex flex-col gap-4">
      {node}
      {active === "settings" ? (
        <ScrutinySettings />
      ) : (
        <RunPinned stageKey="m6.scrutiny" label="Transaction scrutiny">
          {() => (
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
              {FAMILIES.map((fam) => {
                const list = (q.data?.items ?? []).filter((f: Finding) =>
                  fam.prefixes.some((p) => f.rule_id.startsWith(p)),
                );
                const by = (s: string) => list.filter((f) => f.status === s).length;
                return (
                  <button
                    key={fam.key}
                    type="button"
                    onClick={() =>
                      navigate(
                        `/e/${id}/findings?stage=m6.scrutiny&search=${encodeURIComponent(fam.prefixes[0].slice(0, -1))}`,
                      )
                    }
                    className="flex flex-col gap-3 rounded-panel border border-rule bg-surface p-4 text-left hover:border-muted/50"
                  >
                    <div>
                      <h3 className="font-medium text-ink">{fam.title}</h3>
                      <p className="text-meta text-muted">{fam.body}</p>
                    </div>
                    <dl className="grid grid-cols-4 gap-2">
                      {["open", "investigating", "escalated", "closed"].map((s) => (
                        <div key={s}>
                          <dt className="truncate text-meta text-muted">{enumLabel("findingStatus", s)}</dt>
                          <dd
                            className={cn(
                              "tabular text-section font-medium",
                              s === "open" && by(s) ? "text-danger" : "text-ink",
                            )}
                          >
                            {formatCount(by(s))}
                          </dd>
                        </div>
                      ))}
                    </dl>
                  </button>
                );
              })}
            </div>
          )}
        </RunPinned>
      )}
    </div>
  );
}

function ScrutinySettings() {
  const year = new Date().getFullYear();
  const [y, setY] = React.useState(year - 1);
  const q = useQuery({
    queryKey: ["calendar", y],
    queryFn: () =>
      unwrap<{ year: number; source: string; holidays: { date: string; description: string }[] }>(
        api.GET("/api/v1/calendars/india/{year}", { params: { path: { year: y } } }),
      ),
    retry: false,
  });
  return (
    <div className="flex flex-col gap-4">
      <Panel
        title="National holidays (fixed dates)"
        description="Lunar-calendar holidays are not in the calendar; add them to Additional holidays below."
      >
        <div className="mb-3 flex items-center gap-2">
          <FilterSelect
            label="Year"
            value={String(y)}
            onChange={(v) => setY(Number(v) || year)}
            options={[year - 2, year - 1, year].map((x) => ({ value: String(x), label: String(x) }))}
            allLabel={String(y)}
          />
        </div>
        {q.error ? (
          <p className="text-body text-muted">No calendar for this year.</p>
        ) : !q.data ? (
          <Skeleton className="h-16 w-full" />
        ) : (
          <ul className="grid grid-cols-1 gap-1 sm:grid-cols-2">
            {q.data.holidays.map((h) => (
              <li key={h.date} className="flex justify-between gap-2 text-body">
                <span className="text-ink">{h.description}</span>
                <DateText value={h.date} />
              </li>
            ))}
          </ul>
        )}
      </Panel>
      <InputsSection prefixes={["m6."]} />
    </div>
  );
}

// ------------------------------------------------------------------ journal entry testing
function JetPage() {
  const { active, node } = useSubTabs([
    ["results", "Results"],
    ["settings", "Settings"],
  ]);
  return (
    <div className="flex flex-col gap-4">
      {node}
      {active === "settings" ? (
        <InputsSection
          prefixes={["m7."]}
          description="JET also reads the round-amount, narration and holiday settings of scrutiny."
        />
      ) : (
        <RunPinned stageKey="m7.jet" label="Journal entry testing">
          {(runId) => <JetBody runId={runId} />}
        </RunPinned>
      )}
    </div>
  );
}

function BenfordChart({ head, data }: { head: string; data: JetProfile["benford"][string] }) {
  if (data.skipped)
    return (
      <Panel title={head}>
        <p className="text-body text-muted">
          Not tested: {formatCount(data.lines)} lines, below the minimum of {formatCount(data.minimum ?? 0)}.
        </p>
      </Panel>
    );
  const rows = (data.digits ?? []).map((d) => ({
    digit: String(d.digit),
    Observed: Number(d.observed) * 100,
    Expected: Number(d.expected) * 100,
  }));
  return (
    <Panel
      title={head}
      description={`${formatCount(data.lines)} lines, MAD ${data.mad ?? "–"}`}
      actions={data.conforms ? <Chip tone="ok">Conforms</Chip> : <Chip tone="warn">Does not conform</Chip>}
    >
      <div className="h-48" role="img" aria-label={`First-digit distribution for ${head}`}>
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={rows} margin={{ top: 4, right: 8, bottom: 0, left: -16 }}>
            <XAxis
              dataKey="digit"
              tick={{ fontSize: 11, fill: tokenColor("ink-muted") }}
              axisLine={false}
              tickLine={false}
            />
            <YAxis tick={{ fontSize: 11, fill: tokenColor("ink-muted") }} axisLine={false} tickLine={false} unit="%" />
            <RTooltip
              contentStyle={{
                background: tokenColor("surface"),
                border: `1px solid ${tokenColor("rule")}`,
                borderRadius: 6,
                fontSize: 12,
              }}
              formatter={(v: number) => `${v.toFixed(1)}%`}
            />
            <Legend wrapperStyle={{ fontSize: 12 }} />
            <Bar dataKey="Observed" fill={tokenColor("ink-blue")} maxBarSize={18} radius={[2, 2, 0, 0]} />
            <Bar dataKey="Expected" fill={tokenColor("ink-muted", 0.4)} maxBarSize={18} radius={[2, 2, 0, 0]} />
          </BarChart>
        </ResponsiveContainer>
      </div>
      {data.most_over_represented_digit ? (
        <p className="mt-1 text-meta text-muted">Most over-represented digit: {data.most_over_represented_digit}</p>
      ) : null}
    </Panel>
  );
}

function JetBody({ runId }: { runId: string }) {
  const [, openVoucher] = useOverlayParam("voucher");
  const profile = useRunOutput(runId, ["m7-profile"], () =>
    unwrap<JetProfile>(api.GET("/api/v1/audit-runs/{run_id}/m7/profile", { params: { path: { run_id: runId } } })),
  );
  const [attr, setAttr] = React.useState<string>("");
  const [minScore, setMinScore] = React.useState<string>("");
  const [sort, setSort] = React.useState<"score" | "amount">("score");
  const [offset, setOffset] = React.useState(0);
  const entries = useRunOutput(runId, ["m7-entries", attr, minScore, sort, offset], () =>
    unwrap<Page<JetEntry>>(
      api.GET("/api/v1/audit-runs/{run_id}/m7/entries", {
        params: {
          path: { run_id: runId },
          query: {
            attribute: attr || undefined,
            min_score: minScore ? Number(minScore) : undefined,
            sort,
            limit: 100,
            offset,
          },
        },
      }),
    ),
  );
  const p = profile.data;
  const columns = React.useMemo<ColumnDef<JetEntry, unknown>[]>(
    () => [
      {
        header: "Score",
        id: "score",
        meta: { align: "right", sortKey: "score" },
        cell: ({ row }) => <span className="tabular font-medium">{row.original.score}</span>,
      },
      { header: "Date", id: "date", cell: ({ row }) => <DateText value={row.original.date} /> },
      { header: "Type", id: "type", cell: ({ row }) => row.original.voucher_type },
      {
        header: "Voucher",
        id: "key",
        cell: ({ row }) => <span className="text-muted">{row.original.voucher_key}</span>,
      },
      {
        header: "Amount",
        id: "amount",
        meta: { align: "right", sortKey: "amount" },
        cell: ({ row }) => formatMoney(row.original.amount),
      },
      {
        header: "Characteristics",
        id: "attrs",
        cell: ({ row }) => (
          <span className="flex max-w-[26rem] flex-wrap gap-1 py-1">
            {row.original.attributes.map((a) => (
              <Chip key={a} icon={false} className="h-auto py-0.5">
                {JET_ATTRIBUTES[a] ?? humanize(a)}
              </Chip>
            ))}
          </span>
        ),
      },
      { header: "User", id: "user", cell: ({ row }) => row.original.user ?? <span className="text-muted">–</span> },
    ],
    [],
  );
  if (profile.error) return <ErrorPanel error={profile.error} />;
  if (!p) return <Skeleton className="h-64 w-full" />;
  const rec = p.reconciliation;
  return (
    <div className="flex flex-col gap-5">
      {p.reconciled ? (
        <Banner tone="ok" title="The journal population reconciles to the trial balance">
          {formatCount(Number(rec.voucher_count ?? 0))} vouchers, debits{" "}
          {formatMoney(String(rec.population_debit ?? "0"))}.
        </Banner>
      ) : (
        <Banner tone="danger" title="The journal population does not reconcile to the trial balance">
          Difference Dr {formatMoney(String(rec.difference_debit ?? "0"))}, Cr{" "}
          {formatMoney(String(rec.difference_credit ?? "0"))}. Results may be incomplete.
        </Banner>
      )}
      <section className="flex flex-col gap-2">
        <h2 className="text-section font-medium text-ink">Risk characteristics found</h2>
        <FilterChips
          value={attr || "__all"}
          onChange={(v) => {
            setAttr(v === "__all" ? "" : v);
            setOffset(0);
          }}
          options={[
            { value: "__all", label: "All" },
            ...Object.entries(p.attribute_counts).map(([k, n]) => ({
              value: k,
              label: JET_ATTRIBUTES[k] ?? humanize(k),
              count: n,
            })),
          ]}
        />
      </section>
      {p.notes.length > 0 && (
        <Banner tone="info" title="Characteristics that could not be computed">
          <ul className="list-disc pl-5">
            {p.notes.map((n, i) => (
              <li key={i}>{n}</li>
            ))}
          </ul>
        </Banner>
      )}
      <DataTable
        caption="Scored journal entries"
        columns={columns}
        data={entries.data?.items}
        loading={entries.isLoading}
        error={entries.error}
        rowId={(r) => r.voucher_id}
        onRowClick={(r) => openVoucher(r.voucher_id)}
        sort={{ value: sort, onChange: (v) => setSort(v as "score" | "amount") }}
        paging={entries.data ? { total: entries.data.total, limit: 100, offset, onChange: setOffset } : undefined}
        emptyTitle="No entries carry these characteristics"
        toolbar={
          <FilterSelect
            label="Minimum score"
            value={minScore}
            onChange={(v) => {
              setMinScore(v);
              setOffset(0);
            }}
            options={[1, 2, 3, 4, 5, 6].map((n) => ({ value: String(n), label: String(n) }))}
            allLabel="Any"
          />
        }
      />
      {Object.keys(p.benford).length > 0 && (
        <section className="flex flex-col gap-2">
          <h2 className="text-section font-medium text-ink">First-digit test (Benford) by head</h2>
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            {Object.entries(p.benford).map(([h, d]) => (
              <BenfordChart key={h} head={h} data={d} />
            ))}
          </div>
        </section>
      )}
    </div>
  );
}

export default function ProceduresRoutes() {
  const { id } = useEngagementCtx();
  const base = `/e/${id}/procedures`;
  return (
    <EPage
      title="Procedures"
      subtitle="Results of the audit procedures on the pinned data. Every exception is raised as a finding for your review."
      wide
    >
      <LinkTabs
        tabs={[
          { to: `${base}/opening`, label: "Opening balances" },
          { to: `${base}/parties`, label: "Parties and ageing" },
          { to: `${base}/stock`, label: "Stock" },
          { to: `${base}/cash`, label: "Cash" },
          { to: `${base}/scrutiny`, label: "Transaction scrutiny" },
          { to: `${base}/jet`, label: "Journal entry testing" },
        ]}
      />
      <Routes>
        <Route index element={<Navigate to={`${base}/opening`} replace />} />
        <Route path="opening" element={<OpeningPage />} />
        <Route path="parties" element={<PartiesPage />} />
        <Route path="stock" element={<StockPage />} />
        <Route path="cash" element={<CashPage />} />
        <Route path="scrutiny" element={<ScrutinyPage />} />
        <Route path="jet" element={<JetPage />} />
      </Routes>
    </EPage>
  );
}

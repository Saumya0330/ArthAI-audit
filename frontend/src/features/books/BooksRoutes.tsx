/** Books explorer (FRONTEND_PLAN §8.8): live browsing of the active (or chosen) snapshot. */
import * as React from "react";
import { Link, Navigate, Route, Routes, useNavigate, useParams, useSearchParams } from "react-router-dom";
import type { ColumnDef } from "@tanstack/react-table";
import { ChevronRight, Download } from "lucide-react";
import Big from "big.js";
import { Bar, BarChart, ResponsiveContainer, Tooltip as RTooltip, XAxis, YAxis } from "recharts";
import type { GroupNode, Json, StatementRow, TbLine, VoucherRow } from "@/api/types";
import { api, unwrap } from "@/api/client";
import { downloadFile, qs } from "@/api/download";
import { useQuery } from "@tanstack/react-query";
import { Button } from "@/components/ui/button";
import { Input, NativeSelect, Switch } from "@/components/ui/form-controls";
import { LinkTabs } from "@/components/ui/tabs";
import { Panel, Skeleton } from "@/components/ui/misc";
import { DataTable, FooterRow } from "@/components/data/DataTable";
import { AuditTick, Chip, DateText, Identifier, NetAmount } from "@/components/data/display";
import { FilterSelect, SearchBox } from "@/components/data/filters";
import { Banner, EmptyState, ErrorPanel, StaleBanner } from "@/components/feedback/feedback";
import { formatCount, formatMoney, formatMonth, humanize } from "@/lib/format";
import { useOverlayParam, useUrlState } from "@/lib/hooks";
import { cn } from "@/lib/utils";
import { tokenColor } from "@/app/theme";
import { EPage } from "@/features/engagement/EPage";
import { useEngagementCtx } from "@/features/engagement/context";
import { useSnapshots } from "@/features/data/api";
import { useStageHead } from "@/features/runs/api";
import {
  useGroups,
  useLedger,
  useLedgers,
  useStatement,
  useStockItems,
  useVouchers,
  type ExplorerToggles,
} from "./api";

const z = (v: string | null | undefined) => formatMoney(v, { zero: "–" });

/** Explorer toggles kept in the URL. */
function useToggles(): [ExplorerToggles, (p: Partial<Record<string, string | null>>) => void] {
  const [f, set] = useUrlState(["optional", "cancelled", "snapshot"] as const);
  return [
    {
      include_optional: f.optional === "1" || undefined,
      include_cancelled: f.cancelled === "1" || undefined,
      snapshot_id: f.snapshot,
    },
    (p) => set(p),
  ];
}

function Toggles() {
  const { id } = useEngagementCtx();
  const [t, set] = useToggles();
  const snaps = useSnapshots(id);
  return (
    <div className="flex flex-wrap items-center gap-4 text-body">
      <label className="flex items-center gap-2 text-ink">
        <Switch checked={!!t.include_optional} onCheckedChange={(v) => set({ optional: v ? "1" : null })} /> Include
        optional
      </label>
      <label className="flex items-center gap-2 text-ink">
        <Switch checked={!!t.include_cancelled} onCheckedChange={(v) => set({ cancelled: v ? "1" : null })} /> Include
        cancelled
      </label>
      <label className="flex items-center gap-2 text-meta text-muted">
        Snapshot
        <NativeSelect
          value={t.snapshot_id ?? ""}
          onChange={(e) => set({ snapshot: e.target.value || null })}
          className="h-7 w-auto text-table"
        >
          <option value="">Active</option>
          {snaps.data
            ?.filter((s) => !s.is_active && s.status !== "failed")
            .map((s) => (
              <option key={s.id} value={s.id}>
                #{s.snapshot_no}
              </option>
            ))}
        </NativeSelect>
      </label>
    </div>
  );
}

function NoData() {
  const { id } = useEngagementCtx();
  const navigate = useNavigate();
  return (
    <EmptyState
      title="No Tally data is active"
      body="Upload the Tally export and activate a snapshot to browse the books."
      action={
        <Button variant="primary" onClick={() => navigate(`/e/${id}/data`)}>
          Open Tally data
        </Button>
      }
    />
  );
}

// ------------------------------------------------------------------ trial balance
const sum = (rows: { [k: string]: Json }[], key: string) => {
  try {
    return rows.reduce((a, r) => a.plus(new Big(String(r[key] ?? "0"))), new Big(0)).toFixed(2);
  } catch {
    return null;
  }
};

const TB_COLS = [
  "opening_debit",
  "opening_credit",
  "period_debit",
  "period_credit",
  "closing_debit",
  "closing_credit",
] as const;
const TB_HEAD = ["Opening Dr", "Opening Cr", "Debit", "Credit", "Closing Dr", "Closing Cr"];

function GroupRows({ node, depth, toggles }: { node: GroupNode; depth: number; toggles: ExplorerToggles }) {
  const { id } = useEngagementCtx();
  const [open, setOpen] = React.useState(false);
  const ledgers = useLedgers(id, { ...toggles, group_id: node.group_id, limit: 500 });
  const enabledLedgers = open && node.ledger_count > 0;
  const direct = enabledLedgers ? (ledgers.data?.items ?? []).filter((l) => l.group_id === node.group_id) : [];
  const empty = TB_COLS.every((c) => /^0*\.?0*$/.test(node[c]));
  return (
    <>
      <tr className={cn("h-row border-t border-rule", depth === 0 && "font-medium")}>
        <td className="px-3">
          <button
            type="button"
            onClick={() => setOpen((o) => !o)}
            className="flex items-center gap-1 text-left text-ink"
            style={{ paddingLeft: depth * 16 }}
            aria-expanded={open}
          >
            <ChevronRight
              className={cn(
                "h-3.5 w-3.5 shrink-0 text-muted transition-transform",
                open && "rotate-90",
                node.children.length === 0 && node.ledger_count === 0 && "invisible",
              )}
            />
            <span className={cn(empty && "text-muted")}>{node.name}</span>
          </button>
        </td>
        {TB_COLS.map((c) => (
          <td key={c} className="num px-3">
            {z(node[c])}
          </td>
        ))}
        <td className="num px-3 text-muted">{node.ledger_count || "–"}</td>
      </tr>
      {open && node.children.map((ch) => <GroupRows key={ch.group_id} node={ch} depth={depth + 1} toggles={toggles} />)}
      {open &&
        direct.map((l) => (
          <tr key={l.ledger_id} className="h-row border-t border-rule">
            <td className="px-3" style={{ paddingLeft: (depth + 1) * 16 + 30 }}>
              <Link
                to={`/e/${id}/books/ledgers/${l.ledger_id}${qs({ optional: toggles.include_optional ? "1" : undefined, cancelled: toggles.include_cancelled ? "1" : undefined })}`}
                className="text-ink-blue hover:underline"
              >
                {l.ledger_name}
              </Link>
            </td>
            {TB_COLS.map((c) => (
              <td key={c} className="num px-3">
                {z(l[c])}
              </td>
            ))}
            <td className="num px-3">{formatCount(l.voucher_count)}</td>
          </tr>
        ))}
      {open && enabledLedgers && ledgers.isLoading && (
        <tr>
          <td colSpan={8} className="px-3 py-2" style={{ paddingLeft: (depth + 1) * 16 + 30 }}>
            <Skeleton className="h-3 w-40" />
          </td>
        </tr>
      )}
    </>
  );
}

function TreeView() {
  const { id } = useEngagementCtx();
  const [t] = useToggles();
  const q = useGroups(id, t);
  if (q.error) return <ErrorPanel error={q.error} onRetry={() => void q.refetch()} />;
  if (!q.data) return <Skeleton className="h-96 w-full" />;
  const top = q.data.groups;
  const totals = TB_COLS.map((c) => sum(top as unknown as { [k: string]: Json }[], c));
  const balanced = totals[4] !== null && totals[4] === totals[5];
  return (
    <div
      className="overflow-auto rounded-panel border border-rule bg-surface"
      style={{ maxHeight: "calc(100dvh - 300px)" }}
    >
      <table className="w-full text-table">
        <caption className="sr-only">Trial balance by group</caption>
        <thead className="sticky top-0 z-10 bg-sunk text-meta text-muted">
          <tr>
            <th className="h-8 px-3 text-left font-medium">Group / ledger</th>
            {TB_HEAD.map((h) => (
              <th key={h} className="whitespace-nowrap px-3 text-right font-medium">
                {h}
              </th>
            ))}
            <th className="px-3 text-right font-medium">Ledgers</th>
          </tr>
        </thead>
        <tbody>
          {top.map((g) => (
            <GroupRows key={g.group_id} node={g} depth={0} toggles={t} />
          ))}
        </tbody>
        <tfoot className="sticky bottom-0 border-t-2 border-ink/70 bg-surface font-medium">
          <tr className="h-row">
            <td className="px-3 text-ink">
              <span className="inline-flex items-center gap-2">
                Total{" "}
                {balanced ? <AuditTick label="Trial balance agrees" /> : <Chip tone="danger">Does not agree</Chip>}
              </span>
            </td>
            {totals.map((v, i) => (
              <td key={i} className="num px-3">
                {z(v)}
              </td>
            ))}
            <td />
          </tr>
        </tfoot>
      </table>
    </div>
  );
}

function FlatView() {
  const { id } = useEngagementCtx();
  const navigate = useNavigate();
  const [t] = useToggles();
  const [f, set] = useUrlState(["search", "nature", "nonzero", "offset"] as const);
  const offset = Number(f.offset ?? 0);
  const q = useLedgers(id, {
    ...t,
    search: f.search,
    nature: f.nature,
    nonzero: f.nonzero === "1" || undefined,
    limit: 100,
    offset,
  });
  const columns = React.useMemo<ColumnDef<TbLine, unknown>[]>(
    () => [
      {
        header: "Ledger",
        id: "name",
        meta: { fixed: true },
        cell: ({ row }) => (
          <div className="py-1">
            <div className="font-medium">{row.original.ledger_name}</div>
            <div className="text-meta text-muted">{row.original.group_name ?? row.original.group_path}</div>
          </div>
        ),
      },
      ...TB_COLS.map(
        (c, i): ColumnDef<TbLine, unknown> => ({
          header: TB_HEAD[i],
          id: c,
          meta: { align: "right" },
          cell: ({ row }) => z(row.original[c]),
        }),
      ),
      {
        header: "Vouchers",
        id: "vc",
        meta: { align: "right" },
        cell: ({ row }) => formatCount(row.original.voucher_count),
      },
    ],
    [],
  );
  const items = q.data?.items ?? [];
  return (
    <DataTable
      caption="Ledgers"
      columns={columns}
      data={q.data?.items}
      loading={q.isLoading}
      error={q.error}
      rowId={(r) => r.ledger_id}
      onRowClick={(r) => navigate(`/e/${id}/books/ledgers/${r.ledger_id}`)}
      paging={q.data ? { total: q.data.total, limit: 100, offset, onChange: (o) => set({ offset: o }) } : undefined}
      emptyTitle="No ledgers match"
      toolbar={
        <>
          <SearchBox value={f.search} onChange={(v) => set({ search: v })} placeholder="Search ledgers" />
          <FilterSelect
            label="Nature"
            value={f.nature}
            onChange={(v) => set({ nature: v })}
            options={["asset", "liability", "income", "expense"].map((n) => ({ value: n, label: humanize(n) }))}
          />
          <label className="flex items-center gap-2 text-body text-ink">
            <Switch checked={f.nonzero === "1"} onCheckedChange={(v) => set({ nonzero: v ? "1" : null })} /> Non-zero
            only
          </label>
        </>
      }
      footer={
        items.length > 0 && (
          <FooterRow
            cells={[
              q.data && q.data.total > items.length ? "Total of this page" : "Total",
              ...TB_COLS.map((c) => ({ value: z(sum(items as unknown as { [k: string]: Json }[], c)), right: true })),
              "",
            ]}
          />
        )
      }
    />
  );
}

interface RunTbLine extends TbLine {
  optional_effect_net: string;
}
function RunView() {
  const { id, openRun } = useEngagementCtx();
  const head = useStageHead(id, "m4.trial_balance");
  const [search, setSearch] = React.useState("");
  const [offset, setOffset] = React.useState(0);
  const q = useQuery({
    queryKey: ["run-output", head.runId, "m4-tb", search, offset],
    queryFn: () =>
      unwrap<{ summary: Record<string, Json>; items: RunTbLine[]; total?: number }>(
        api.GET("/api/v1/audit-runs/{run_id}/m4/trial-balance", {
          params: { path: { run_id: head.runId! }, query: { search: search || undefined, limit: 200, offset } },
        }),
      ),
    enabled: !!head.runId,
  });
  const columns = React.useMemo<ColumnDef<RunTbLine, unknown>[]>(
    () => [
      {
        header: "Ledger",
        id: "name",
        meta: { fixed: true },
        cell: ({ row }) => <span className="font-medium">{row.original.ledger_name}</span>,
      },
      ...TB_COLS.map(
        (c, i): ColumnDef<RunTbLine, unknown> => ({
          header: TB_HEAD[i],
          id: c,
          meta: { align: "right" },
          cell: ({ row }) => z(row.original[c]),
        }),
      ),
      {
        header: "Optional effect",
        id: "opt",
        meta: { align: "right" },
        cell: ({ row }) => <NetAmount value={row.original.optional_effect_net} />,
      },
    ],
    [],
  );
  if (!head.status?.head)
    return (
      <EmptyState
        title="The trial balance procedure has not run"
        body="It pins the trial balance to this snapshot and checks the tie-outs."
        action={
          <Button variant="primary" onClick={() => openRun(["m4.trial_balance"])}>
            Run trial balance
          </Button>
        }
      />
    );
  return (
    <div className="flex flex-col gap-3">
      {head.status.stale && (
        <StaleBanner reasons={head.status.stale_reasons} onRerun={() => openRun(["m4.trial_balance"])} />
      )}
      {q.data?.summary && (
        <Panel title="Run summary">
          <KeyValueInline data={q.data.summary} />
        </Panel>
      )}
      <DataTable
        caption="Trial balance (audit run)"
        columns={columns}
        data={q.data?.items}
        loading={q.isLoading}
        error={q.error}
        rowId={(r) => r.ledger_id}
        toolbar={<SearchBox value={search} onChange={setSearch} placeholder="Search ledgers" />}
        paging={q.data?.total ? { total: q.data.total, limit: 200, offset, onChange: setOffset } : undefined}
      />
    </div>
  );
}

function KeyValueInline({ data }: { data: Record<string, Json> }) {
  return (
    <dl className="flex flex-wrap gap-x-8 gap-y-2">
      {Object.entries(data).map(([k, v]) => (
        <div key={k}>
          <dt className="text-meta text-muted">{humanize(k)}</dt>
          <dd className="tabular text-body text-ink">
            {typeof v === "string" && /^-?\d+\.\d{2}$/.test(v)
              ? formatMoney(v)
              : typeof v === "boolean"
                ? v
                  ? "Yes"
                  : "No"
                : typeof v === "object"
                  ? JSON.stringify(v)
                  : String(v ?? "–")}
          </dd>
        </div>
      ))}
    </dl>
  );
}

function TrialBalancePage() {
  const [params, setParams] = useSearchParams();
  const view = params.get("view") ?? "tree";
  const setView = (v: string) =>
    setParams((p) => {
      const n = new URLSearchParams(p);
      n.set("view", v);
      return n;
    });
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div
          className="flex gap-1 rounded-input border border-rule bg-sunk p-0.5"
          role="tablist"
          aria-label="Trial balance view"
        >
          {[
            ["tree", "By group"],
            ["flat", "All ledgers"],
            ["run", "Audit run view"],
          ].map(([k, l]) => (
            <button
              key={k}
              role="tab"
              aria-selected={view === k}
              onClick={() => setView(k)}
              className={cn(
                "h-7 rounded-[3px] px-3 text-body",
                view === k ? "bg-surface text-ink shadow-[0_0_0_1px_rgb(var(--rule))]" : "text-muted hover:text-ink",
              )}
            >
              {l}
            </button>
          ))}
        </div>
        {view !== "run" && <Toggles />}
      </div>
      {view === "tree" ? <TreeView /> : view === "flat" ? <FlatView /> : <RunView />}
    </div>
  );
}

// ------------------------------------------------------------------ ledger statement
function LedgerPage() {
  const { ledgerId = "" } = useParams();
  const { id } = useEngagementCtx();
  const [t] = useToggles();
  const [range, setRange] = useUrlState(["from", "to"] as const);
  const [, openVoucher] = useOverlayParam("voucher");
  const detail = useLedger(id, ledgerId, t);
  const st = useStatement(id, ledgerId, { ...t, from: range.from, to: range.to });
  const rows = React.useMemo(() => st.data?.pages.flatMap((p) => p.items) ?? [], [st.data]);
  const first = st.data?.pages[0];
  const d = detail.data;

  const columns = React.useMemo<ColumnDef<StatementRow, unknown>[]>(
    () => [
      { header: "Date", id: "date", cell: ({ row }) => <DateText value={row.original.date} /> },
      { header: "Type", id: "type", cell: ({ row }) => row.original.voucher_type },
      { header: "Number", id: "no", cell: ({ row }) => row.original.number ?? <span className="text-muted">–</span> },
      {
        header: "Against",
        id: "counter",
        cell: ({ row }) => (
          <span className="block max-w-[14rem] truncate">{row.original.counter_ledgers.join(", ")}</span>
        ),
      },
      {
        header: "Narration",
        id: "narr",
        cell: ({ row }) => <span className="block max-w-[22rem] truncate text-muted">{row.original.narration}</span>,
      },
      { header: "Dr", id: "dr", meta: { align: "right" }, cell: ({ row }) => z(row.original.debit) },
      { header: "Cr", id: "cr", meta: { align: "right" }, cell: ({ row }) => z(row.original.credit) },
      {
        header: "Balance",
        id: "bal",
        meta: { align: "right" },
        cell: ({ row }) => <NetAmount value={row.original.running_balance} side={row.original.running_side} />,
      },
      {
        header: "Flags",
        id: "flags",
        cell: ({ row }) => (
          <span className="flex gap-1">
            {row.original.flags.map((f) => (
              <Chip key={f} tone="warn" icon={false}>
                {humanize(f)}
              </Chip>
            ))}
          </span>
        ),
      },
    ],
    [],
  );

  if (detail.error) return <ErrorPanel error={detail.error} onRetry={() => void detail.refetch()} />;
  const closingNet = d ? new Big(d.totals.closing_debit || "0").minus(new Big(d.totals.closing_credit || "0")) : null;
  const last = rows[rows.length - 1];
  const lastNet = last ? new Big(last.running_balance || "0").times(last.running_side === "Cr" ? -1 : 1) : null;
  const ties = !st.hasNextPage && !range.from && !range.to && closingNet && lastNet ? closingNet.eq(lastNet) : null;
  const chartData = (d?.monthly ?? []).map((m) => ({
    month: formatMonth(m.month).slice(0, 3),
    Dr: Number(m.debit),
    Cr: Number(m.credit),
  }));

  return (
    <div className="flex flex-col gap-5">
      <div className="flex items-center gap-2 text-body">
        <Link to={`/e/${id}/books/tb`} className="text-ink-blue hover:underline">
          Trial balance
        </Link>
        <span className="text-muted">/</span>
        <span className="text-ink">Ledger</span>
      </div>
      {!d ? (
        <Skeleton className="h-28 w-full" />
      ) : (
        <div className="grid grid-cols-1 gap-5 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.1fr)]">
          <div className="flex flex-col gap-2">
            <h2 className="text-title font-medium text-ink">{d.ledger.name}</h2>
            <p className="text-body text-muted">{d.ledger.group_path}</p>
            <div className="flex flex-wrap items-center gap-4 text-body">
              {d.ledger.pan && (
                <span className="flex items-center gap-1.5">
                  <span className="text-meta text-muted">PAN</span> <Identifier value={d.ledger.pan} label="PAN" />
                </span>
              )}
              {d.ledger.gstin && (
                <span className="flex items-center gap-1.5">
                  <span className="text-meta text-muted">GSTIN</span>{" "}
                  <Identifier value={d.ledger.gstin} label="GSTIN" />
                </span>
              )}
              {d.ledger.is_bill_wise && <Chip icon={false}>Bill-wise</Chip>}
              {d.ledger.credit_period_days !== null && (
                <span className="text-meta text-muted">Credit period {d.ledger.credit_period_days} days</span>
              )}
            </div>
            <dl className="mt-2 grid grid-cols-3 gap-4 border-t border-rule pt-3">
              <div>
                <dt className="text-meta text-muted">Opening</dt>
                <dd className="text-lead text-ink">
                  <NetAmount
                    value={new Big(d.totals.opening_debit || "0")
                      .minus(new Big(d.totals.opening_credit || "0"))
                      .toFixed(2)}
                  />
                </dd>
              </div>
              <div>
                <dt className="text-meta text-muted">Movement Dr / Cr</dt>
                <dd className="tabular text-lead text-ink">
                  {z(d.totals.period_debit)} / {z(d.totals.period_credit)}
                </dd>
              </div>
              <div>
                <dt className="text-meta text-muted">Closing</dt>
                <dd className="flex items-center gap-2 text-lead text-ink">
                  <NetAmount value={closingNet?.toFixed(2)} />
                  {ties === true && <AuditTick label="Running balance agrees with the trial balance" />}
                </dd>
              </div>
            </dl>
            {ties === false && (
              <Banner tone="danger" title="Running balance does not agree with the trial balance">
                Check the toggles: optional or cancelled vouchers may be included.
              </Banner>
            )}
          </div>
          <Panel title="Month by month" bodyClassName="p-2">
            {chartData.length ? (
              <div className="h-36" role="img" aria-label="Monthly debits and credits">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={chartData} margin={{ top: 4, right: 8, bottom: 0, left: 0 }}>
                    <XAxis
                      dataKey="month"
                      tick={{ fontSize: 11, fill: tokenColor("ink-muted") }}
                      axisLine={false}
                      tickLine={false}
                    />
                    <YAxis hide />
                    <RTooltip
                      cursor={{ fill: tokenColor("surface-sunk") }}
                      contentStyle={{
                        background: tokenColor("surface"),
                        border: `1px solid ${tokenColor("rule")}`,
                        borderRadius: 6,
                        fontSize: 12,
                      }}
                      formatter={(v: number) => formatMoney(v.toFixed(2))}
                    />
                    <Bar dataKey="Dr" maxBarSize={28} fill={tokenColor("ink-blue")} radius={[2, 2, 0, 0]} />
                    <Bar dataKey="Cr" maxBarSize={28} fill={tokenColor("ink-muted", 0.55)} radius={[2, 2, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            ) : (
              <p className="p-4 text-body text-muted">No movement in the year.</p>
            )}
          </Panel>
        </div>
      )}
      <DataTable
        caption="Ledger statement"
        columns={columns}
        data={rows}
        loading={st.isLoading}
        error={st.error}
        rowId={(r, i) => `${r.voucher_id}-${i}`}
        onRowClick={(r) => openVoucher(r.voucher_id)}
        cursor={{
          hasMore: !!st.hasNextPage,
          loadMore: () => void st.fetchNextPage(),
          loadingMore: st.isFetchingNextPage,
        }}
        emptyTitle="No entries in this period"
        toolbar={
          <>
            <label className="flex items-center gap-1.5 text-meta text-muted">
              From{" "}
              <Input
                type="date"
                className="h-7 w-auto"
                value={range.from ?? ""}
                onChange={(e) => setRange({ from: e.target.value })}
              />
            </label>
            <label className="flex items-center gap-1.5 text-meta text-muted">
              To{" "}
              <Input
                type="date"
                className="h-7 w-auto"
                value={range.to ?? ""}
                onChange={(e) => setRange({ to: e.target.value })}
              />
            </label>
            {first && (
              <span className="text-meta text-muted">
                Opening balance <NetAmount value={first.opening_balance} side={first.opening_side || undefined} />
              </span>
            )}
          </>
        }
        actions={
          <Button
            size="sm"
            variant="subtle"
            onClick={() =>
              void downloadFile(
                `/api/v1/engagements/${id}/explorer/ledgers/${ledgerId}/statement.csv${qs({ from: range.from, to: range.to, include_optional: t.include_optional, include_cancelled: t.include_cancelled, snapshot_id: t.snapshot_id })}`,
                "ledger-statement.csv",
              )
            }
          >
            <Download /> CSV
          </Button>
        }
      />
    </div>
  );
}

// ------------------------------------------------------------------ day book
function DayBookPage() {
  const { id } = useEngagementCtx();
  const [t] = useToggles();
  const [, openVoucher] = useOverlayParam("voucher");
  const [f, set] = useUrlState(["type", "from", "to", "narration", "min_amount", "max_amount", "flags"] as const);
  const filters = {
    ...t,
    type: f.type,
    from: f.from,
    to: f.to,
    narration: f.narration,
    min_amount: f.min_amount,
    max_amount: f.max_amount,
    flags: f.flags,
  };
  const q = useVouchers(id, filters);
  const rows = React.useMemo(() => q.data?.pages.flatMap((p) => p.items) ?? [], [q.data]);
  const columns = React.useMemo<ColumnDef<VoucherRow, unknown>[]>(
    () => [
      { header: "Date", id: "date", cell: ({ row }) => <DateText value={row.original.date} /> },
      { header: "Type", id: "type", cell: ({ row }) => row.original.voucher_type },
      { header: "Number", id: "no", cell: ({ row }) => row.original.number ?? <span className="text-muted">–</span> },
      { header: "Party", id: "party", cell: ({ row }) => row.original.party ?? <span className="text-muted">–</span> },
      {
        header: "Narration",
        id: "narr",
        cell: ({ row }) => <span className="block max-w-[28rem] truncate text-muted">{row.original.narration}</span>,
      },
      { header: "Amount", id: "amt", meta: { align: "right" }, cell: ({ row }) => formatMoney(row.original.amount) },
      {
        header: "Flags",
        id: "flags",
        cell: ({ row }) => (
          <span className="flex gap-1">
            {row.original.flags.map((x) => (
              <Chip key={x} tone="warn" icon={false}>
                {humanize(x)}
              </Chip>
            ))}
          </span>
        ),
      },
    ],
    [],
  );
  const amountOk = (v?: string) => !v || /^\d+(\.\d{1,2})?$/.test(v);
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <FilterSelect
            label="Type"
            value={f.type}
            onChange={(v) => set({ type: v })}
            options={["Payment", "Receipt", "Journal", "Contra", "Sales", "Purchase", "Debit Note", "Credit Note"].map(
              (x) => ({ value: x, label: x }),
            )}
          />
          <label className="flex items-center gap-1.5 text-meta text-muted">
            From{" "}
            <Input
              type="date"
              className="h-7 w-auto"
              value={f.from ?? ""}
              onChange={(e) => set({ from: e.target.value })}
            />
          </label>
          <label className="flex items-center gap-1.5 text-meta text-muted">
            To{" "}
            <Input
              type="date"
              className="h-7 w-auto"
              value={f.to ?? ""}
              onChange={(e) => set({ to: e.target.value })}
            />
          </label>
          <label className="flex items-center gap-1.5 text-meta text-muted">
            Amount
            <Input
              className="h-7 w-24 text-right tabular"
              placeholder="Min"
              defaultValue={f.min_amount}
              aria-invalid={!amountOk(f.min_amount)}
              onBlur={(e) => set({ min_amount: e.target.value })}
            />
            <Input
              className="h-7 w-24 text-right tabular"
              placeholder="Max"
              defaultValue={f.max_amount}
              onBlur={(e) => set({ max_amount: e.target.value })}
            />
          </label>
          <SearchBox
            value={f.narration}
            onChange={(v) => set({ narration: v })}
            placeholder="Narration contains"
            className="w-52"
          />
          <FilterSelect
            label="Flag"
            value={f.flags}
            onChange={(v) => set({ flags: v })}
            options={["cancelled", "optional", "post_dated", "out_of_period"].map((x) => ({
              value: x,
              label: humanize(x),
            }))}
          />
        </div>
        <Toggles />
      </div>
      <DataTable
        caption="Day book"
        columns={columns}
        data={rows}
        loading={q.isLoading}
        error={q.error}
        rowId={(r) => r.voucher_id}
        onRowClick={(r) => openVoucher(r.voucher_id)}
        cursor={{ hasMore: !!q.hasNextPage, loadMore: () => void q.fetchNextPage(), loadingMore: q.isFetchingNextPage }}
        emptyTitle="No vouchers match these filters"
        actions={
          <Button
            size="sm"
            variant="subtle"
            onClick={() =>
              void downloadFile(
                `/api/v1/engagements/${id}/explorer/vouchers.csv${qs(filters as Record<string, string | boolean | undefined>)}`,
                "day-book.csv",
              )
            }
          >
            <Download /> CSV
          </Button>
        }
      />
    </div>
  );
}

// ------------------------------------------------------------------ stock
function StockPage() {
  const { id } = useEngagementCtx();
  const [search, setSearch] = React.useState("");
  const q = useStockItems(id, search || undefined);
  const items = (q.data ?? []) as Record<string, Json>[];
  const keys = items.length ? Object.keys(items[0]).filter((k) => !k.endsWith("_id")) : [];
  const columns = React.useMemo<ColumnDef<Record<string, Json>, unknown>[]>(
    () =>
      keys.map((k) => ({
        header: humanize(k),
        id: k,
        meta: { align: /qty|value|rate|amount/.test(k) ? ("right" as const) : undefined },
        cell: ({ row }) => {
          const v = row.original[k];
          return /value|amount/.test(k) ? formatMoney(String(v ?? ""), { zero: "–" }) : String(v ?? "–");
        },
      })),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [keys.join("|")],
  );
  return (
    <div className="flex flex-col gap-4">
      <Banner
        tone="info"
        title="Quantities from the Tally stock masters"
        action={
          <Link to={`/e/${id}/procedures/stock`} className="text-body text-ink-blue hover:underline">
            Open the stock roll-forward procedure
          </Link>
        }
      >
        The roll-forward procedure reconciles these to the stock ledgers and the closing stock input.
      </Banner>
      <DataTable
        caption="Stock items"
        columns={columns}
        data={items}
        loading={q.isLoading}
        error={q.error}
        rowId={(r, i) => String(r.stock_item_id ?? i)}
        emptyTitle="No stock items in this snapshot"
        toolbar={<SearchBox value={search} onChange={setSearch} placeholder="Search items" />}
      />
    </div>
  );
}

export default function BooksRoutes() {
  const { id, activeSnapshot } = useEngagementCtx();
  const base = `/e/${id}/books`;
  return (
    <EPage
      title="Books"
      subtitle="The books as loaded from Tally. Cancelled and optional vouchers are left out unless you switch them on."
      wide
    >
      <LinkTabs
        tabs={[
          { to: `${base}/tb`, label: "Trial balance" },
          { to: `${base}/ledgers`, label: "Ledgers" },
          { to: `${base}/daybook`, label: "Day book" },
          { to: `${base}/stock`, label: "Stock" },
        ]}
      />
      {!activeSnapshot ? (
        <NoData />
      ) : (
        <Routes>
          <Route index element={<Navigate to={`${base}/tb`} replace />} />
          <Route path="tb" element={<TrialBalancePage />} />
          <Route
            path="ledgers"
            element={
              <div className="flex flex-col gap-4">
                <div className="flex justify-end">
                  <Toggles />
                </div>
                <FlatView />
              </div>
            }
          />
          <Route path="ledgers/:ledgerId" element={<LedgerPage />} />
          <Route path="daybook" element={<DayBookPage />} />
          <Route path="stock" element={<StockPage />} />
        </Routes>
      )}
    </EPage>
  );
}

/** Findings workbench (FRONTEND_PLAN §8.11): filters, saved filters, table, bulk actions. */
import * as React from "react";
import type { ColumnDef } from "@tanstack/react-table";
import { AlertTriangle, Bookmark, X } from "lucide-react";
import { toast } from "sonner";
import { ApiError } from "@/api/errors";
import type { Finding } from "@/api/types";
import { Button } from "@/components/ui/button";
import { Field, NativeSelect, Segmented, Textarea } from "@/components/ui/form-controls";
import { Dialog, DialogContent, DialogFooter, Tooltip } from "@/components/ui/overlay";
import { DataTable } from "@/components/data/DataTable";
import { Chip, EnumChip, Money, SeverityBadge } from "@/components/data/display";
import { FilterSelect, SearchBox } from "@/components/data/filters";
import { Banner } from "@/components/feedback/feedback";
import { enumOptions } from "@/lib/enums";
import { formatCount } from "@/lib/format";
import { useOverlayParam, useUrlState } from "@/lib/hooks";
import { HIDDEN_STAGES } from "@/lib/stages";
import { EPage } from "@/features/engagement/EPage";
import { useEngagementCtx } from "@/features/engagement/context";
import { useStages } from "@/features/runs/api";
import { TRANSITION_TOAST, useFindingMutations, useFindings, useReviewOrder, type FindingFilters } from "./api";

const KEYS = [
  "scope",
  "stage",
  "module",
  "rule_id",
  "severity",
  "status",
  "conclusion",
  "needs_reconfirmation",
  "search",
  "sort",
  "offset",
  "order",
] as const;
const LIMIT = 50;
const SAVED_KEY = "arthai.savedFindingFilters";

interface SavedFilter {
  name: string;
  query: string;
}
function loadSaved(): SavedFilter[] {
  try {
    return JSON.parse(localStorage.getItem(SAVED_KEY) || "[]") as SavedFilter[];
  } catch {
    return [];
  }
}

const PRESETS: { name: string; query: string }[] = [
  { name: "Open high", query: "severity=high&status=open" },
  { name: "Needs reconfirmation", query: "needs_reconfirmation=true" },
  { name: "Escalated", query: "status=escalated" },
  { name: "Closed", query: "status=closed" },
];

function BulkDialog({
  open,
  onOpenChange,
  ids,
  engagementId,
  onDone,
}: {
  open: boolean;
  onOpenChange: (o: boolean) => void;
  ids: string[];
  engagementId: string;
  onDone: () => void;
}) {
  const { bulk } = useFindingMutations(engagementId);
  const [to, setTo] = React.useState("investigating");
  const [note, setNote] = React.useState("");
  const [conclusion, setConclusion] = React.useState("");
  const [results, setResults] = React.useState<{ ok: number; failed: { id: string; detail: string }[] } | null>(null);
  React.useEffect(() => {
    if (open) {
      setResults(null);
      setNote("");
      setConclusion("");
    }
  }, [open]);
  const needsNote = to !== "investigating";
  const valid = (!needsNote || note.trim()) && (to !== "closed" || conclusion);
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        title={`Update ${ids.length} finding${ids.length === 1 ? "" : "s"}`}
        description="Each finding moves only if the change is valid from its current status."
        size="sm"
      >
        {results ? (
          <div className="flex flex-col gap-2">
            <p className="text-body text-ink">
              {formatCount(results.ok)} updated
              {results.failed.length ? `, ${formatCount(results.failed.length)} not updated` : ""}.
            </p>
            {results.failed.length > 0 && (
              <ul className="max-h-48 overflow-y-auto rounded-panel border border-rule text-meta">
                {results.failed.map((r) => (
                  <li key={r.id} className="border-b border-rule px-3 py-1.5 text-muted last:border-0">
                    {r.detail}
                  </li>
                ))}
              </ul>
            )}
            <DialogFooter>
              <Button variant="primary" onClick={() => onOpenChange(false)}>
                Done
              </Button>
            </DialogFooter>
          </div>
        ) : (
          <form
            className="flex flex-col gap-4"
            onSubmit={(e) => {
              e.preventDefault();
              bulk.mutate(
                {
                  finding_ids: ids,
                  to_status: to,
                  note: note.trim() || undefined,
                  conclusion: to === "closed" ? conclusion : undefined,
                },
                {
                  onSuccess: (r) => {
                    const failed = r.results
                      .filter((x) => !x.ok)
                      .map((x) => ({
                        id: String(x.finding_id),
                        detail: x.detail ?? x.errors?.[0]?.message ?? "Not allowed",
                      }));
                    setResults({ ok: r.results.length - failed.length, failed });
                    if (r.results.length - failed.length) toast.success(TRANSITION_TOAST[to] ?? "Findings updated");
                    onDone();
                  },
                  onError: (err) => toast.error(err instanceof ApiError ? err.detail : "Update failed"),
                },
              );
            }}
          >
            <Field label="Move to">
              <Segmented
                value={to}
                onChange={setTo}
                options={[
                  { value: "investigating", label: "Investigating" },
                  { value: "escalated", label: "Escalated" },
                  { value: "closed", label: "Closed" },
                  { value: "open", label: "Reopen" },
                ]}
              />
            </Field>
            {to === "closed" && (
              <Field label="Conclusion" required htmlFor="b-conc">
                <NativeSelect id="b-conc" value={conclusion} onChange={(e) => setConclusion(e.target.value)}>
                  <option value="">Choose</option>
                  {enumOptions("conclusion").map((c) => (
                    <option key={c.value} value={c.value}>
                      {c.label}
                    </option>
                  ))}
                </NativeSelect>
              </Field>
            )}
            <Field label="Note" required={needsNote} htmlFor="b-note">
              <Textarea id="b-note" value={note} onChange={(e) => setNote(e.target.value)} rows={3} />
            </Field>
            <DialogFooter>
              <Button type="button" variant="ghost" onClick={() => onOpenChange(false)}>
                Cancel
              </Button>
              <Button type="submit" variant="primary" disabled={!valid} loading={bulk.isPending}>
                Update findings
              </Button>
            </DialogFooter>
          </form>
        )}
      </DialogContent>
    </Dialog>
  );
}

export default function FindingsPage() {
  const { id, locked } = useEngagementCtx();
  const [f, set] = useUrlState(KEYS);
  const [findingId, openFinding] = useOverlayParam("finding");
  const stages = useStages();
  const order = useReviewOrder(id);
  const [selected, setSelected] = React.useState<Set<string>>(new Set());
  const [bulkOpen, setBulkOpen] = React.useState(false);
  const [saved, setSaved] = React.useState<SavedFilter[]>(loadSaved);
  const offset = Number(f.offset ?? 0);

  const filters: FindingFilters = {
    scope: (f.scope as "current" | "all" | undefined) ?? "current",
    stage: f.stage,
    module: f.module,
    rule_id: f.rule_id,
    severity: f.severity as FindingFilters["severity"],
    status: f.status as FindingFilters["status"],
    conclusion: f.conclusion as FindingFilters["conclusion"],
    needs_reconfirmation: f.needs_reconfirmation === "true" ? true : undefined,
    search: f.search,
    sort: (f.sort as FindingFilters["sort"]) ?? "severity",
    limit: LIMIT,
    offset,
  };
  const q = useFindings(id, filters);
  const useOrder = f.order === "suggested" && !!order.data?.order?.length;
  const rows = React.useMemo(() => {
    const items = q.data?.items ?? [];
    if (!useOrder) return items;
    const pos = new Map(order.data!.order.map((fid, i) => [fid, i]));
    return [...items].sort((a, b) => (pos.get(a.id) ?? 1e9) - (pos.get(b.id) ?? 1e9));
  }, [q.data, useOrder, order.data]);

  const currentQuery = new URLSearchParams(
    Object.entries(f).filter(([k, v]) => v && k !== "offset") as [string, string][],
  ).toString();
  const saveCurrent = () => {
    const name = window.prompt("Name this filter");
    if (!name) return;
    const next = [...saved.filter((s) => s.name !== name), { name, query: currentQuery }];
    setSaved(next);
    try {
      localStorage.setItem(SAVED_KEY, JSON.stringify(next));
    } catch {
      /* ignore */
    }
  };
  const applyQuery = (query: string) => {
    const p = new URLSearchParams(query);
    set(Object.fromEntries(KEYS.map((k) => [k, p.get(k) ?? null])));
  };

  const columns = React.useMemo<ColumnDef<Finding, unknown>[]>(
    () => [
      {
        header: "Severity",
        id: "severity",
        meta: { sortKey: "severity" },
        cell: ({ row }) => <SeverityBadge value={row.original.severity} />,
      },
      {
        header: "Finding",
        id: "title",
        meta: { fixed: true },
        cell: ({ row }) => (
          <div className="max-w-[30rem] py-1.5">
            <div className="flex items-start gap-1.5">
              {row.original.needs_reconfirmation && (
                <Tooltip content="Amount changed since your conclusion — reconfirm">
                  <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-warn" aria-label="Needs reconfirmation" />
                </Tooltip>
              )}
              <span className="font-medium leading-5">{row.original.title}</span>
            </div>
            <div className="mt-0.5 flex flex-wrap items-center gap-1.5 text-meta text-muted">
              <span>{row.original.rule_id}</span>
              {row.original.rule_review_status === "draft" && (
                <Chip tone="warn" icon={false}>
                  Draft rule
                </Chip>
              )}
            </div>
          </div>
        ),
      },
      {
        header: "Stage",
        id: "stage",
        cell: ({ row }) => (
          <span className="text-muted">
            {stages.data?.find((s) => s.key === row.original.stage_key)?.title ?? row.original.stage_key}
          </span>
        ),
      },
      {
        header: "Amount",
        id: "amount",
        meta: { align: "right", sortKey: "amount" },
        cell: ({ row }) =>
          row.original.amount ? <Money value={row.original.amount} /> : <span className="text-muted">–</span>,
      },
      {
        header: "Status",
        id: "status",
        cell: ({ row }) => <EnumChip table="findingStatus" value={row.original.status} />,
      },
      {
        header: "Conclusion",
        id: "conclusion",
        cell: ({ row }) =>
          row.original.conclusion ? (
            <EnumChip table="conclusion" value={row.original.conclusion} icon={false} />
          ) : (
            <span className="text-muted">–</span>
          ),
      },
      {
        header: "Evidence",
        id: "evidence",
        meta: { align: "right" },
        cell: ({ row }) => formatCount(row.original.evidence_count),
      },
    ],
    [stages.data],
  );

  const stageOptions = (stages.data ?? [])
    .filter((s) => !HIDDEN_STAGES.has(s.key))
    .map((s) => ({ value: s.key, label: s.title }));
  const moduleOptions = [...new Set((stages.data ?? []).map((s) => s.module))].map((m) => ({ value: m, label: m }));
  const anyFilter = KEYS.some((k) => k !== "offset" && k !== "sort" && k !== "scope" && k !== "order" && f[k]);

  return (
    <EPage
      title="Findings"
      subtitle="Exceptions raised by the procedures, for your review. A finding is never a conclusion until you close it."
      wide
    >
      {order.data?.order?.length ? (
        <Banner
          tone="info"
          title="A suggested review order is available"
          action={
            <Button size="sm" onClick={() => set({ order: useOrder ? null : "suggested" })}>
              {useOrder ? "Use normal sort" : "Sort by suggested order"}
            </Button>
          }
        >
          From the accepted triage suggestion. It only changes the order shown here.
        </Banner>
      ) : null}
      <div className="flex flex-wrap items-center gap-1.5">
        {[...PRESETS, ...saved].map((p) => (
          <span key={p.name} className="inline-flex items-center">
            <button
              type="button"
              onClick={() => applyQuery(p.query)}
              className={`inline-flex h-7 items-center rounded-input border px-2.5 text-table ${currentQuery === p.query ? "border-ink bg-ink text-paper" : "border-rule bg-surface text-ink hover:bg-sunk"}`}
            >
              {p.name}
            </button>
            {saved.includes(p as SavedFilter) && (
              <button
                type="button"
                aria-label={`Remove saved filter ${p.name}`}
                className="ml-0.5 rounded-input p-0.5 text-muted hover:text-ink"
                onClick={() => {
                  const next = saved.filter((s) => s.name !== p.name);
                  setSaved(next);
                  localStorage.setItem(SAVED_KEY, JSON.stringify(next));
                }}
              >
                <X className="h-3 w-3" />
              </button>
            )}
          </span>
        ))}
        {anyFilter && (
          <>
            <Button size="sm" variant="subtle" onClick={saveCurrent}>
              <Bookmark /> Save this filter
            </Button>
            <Button size="sm" variant="subtle" onClick={() => applyQuery("")}>
              Clear filters
            </Button>
          </>
        )}
      </div>
      <DataTable
        caption="Findings"
        columns={columns}
        data={rows}
        loading={q.isLoading}
        error={q.error}
        onRetry={() => void q.refetch()}
        rowId={(r) => r.id}
        onRowClick={(r) => openFinding(r.id)}
        activeRowId={findingId}
        sort={{ value: filters.sort as string, onChange: (v) => set({ sort: v }) }}
        selection={locked ? undefined : { selected, onChange: setSelected }}
        paging={q.data ? { total: q.data.total, limit: LIMIT, offset, onChange: (o) => set({ offset: o }) } : undefined}
        emptyTitle={anyFilter ? "No findings match these filters" : "No findings"}
        emptyBody={
          anyFilter
            ? "Clear a filter to see more."
            : "Run procedures to raise findings, or check that the procedures have run."
        }
        toolbar={
          <>
            <Segmented
              size="sm"
              value={filters.scope}
              onChange={(v) => set({ scope: v === "current" ? null : v })}
              options={[
                { value: "current", label: "Current" },
                { value: "all", label: "All runs" },
              ]}
              ariaLabel="Scope"
            />
            <SearchBox
              value={f.search}
              onChange={(v) => set({ search: v })}
              placeholder="Search title or rule"
              className="w-56"
            />
            <FilterSelect
              label="Severity"
              value={f.severity}
              onChange={(v) => set({ severity: v })}
              options={enumOptions("severity")}
            />
            <FilterSelect
              label="Status"
              value={f.status}
              onChange={(v) => set({ status: v })}
              options={enumOptions("findingStatus")}
            />
            <FilterSelect label="Stage" value={f.stage} onChange={(v) => set({ stage: v })} options={stageOptions} />
            <FilterSelect
              label="Module"
              value={f.module}
              onChange={(v) => set({ module: v })}
              options={moduleOptions}
            />
            <FilterSelect
              label="Conclusion"
              value={f.conclusion}
              onChange={(v) => set({ conclusion: v })}
              options={enumOptions("conclusion")}
            />
            {f.rule_id && (
              <Chip tone="accent" icon={false}>
                Rule {f.rule_id}
                <button aria-label="Clear rule filter" onClick={() => set({ rule_id: null })}>
                  <X className="h-3 w-3" />
                </button>
              </Chip>
            )}
            {selected.size > 0 && (
              <Button size="sm" variant="primary" onClick={() => setBulkOpen(true)}>
                Update {selected.size} selected
              </Button>
            )}
          </>
        }
      />
      <BulkDialog
        open={bulkOpen}
        onOpenChange={setBulkOpen}
        ids={[...selected]}
        engagementId={id}
        onDone={() => setSelected(new Set())}
      />
    </EPage>
  );
}

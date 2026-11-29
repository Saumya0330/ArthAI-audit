/** Ledger mapping (FRONTEND_PLAN §8.9): versions, workbench, head totals, change log, diff. */
import * as React from "react";
import { Link, Route, Routes, useNavigate, useParams } from "react-router-dom";
import type { ColumnDef } from "@tanstack/react-table";
import { ChevronRight, Download, Upload, Wand2 } from "lucide-react";
import { toast } from "sonner";
import { ApiError } from "@/api/errors";
import { downloadFile } from "@/api/download";
import type {
  HeadTotal,
  Json,
  MappingChange,
  MappingEntry,
  MappingPreview,
  MappingValidation,
  MappingVersion,
} from "@/api/types";
import { Button } from "@/components/ui/button";
import { Field, NativeSelect, Switch, Textarea } from "@/components/ui/form-controls";
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/overlay";
import { Panel, Skeleton } from "@/components/ui/misc";
import { DataTable } from "@/components/data/DataTable";
import { AuditTick, Chip, DateText, EnumChip, NetAmount } from "@/components/data/display";
import { KeyValue } from "@/components/data/KeyValue";
import { FilterChips, FilterSelect, SearchBox } from "@/components/data/filters";
import { Banner, EmptyState, ErrorPanel, PageError } from "@/components/feedback/feedback";
import { ConfirmDialog } from "@/components/overlays/ConfirmDialog";
import { enumLabel, enumOptions } from "@/lib/enums";
import { formatCount, formatMoney, humanize } from "@/lib/format";
import { useUrlState } from "@/lib/hooks";
import { cn } from "@/lib/utils";
import { EPage } from "@/features/engagement/EPage";
import { useEngagementCtx } from "@/features/engagement/context";
import { useStages } from "@/features/runs/api";
import { closingNet, HeadPicker, EntryEditor, TagPicker } from "./EntryEditor";
import {
  importMappingCsv,
  useHeadTotals,
  useMappingChanges,
  useMappingDiff,
  useMappingEntries,
  useMappingMutations,
  useMappingSummary,
  useMappingVersion,
  useMappingVersions,
  useTaxonomyHeads,
  useTaxTags,
} from "./api";

// ------------------------------------------------------------------ summary + versions
function MappingHome() {
  const { id, locked } = useEngagementCtx();
  const navigate = useNavigate();
  const summary = useMappingSummary(id);
  const versions = useMappingVersions(id);
  const { createDraft } = useMappingMutations(id);
  const s = summary.data;
  const create = (from: "latest_approved" | "scratch") =>
    createDraft.mutate(from, {
      onSuccess: (v) => {
        toast.success(`Draft version ${v.version_no} created`);
        navigate(`/e/${id}/mapping/${v.id}`);
      },
      onError: (e) => {
        if (e instanceof ApiError && e.status === 409 && s?.draft) navigate(`/e/${id}/mapping/${s.draft.id}`);
        else toast.error(e instanceof ApiError ? e.detail : "Could not create a draft");
      },
    });
  const columns = React.useMemo<ColumnDef<MappingVersion, unknown>[]>(
    () => [
      {
        header: "Version",
        id: "no",
        cell: ({ row }) => <span className="tabular font-medium">v{row.original.version_no}</span>,
      },
      {
        header: "Status",
        id: "status",
        cell: ({ row }) => <EnumChip table="mappingVersionStatus" value={row.original.status} />,
      },
      {
        header: "Mapped",
        id: "mapped",
        meta: { align: "right" },
        cell: ({ row }) => `${formatCount(row.original.stats.mapped)} of ${formatCount(row.original.stats.entries)}`,
      },
      {
        header: "Needs review",
        id: "nr",
        meta: { align: "right" },
        cell: ({ row }) => formatCount(row.original.stats.needs_review),
      },
      { header: "Created", id: "created", cell: ({ row }) => <DateText value={row.original.created_at} time /> },
      { header: "Approved", id: "approved", cell: ({ row }) => <DateText value={row.original.approved_at} time /> },
    ],
    [],
  );
  if (summary.error) return <ErrorPanel error={summary.error} />;
  return (
    <div className="flex flex-col gap-6">
      {!s ? (
        <Skeleton className="h-28 w-full" />
      ) : (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
          <Panel title="Approved version">
            {s.approved ? (
              <div className="flex flex-col gap-1">
                <p className="text-section font-medium text-ink">v{s.approved.version_no}</p>
                <p className="text-meta text-muted">
                  Approved <DateText value={s.approved.approved_at} time />
                </p>
                <Link to={`/e/${id}/mapping/${s.approved.id}`} className="text-body text-ink-blue hover:underline">
                  Open
                </Link>
              </div>
            ) : (
              <p className="text-body text-muted">Nothing approved yet. Procedures that need a mapping cannot run.</p>
            )}
          </Panel>
          <Panel title="Draft">
            {s.draft ? (
              <div className="flex flex-col gap-1">
                <p className="text-section font-medium text-ink">v{s.draft.version_no}</p>
                <p className="tabular text-meta text-muted">
                  {formatCount(s.draft.stats.mapped)} of {formatCount(s.draft.stats.entries)} mapped,{" "}
                  {formatCount(s.draft.stats.needs_review)} to review
                </p>
                <Link to={`/e/${id}/mapping/${s.draft.id}`} className="text-body text-ink-blue hover:underline">
                  Continue the draft
                </Link>
              </div>
            ) : (
              <p className="text-body text-muted">No draft open.</p>
            )}
          </Panel>
          <Panel title="Coverage">
            <div className="flex items-center gap-2 text-body text-ink">
              {s.coverage_ok ? (
                <>
                  <AuditTick /> Every ledger with activity is covered
                </>
              ) : (
                <span className="text-muted">
                  {s.approved
                    ? `${Array.isArray(s.approved.uncovered_ledgers) ? s.approved.uncovered_ledgers.length : s.approved.uncovered_ledgers} ledger(s) not covered by the approved version.`
                    : "Approve a version that covers every ledger with activity."}
                </span>
              )}
            </div>
          </Panel>
        </div>
      )}
      {!locked && s && !s.draft && (
        <div className="flex flex-wrap gap-2">
          {s.approved && (
            <Button variant="primary" loading={createDraft.isPending} onClick={() => create("latest_approved")}>
              Create draft from approved
            </Button>
          )}
          <Button
            variant={s.approved ? "secondary" : "primary"}
            loading={createDraft.isPending}
            onClick={() => create("scratch")}
          >
            {s.approved ? "Create draft from scratch" : "Start mapping"}
          </Button>
        </div>
      )}
      <section className="flex flex-col gap-2">
        <h2 className="text-section font-medium text-ink">Versions</h2>
        <DataTable
          caption="Mapping versions"
          columns={columns}
          data={versions.data}
          loading={versions.isLoading}
          rowId={(r) => r.id}
          onRowClick={(r) => navigate(`/e/${id}/mapping/${r.id}`)}
          emptyTitle="No versions yet"
          hideToolbar
          maxHeight="none"
        />
      </section>
    </div>
  );
}

// ------------------------------------------------------------------ preview modal
function PreviewDialog({
  open,
  onOpenChange,
  preview,
  onConfirm,
  saving,
  stageTitle,
}: {
  open: boolean;
  onOpenChange: (o: boolean) => void;
  preview: MappingPreview | null;
  onConfirm: () => void;
  saving: boolean;
  stageTitle: (k: string) => string;
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent title="Check the impact before saving" size="lg">
        {!preview ? (
          <Skeleton className="h-40 w-full" />
        ) : (
          <div className="flex flex-col gap-4">
            <dl className="grid grid-cols-3 gap-3 text-body">
              <div>
                <dt className="text-meta text-muted">Unmapped ledgers</dt>
                <dd className="tabular text-ink">
                  {preview.unmapped_before} to {preview.unmapped_after}
                </dd>
              </div>
              <div>
                <dt className="text-meta text-muted">Ledgers moved</dt>
                <dd className="tabular text-ink">
                  {typeof preview.ledgers_moved === "number"
                    ? preview.ledgers_moved
                    : Array.isArray(preview.ledgers_moved)
                      ? preview.ledgers_moved.length
                      : "–"}
                </dd>
              </div>
              <div>
                <dt className="text-meta text-muted">Procedures that would need a re-run</dt>
                <dd className="text-ink">
                  {preview.stages_that_would_become_stale.length
                    ? preview.stages_that_would_become_stale.map(stageTitle).join(", ")
                    : "None"}
                </dd>
              </div>
            </dl>
            {preview.head_totals.length > 0 && (
              <table className="w-full text-table">
                <caption className="sr-only">Head totals before and after</caption>
                <thead className="bg-sunk text-meta text-muted">
                  <tr>
                    <th className="h-8 px-3 text-left font-medium">Head</th>
                    <th className="px-3 text-right font-medium">Before</th>
                    <th className="px-3 text-right font-medium">After</th>
                    <th className="px-3 text-right font-medium">Change</th>
                  </tr>
                </thead>
                <tbody>
                  {preview.head_totals.map((h) => (
                    <tr key={h.code} className="h-row border-t border-rule">
                      <td className="px-3 text-ink">{h.label}</td>
                      <td className="num px-3">
                        <NetAmount value={h.before_net} />
                      </td>
                      <td className="num px-3">
                        <NetAmount value={h.after_net} />
                      </td>
                      <td className="num px-3">
                        <NetAmount value={h.change_net} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            {preview.problems &&
              (Array.isArray(preview.problems)
                ? preview.problems.length > 0
                : Object.keys(preview.problems as object).length > 0) && (
                <Banner tone="warn" title="Problems">
                  <KeyValue data={preview.problems as Json} />
                </Banner>
              )}
            {preview.note && <p className="text-meta text-muted">{preview.note}</p>}
          </div>
        )}
        <DialogFooter>
          <Button variant="ghost" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button variant="primary" onClick={onConfirm} loading={saving} disabled={!preview}>
            Save changes
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

// ------------------------------------------------------------------ head totals
function HeadTotalsView({ versionId }: { versionId: string }) {
  const q = useHeadTotals(versionId);
  if (q.error) return <ErrorPanel error={q.error} />;
  if (!q.data) return <Skeleton className="h-64 w-full" />;
  const d = q.data;
  const Row = ({ h, depth }: { h: HeadTotal; depth: number }) => (
    <>
      <tr className={cn("h-row border-t border-rule", depth === 0 && "font-medium")}>
        <td className="px-3 text-ink" style={{ paddingLeft: 12 + depth * 18 }}>
          {h.label}
        </td>
        <td className="num px-3">{formatMoney(h.closing_debit, { zero: "–" })}</td>
        <td className="num px-3">{formatMoney(h.closing_credit, { zero: "–" })}</td>
        <td className="num px-3">
          <NetAmount value={h.closing_net} />
        </td>
      </tr>
      {h.children.map((c) => (
        <Row key={c.code} h={c} depth={depth + 1} />
      ))}
    </>
  );
  const groups: [string, HeadTotal[]][] = [
    ["Balance sheet", d.heads.filter((h) => h.statement === "BS")],
    ["Profit and loss", d.heads.filter((h) => h.statement === "PL")],
  ];
  return (
    <div className="flex flex-col gap-4">
      <Banner
        tone={d.ties_to_trial_balance ? "ok" : "danger"}
        title={
          d.ties_to_trial_balance
            ? "Mapped heads tie to the trial balance"
            : "Mapped heads do not tie to the trial balance"
        }
      >
        Trial balance net {formatMoney(d.trial_balance_net)}, mapped {formatMoney(d.mapped_net)}, unmapped{" "}
        {formatMoney(d.unmapped.closing_net)}.
      </Banner>
      {groups.map(([g, hs]) => (
        <Panel
          key={g}
          title={g}
          bodyClassName="p-0"
          description={`Net ${formatMoney(g === "Balance sheet" ? d.balance_sheet_net : d.profit_loss_net)} (Dr positive)`}
        >
          <table className="w-full text-table">
            <caption className="sr-only">{g} head totals</caption>
            <thead className="bg-sunk text-meta text-muted">
              <tr>
                <th className="h-8 px-3 text-left font-medium">Head</th>
                <th className="px-3 text-right font-medium">Dr</th>
                <th className="px-3 text-right font-medium">Cr</th>
                <th className="px-3 text-right font-medium">Net</th>
              </tr>
            </thead>
            <tbody>
              {hs.map((h) => (
                <Row key={h.code} h={h} depth={0} />
              ))}
            </tbody>
          </table>
        </Panel>
      ))}
    </div>
  );
}

function ChangesView({ versionId }: { versionId: string }) {
  const [offset, setOffset] = React.useState(0);
  const [ledger, setLedger] = React.useState("");
  const q = useMappingChanges(versionId, { ledger_key: ledger || undefined, limit: 100, offset });
  const v = (x: Json) => (x === null || x === undefined ? "–" : typeof x === "object" ? JSON.stringify(x) : String(x));
  const columns = React.useMemo<ColumnDef<MappingChange, unknown>[]>(
    () => [
      { header: "When", id: "at", cell: ({ row }) => <DateText value={row.original.at} time /> },
      { header: "Ledger", id: "ledger", cell: ({ row }) => row.original.ledger_key },
      { header: "Field", id: "field", cell: ({ row }) => humanize(row.original.field) },
      {
        header: "From",
        id: "old",
        cell: ({ row }) => <span className="block max-w-[14rem] truncate text-muted">{v(row.original.old_value)}</span>,
      },
      {
        header: "To",
        id: "new",
        cell: ({ row }) => <span className="block max-w-[14rem] truncate">{v(row.original.new_value)}</span>,
      },
      { header: "Source", id: "src", cell: ({ row }) => humanize(row.original.source) },
    ],
    [],
  );
  return (
    <DataTable
      caption="Change log"
      columns={columns}
      data={q.data?.items}
      loading={q.isLoading}
      rowId={(_r, i) => String(i)}
      paging={q.data ? { total: q.data.total, limit: 100, offset, onChange: setOffset } : undefined}
      toolbar={<SearchBox value={ledger} onChange={setLedger} placeholder="Ledger key" />}
      emptyTitle="No changes recorded"
    />
  );
}

// ------------------------------------------------------------------ workbench
type EntryFilter = "unmapped" | "needs_review" | "mapped" | "all";

function Workbench() {
  const { versionId = "" } = useParams();
  const { id, locked } = useEngagementCtx();
  const navigate = useNavigate();
  const version = useMappingVersion(versionId);
  const versions = useMappingVersions(id);
  const v = version.data;
  const heads = useTaxonomyHeads(v?.taxonomy.code, v?.taxonomy.version);
  const tags = useTaxTags();
  const stages = useStages();
  const [f, set] = useUrlState(["filter", "head", "tag", "provenance", "search", "offset", "tab", "entry"] as const);
  const filter = (f.filter as EntryFilter) ?? "all";
  const offset = Number(f.offset ?? 0);
  const entries = useMappingEntries(versionId, {
    filter,
    head: f.head,
    tag: f.tag,
    provenance: f.provenance,
    search: f.search,
    limit: 100,
    offset,
  });
  const m = useMappingMutations(id, versionId);
  const editable = v?.status === "draft" && !locked;
  const [selected, setSelected] = React.useState<Set<string>>(new Set());
  const [bulkOpen, setBulkOpen] = React.useState(false);
  const [bulkHead, setBulkHead] = React.useState<{ head: string | null; sub: string | null }>({
    head: null,
    sub: null,
  });
  const [bulkTags, setBulkTags] = React.useState<string[]>([]);
  const [bulkReviewed, setBulkReviewed] = React.useState<boolean | null>(null);
  const [preview, setPreview] = React.useState<MappingPreview | null>(null);
  const [previewOpen, setPreviewOpen] = React.useState(false);
  const [validation, setValidation] = React.useState<MappingValidation | null>(null);
  const [approveOpen, setApproveOpen] = React.useState(false);
  const [discardOpen, setDiscardOpen] = React.useState(false);
  const [importErrors, setImportErrors] = React.useState<ApiError | null>(null);
  const tab = f.tab ?? "entries";
  const counts = v?.stats;
  const stageTitle = (k: string) => stages.data?.find((s) => s.key === k)?.title ?? k;
  const current = entries.data?.items.find((e) => e.id === f.entry) ?? null;
  const headLabel = (code: string | null) => {
    if (!code) return null;
    for (const h of heads.data?.heads ?? []) {
      if (h.code === code) return h.label;
      const s = h.sub_heads.find((x) => x.code === code);
      if (s) return s.label;
    }
    return code;
  };

  const columns = React.useMemo<ColumnDef<MappingEntry, unknown>[]>(
    () => [
      {
        header: "Ledger",
        id: "ledger",
        meta: { fixed: true },
        cell: ({ row }) => (
          <div className="max-w-[16rem] py-1">
            <div className="flex items-center gap-1.5 font-medium">
              {row.original.reviewed && <AuditTick className="h-3.5 w-3.5" label="Reviewed" />}
              <span className="truncate">{row.original.ledger_name}</span>
            </div>
            <div className="truncate text-meta text-muted">{row.original.group_path}</div>
          </div>
        ),
      },
      {
        header: "Closing",
        id: "closing",
        meta: { align: "right" },
        cell: ({ row }) => <NetAmount value={closingNet(row.original)} />,
      },
      {
        header: "Head",
        id: "head",
        cell: ({ row }) =>
          row.original.head_code ? (
            <div className="max-w-[16rem] py-1">
              <div className="truncate">{headLabel(row.original.head_code)}</div>
              {row.original.subhead_code && (
                <div className="truncate text-meta text-muted">{headLabel(row.original.subhead_code)}</div>
              )}
            </div>
          ) : (
            <Chip tone="danger">Unmapped</Chip>
          ),
      },
      {
        header: "Tags",
        id: "tags",
        cell: ({ row }) => (
          <span className="flex max-w-[14rem] flex-wrap gap-1 py-1">
            {row.original.tags.map((t) => (
              <Chip key={t} icon={false} className="h-auto py-0.5">
                {t}
              </Chip>
            ))}
          </span>
        ),
      },
      {
        header: "Source",
        id: "prov",
        cell: ({ row }) =>
          row.original.provenance ? <EnumChip table="provenance" value={row.original.provenance} icon={false} /> : "–",
      },
      {
        header: "Confidence",
        id: "conf",
        meta: { align: "right" },
        cell: ({ row }) => (row.original.confidence ? `${Math.round(Number(row.original.confidence) * 100)}%` : "–"),
      },
      {
        header: "Review",
        id: "nr",
        cell: ({ row }) =>
          row.original.needs_review && !row.original.reviewed ? <Chip tone="warn">Needs review</Chip> : null,
      },
    ],
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [heads.data],
  );

  if (version.error) return <PageError error={version.error} />;
  if (!v) return <Skeleton className="h-96 w-full" />;

  const bulkChanges = () => {
    const changes: Record<string, unknown> = {};
    if (bulkHead.head !== null) {
      changes.head_code = bulkHead.head;
      changes.subhead_code = bulkHead.sub;
    }
    if (bulkTags.length) changes.add_tags = bulkTags;
    if (bulkReviewed !== null) changes.reviewed = bulkReviewed;
    return changes;
  };
  const runPreview = () => {
    const changes = bulkChanges();
    setPreview(null);
    setPreviewOpen(true);
    m.preview.mutate(
      [...selected].map((entry_id) => ({ entry_id, ...changes })),
      {
        onSuccess: setPreview,
        onError: (e) => {
          setPreviewOpen(false);
          toast.error(e instanceof ApiError ? e.detail : "Preview failed");
        },
      },
    );
  };
  const saveBulk = () =>
    m.bulk.mutate(
      { entry_ids: [...selected], changes: bulkChanges() },
      {
        onSuccess: (r) => {
          const rejected = r.results.filter((x) => x.status === "rejected" || x.status === "not_found");
          if (rejected.length)
            toast.warning(`${r.results.length - rejected.length} updated, ${rejected.length} rejected`);
          else toast.success(`${r.results.length} entries updated`);
          setPreviewOpen(false);
          setBulkOpen(false);
          setSelected(new Set());
        },
        onError: (e) => toast.error(e instanceof ApiError ? e.detail : "Save failed"),
      },
    );

  const doValidate = () =>
    m.validate.mutate(undefined, {
      onSuccess: (r) => {
        setValidation(r);
        if (!r.blockers.length)
          toast.success(r.warnings.length ? `No blockers, ${r.warnings.length} warning(s)` : "No problems found");
      },
    });

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <Link to={`/e/${id}/mapping`} className="text-body text-ink-blue hover:underline">
            Mapping
          </Link>
          <ChevronRight className="h-4 w-4 text-muted" />
          <NativeSelect
            value={v.id}
            onChange={(e) => navigate(`/e/${id}/mapping/${e.target.value}`)}
            className="h-7 w-auto text-table"
            aria-label="Version"
          >
            {versions.data?.map((x) => (
              <option key={x.id} value={x.id}>
                v{x.version_no} {enumLabel("mappingVersionStatus", x.status).toLowerCase()}
              </option>
            ))}
          </NativeSelect>
          <EnumChip table="mappingVersionStatus" value={v.status} />
          <span className="tabular text-meta text-muted">
            {formatCount(v.stats.mapped)} of {formatCount(v.stats.entries)} mapped
          </span>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {editable && (
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button loading={m.autoMap.isPending}>
                  <Wand2 /> Auto-map
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent>
                {(["unmapped", "auto_unreviewed"] as const).map((sc) => (
                  <DropdownMenuItem
                    key={sc}
                    onSelect={() =>
                      m.autoMap.mutate(sc, {
                        onSuccess: (r) =>
                          toast.success(
                            `Auto-map: ${r.created} created, ${r.updated} updated, ${r.unchanged} unchanged`,
                          ),
                        onError: (e) => toast.error(e instanceof ApiError ? e.detail : "Auto-map failed"),
                      })
                    }
                  >
                    {sc === "unmapped" ? "Unmapped ledgers only" : "Unmapped and unreviewed automatic entries"}
                  </DropdownMenuItem>
                ))}
              </DropdownMenuContent>
            </DropdownMenu>
          )}
          {editable && (
            <Button onClick={doValidate} loading={m.validate.isPending}>
              Validate
            </Button>
          )}
          <Button
            variant="subtle"
            onClick={() =>
              void downloadFile(`/api/v1/mapping-versions/${v.id}/export.csv`, `mapping-v${v.version_no}.csv`)
            }
          >
            <Download /> CSV
          </Button>
          {editable && (
            <label className="inline-flex h-8 cursor-pointer items-center gap-1.5 rounded-input px-3 text-body text-muted hover:bg-sunk hover:text-ink">
              <Upload className="h-4 w-4" /> Import
              <input
                type="file"
                accept=".csv"
                className="sr-only"
                onChange={async (e) => {
                  const file = e.target.files?.[0];
                  e.target.value = "";
                  if (!file) return;
                  setImportErrors(null);
                  try {
                    await importMappingCsv(v.id, file);
                    toast.success("CSV imported");
                    void version.refetch();
                    void entries.refetch();
                  } catch (err) {
                    if (err instanceof ApiError) setImportErrors(err);
                    else toast.error("Import failed");
                  }
                }}
              />
            </label>
          )}
          {v.status !== "draft" && versions.data && versions.data.length > 1 && (
            <NativeSelect
              className="h-8 w-auto"
              aria-label="Compare with"
              value=""
              onChange={(e) => e.target.value && navigate(`/e/${id}/mapping/${v.id}/diff/${e.target.value}`)}
            >
              <option value="">Compare with…</option>
              {versions.data
                .filter((x) => x.id !== v.id)
                .map((x) => (
                  <option key={x.id} value={x.id}>
                    v{x.version_no}
                  </option>
                ))}
            </NativeSelect>
          )}
          {editable && (
            <>
              <Button variant="ghost" onClick={() => setDiscardOpen(true)}>
                Discard
              </Button>
              <Button variant="primary" onClick={() => setApproveOpen(true)}>
                Approve
              </Button>
            </>
          )}
        </div>
      </div>

      {importErrors && (
        <Banner
          tone="danger"
          title={importErrors.detail}
          action={
            <Button size="sm" variant="subtle" onClick={() => setImportErrors(null)}>
              Dismiss
            </Button>
          }
        >
          Nothing was imported. Fix these rows and import again.
          {importErrors.fieldErrors.length > 0 && (
            <ul className="mt-1 max-h-40 list-disc overflow-y-auto pl-5">
              {importErrors.fieldErrors.map((x, i) => (
                <li key={i}>
                  {x.field}: {x.message}
                </li>
              ))}
            </ul>
          )}
        </Banner>
      )}
      {validation && (validation.blockers.length > 0 || validation.warnings.length > 0) && (
        <Banner
          tone={validation.blockers.length ? "danger" : "warn"}
          title={
            validation.blockers.length
              ? `${validation.blockers.length} blocker(s) prevent approval`
              : `${validation.warnings.length} warning(s)`
          }
          action={
            <Button size="sm" variant="subtle" onClick={() => setValidation(null)}>
              Dismiss
            </Button>
          }
        >
          <ul className="mt-1 flex flex-col gap-1">
            {[...validation.blockers, ...validation.warnings].map((b, i) => (
              <li key={i}>
                <span className="font-medium text-ink">{b.message}</span>{" "}
                {b.ledger_keys.slice(0, 6).map((k, j) => (
                  <button
                    key={k}
                    className="text-ink-blue hover:underline"
                    onClick={() => set({ search: k, filter: "all", tab: null, entry: b.entry_ids[j] ?? null })}
                  >
                    {k}
                    {j < Math.min(b.ledger_keys.length, 6) - 1 ? ", " : ""}
                  </button>
                ))}
                {b.ledger_keys.length > 6 && <span className="text-muted"> and {b.ledger_keys.length - 6} more</span>}
              </li>
            ))}
          </ul>
        </Banner>
      )}

      <nav className="flex gap-5 border-b border-rule" aria-label="Mapping views">
        {[
          ["entries", "Entries"],
          ["totals", "Head totals"],
          ["changes", "Change log"],
        ].map(([k, l]) => (
          <button
            key={k}
            onClick={() => set({ tab: k === "entries" ? null : k })}
            className={cn(
              "-mb-px border-b-2 px-0.5 pb-2 pt-1 text-body",
              tab === k ? "border-ink font-medium text-ink" : "border-transparent text-muted hover:text-ink",
            )}
          >
            {l}
          </button>
        ))}
      </nav>

      {tab === "totals" ? (
        <HeadTotalsView versionId={v.id} />
      ) : tab === "changes" ? (
        <ChangesView versionId={v.id} />
      ) : (
        <div className="grid grid-cols-1 gap-4 2xl:grid-cols-[minmax(0,1fr)_420px] xl:grid-cols-[minmax(0,1fr)_380px]">
          <div className="flex min-w-0 flex-col gap-3">
            <FilterChips
              value={filter}
              onChange={(x) => set({ filter: x === "all" ? null : x })}
              options={[
                { value: "unmapped", label: "Unmapped", count: counts?.unmapped },
                { value: "needs_review", label: "Needs review", count: counts?.needs_review },
                { value: "mapped", label: "Mapped", count: counts?.mapped },
                { value: "all", label: "All", count: counts?.entries },
              ]}
            />
            <DataTable
              caption="Mapping entries"
              columns={columns}
              data={entries.data?.items}
              loading={entries.isLoading}
              error={entries.error}
              rowId={(r) => r.id}
              onRowClick={(r) => set({ entry: r.id, offset: offset || null })}
              activeRowId={f.entry ?? null}
              selection={editable ? { selected, onChange: setSelected } : undefined}
              paging={
                entries.data
                  ? { total: entries.data.total, limit: 100, offset, onChange: (o) => set({ offset: o }) }
                  : undefined
              }
              emptyTitle={filter === "unmapped" ? "Every ledger is mapped" : "No entries match"}
              toolbar={
                <>
                  <SearchBox
                    value={f.search}
                    onChange={(x) => set({ search: x })}
                    placeholder="Search ledgers"
                    className="w-52"
                  />
                  <FilterSelect
                    label="Source"
                    value={f.provenance}
                    onChange={(x) => set({ provenance: x })}
                    options={enumOptions("provenance")}
                  />
                  <FilterSelect
                    label="Head"
                    value={f.head}
                    onChange={(x) => set({ head: x })}
                    options={(heads.data?.heads ?? [])
                      .filter((h) => h.mappable)
                      .map((h) => ({ value: h.code, label: h.label }))}
                  />
                  <FilterSelect
                    label="Tag"
                    value={f.tag}
                    onChange={(x) => set({ tag: x })}
                    options={(tags.data ?? []).map((t) => ({ value: t.code, label: t.label }))}
                  />
                  {selected.size > 0 && (
                    <Button size="sm" variant="primary" onClick={() => setBulkOpen(true)}>
                      Edit {selected.size} selected
                    </Button>
                  )}
                </>
              }
            />
          </div>
          <aside className="min-w-0 rounded-panel border border-rule bg-surface p-4 xl:sticky xl:top-4 xl:max-h-[calc(100dvh-140px)] xl:self-start xl:overflow-y-auto">
            {current && heads.data && tags.data ? (
              <EntryEditor
                entry={current}
                heads={heads.data.heads}
                tags={tags.data}
                editable={editable}
                saving={m.patchEntry.isPending}
                onSave={(body) => m.patchEntry.mutateAsync({ entryId: current.id, body })}
              />
            ) : (
              <EmptyState
                title="Choose a ledger"
                body="Pick a row to edit its head, tags and party details."
                compact
                className="border-0 p-0"
              />
            )}
          </aside>
        </div>
      )}

      <Dialog open={bulkOpen} onOpenChange={setBulkOpen}>
        <DialogContent
          title={`Edit ${selected.size} entries`}
          description="Only the fields you set are changed. You will see the impact before saving."
          size="lg"
        >
          {heads.data && tags.data && (
            <div className="flex flex-col gap-4">
              <Field label="Statement head">
                <HeadPicker
                  heads={heads.data.heads}
                  value={bulkHead.head}
                  sub={bulkHead.sub}
                  onChange={(h, s) => setBulkHead({ head: h, sub: s })}
                  id="bulk-head"
                />
              </Field>
              <Field label="Add tags">
                <TagPicker tags={tags.data} value={bulkTags} onChange={setBulkTags} />
              </Field>
              <label className="flex items-center gap-2 text-body text-ink">
                <Switch checked={bulkReviewed === true} onCheckedChange={(x) => setBulkReviewed(x ? true : null)} />{" "}
                Mark as reviewed
              </label>
            </div>
          )}
          <DialogFooter>
            <Button variant="ghost" onClick={() => setBulkOpen(false)}>
              Cancel
            </Button>
            <Button
              variant="primary"
              disabled={Object.keys(bulkChanges()).length === 0}
              loading={m.preview.isPending}
              onClick={runPreview}
            >
              Preview impact
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
      <PreviewDialog
        open={previewOpen}
        onOpenChange={setPreviewOpen}
        preview={preview}
        onConfirm={saveBulk}
        saving={m.bulk.isPending}
        stageTitle={stageTitle}
      />
      <ApproveDialog open={approveOpen} onOpenChange={setApproveOpen} versionNo={v.version_no} approve={m.approve} />
      <ConfirmDialog
        open={discardOpen}
        onOpenChange={setDiscardOpen}
        title={`Discard draft v${v.version_no}?`}
        description="All edits in this draft are dropped. Approved versions are not affected."
        confirmLabel="Discard draft"
        tone="danger"
        typed="discard"
        loading={m.discard.isPending}
        onConfirm={() =>
          m.discard.mutate(undefined, {
            onSuccess: () => {
              toast.success("Draft discarded");
              navigate(`/e/${id}/mapping`);
            },
          })
        }
      />
    </div>
  );
}

function ApproveDialog({
  open,
  onOpenChange,
  versionNo,
  approve,
}: {
  open: boolean;
  onOpenChange: (o: boolean) => void;
  versionNo: number;
  approve: ReturnType<typeof useMappingMutations>["approve"];
}) {
  const [note, setNote] = React.useState("");
  const [err, setErr] = React.useState<ApiError | null>(null);
  React.useEffect(() => {
    if (open) {
      setNote("");
      setErr(null);
    }
  }, [open]);
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        title={`Approve mapping v${versionNo}`}
        description="Audit runs use the approved version. Approving makes the previous approved version superseded."
        size="sm"
      >
        <div className="flex flex-col gap-3">
          <Field label="Approval note" htmlFor="approve-note">
            <Textarea id="approve-note" value={note} onChange={(e) => setNote(e.target.value)} rows={3} />
          </Field>
          {err && (
            <div className="rounded-panel border border-danger/30 bg-danger/5 p-3 text-body">
              <p className="font-medium text-ink">{err.detail}</p>
              <ul className="mt-1 list-disc pl-5 text-muted">
                {err.fieldErrors.map((f, i) => (
                  <li key={i}>{f.message}</li>
                ))}
              </ul>
            </div>
          )}
        </div>
        <DialogFooter>
          <Button variant="ghost" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button
            variant="primary"
            loading={approve.isPending}
            onClick={() =>
              approve.mutate(note, {
                onSuccess: () => {
                  toast.success(`Mapping v${versionNo} approved`);
                  onOpenChange(false);
                },
                onError: (e) => setErr(e instanceof ApiError ? e : null),
              })
            }
          >
            Approve
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function DiffPage() {
  const { versionId = "", otherId = "" } = useParams();
  const { id } = useEngagementCtx();
  const q = useMappingDiff(otherId, versionId);
  const a = useMappingVersion(otherId);
  const b = useMappingVersion(versionId);
  return (
    <div className="flex flex-col gap-4">
      <div className="flex items-center gap-2 text-body">
        <Link to={`/e/${id}/mapping/${versionId}`} className="text-ink-blue hover:underline">
          Back to v{b.data?.version_no}
        </Link>
        <span className="text-muted">
          Changes from v{a.data?.version_no} to v{b.data?.version_no}
        </span>
      </div>
      {q.error ? (
        <ErrorPanel error={q.error} />
      ) : !q.data ? (
        <Skeleton className="h-64 w-full" />
      ) : (
        <Panel title="Field-level differences">
          <KeyValue data={q.data as Json} />
        </Panel>
      )}
    </div>
  );
}

export default function MappingRoutes() {
  return (
    <EPage
      title="Ledger mapping"
      subtitle="Classify every ledger into a statement head, tax tags and party details. Audit runs use the approved version."
      wide
    >
      <Routes>
        <Route index element={<MappingHome />} />
        <Route path=":versionId" element={<Workbench />} />
        <Route path=":versionId/diff/:otherId" element={<DiffPage />} />
      </Routes>
    </EPage>
  );
}

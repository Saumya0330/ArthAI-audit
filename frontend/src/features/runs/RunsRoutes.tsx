/** Audit runs (FRONTEND_PLAN §8.18): history and run detail with pins, stages and rules executed. */
import * as React from "react";
import { Link, Route, Routes, useNavigate, useParams } from "react-router-dom";
import type { ColumnDef } from "@tanstack/react-table";
import { toast } from "sonner";
import { ApiError } from "@/api/errors";
import type { AuditRun, RunStage } from "@/api/types";
import { Button } from "@/components/ui/button";
import { Panel, Skeleton } from "@/components/ui/misc";
import { DataTable } from "@/components/data/DataTable";
import { AuditTick, Chip, DateText, EnumChip, StatusGlyph } from "@/components/data/display";
import { PageError } from "@/components/feedback/feedback";
import { formatCount, formatDateTime } from "@/lib/format";
import { stagePage } from "@/lib/stages";
import { EPage } from "@/features/engagement/EPage";
import { useEngagementCtx } from "@/features/engagement/context";
import { TERMINAL_RUN, useCancelRun, useReproduceRun, useRun, useRuns, useStages } from "./api";
import { trackRun } from "./runStore";

function duration(r: AuditRun) {
  if (!r.started_at || !r.finished_at) return "–";
  const s = (new Date(r.finished_at).getTime() - new Date(r.started_at).getTime()) / 1000;
  return s < 60 ? `${s.toFixed(1)} s` : `${Math.round(s / 60)} min`;
}

function ReproducibleBadge({ r }: { r: AuditRun }) {
  if (r.reproducible === true)
    return (
      <span className="inline-flex items-center gap-1 text-meta text-ink">
        <AuditTick className="h-3.5 w-3.5" /> Reproduced
      </span>
    );
  if (r.reproducible === false) return <Chip tone="danger">Not reproducible</Chip>;
  return null;
}

function RunsList() {
  const { id } = useEngagementCtx();
  const navigate = useNavigate();
  const stages = useStages();
  const [offset, setOffset] = React.useState(0);
  const q = useRuns(id, { limit: 25, offset });
  const title = (k: string) => stages.data?.find((s) => s.key === k)?.title ?? k;
  const columns = React.useMemo<ColumnDef<AuditRun, unknown>[]>(
    () => [
      { header: "Queued", id: "queued", cell: ({ row }) => <DateText value={row.original.queued_at} time /> },
      {
        header: "Status",
        id: "status",
        cell: ({ row }) => <EnumChip table="auditRunStatus" value={row.original.status} />,
      },
      {
        header: "Steps",
        id: "stages",
        cell: ({ row }) => (
          <span className="block max-w-[28rem] truncate">
            {row.original.stages.map((s) => title(s.stage_key)).join(", ")}
          </span>
        ),
      },
      { header: "Duration", id: "dur", meta: { align: "right" }, cell: ({ row }) => duration(row.original) },
      {
        header: "Checksum",
        id: "checksum",
        cell: ({ row }) => <span className="text-meta text-muted">{row.original.checksum?.slice(0, 12) ?? "–"}</span>,
      },
      { header: "Reproducible", id: "repro", cell: ({ row }) => <ReproducibleBadge r={row.original} /> },
    ],
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [stages.data],
  );
  return (
    <DataTable
      caption="Audit runs"
      columns={columns}
      data={q.data?.items}
      loading={q.isLoading}
      error={q.error}
      rowId={(r) => r.id}
      onRowClick={(r) => navigate(`/e/${id}/runs/${r.id}`)}
      paging={q.data ? { total: q.data.total, limit: 25, offset, onChange: setOffset } : undefined}
      emptyTitle="No runs yet"
      emptyBody="Use Run procedures in the header to start one."
      hideToolbar
    />
  );
}

function RunDetail() {
  const { runId = "" } = useParams();
  const { id, locked, client } = useEngagementCtx();
  const q = useRun(runId);
  const stages = useStages();
  const cancel = useCancelRun();
  const reproduce = useReproduceRun(id);
  const navigate = useNavigate();
  const [open, setOpen] = React.useState<string | null>(null);
  if (q.error) return <PageError error={q.error} onRetry={() => void q.refetch()} />;
  const r = q.data;
  if (!r) return <Skeleton className="h-64 w-full" />;
  const terminal = TERMINAL_RUN.has(r.status);
  const title = (k: string) => stages.data?.find((s) => s.key === k)?.title ?? k;
  const pins: [string, React.ReactNode][] = [
    ["Snapshot", r.snapshot_id ? <span className="text-meta">{r.snapshot_id.slice(0, 8)}</span> : "–"],
    [
      "Mapping version",
      r.mapping_version_id ? <span className="text-meta">{r.mapping_version_id.slice(0, 8)}</span> : "None",
    ],
    ["Rule pack", r.rule_pack ? `${r.rule_pack.pack_id} ${r.rule_pack.version}` : "–"],
    ["Parameters digest", <span className="text-meta">{r.params_digest?.slice(0, 16) ?? "–"}</span>],
    ["Inputs digest", <span className="text-meta">{r.inputs_digest?.slice(0, 16) ?? "–"}</span>],
    ["Code version", r.code_version ?? "–"],
    ["Checksum", <span className="break-all text-meta">{r.checksum ?? "–"}</span>],
  ];

  return (
    <div className="flex flex-col gap-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2 text-body">
          <Link to={`/e/${id}/runs`} className="text-ink-blue hover:underline">
            Runs
          </Link>
          <span className="text-muted">/</span>
          <span className="text-ink">{formatDateTime(r.queued_at)}</span>
          <EnumChip table="auditRunStatus" value={r.status} />
          <ReproducibleBadge r={r} />
        </div>
        <div className="flex gap-2">
          {!terminal && (
            <Button
              loading={cancel.isPending}
              disabled={r.cancel_requested}
              onClick={() => cancel.mutate(r.id, { onSuccess: () => toast("Cancelling after the current step") })}
            >
              {r.cancel_requested ? "Cancelling…" : "Cancel run"}
            </Button>
          )}
          {terminal && !locked && (
            <Button
              loading={reproduce.isPending}
              onClick={() =>
                reproduce.mutate(r.id, {
                  onSuccess: (x) => {
                    toast.success("Reproduction started");
                    trackRun({
                      runId: x.audit_run_id,
                      engagementId: id,
                      label: `${client?.name ?? "Run"} (reproduce)`,
                      startedAt: new Date().toISOString(),
                    });
                    navigate(`/e/${id}/runs/${x.audit_run_id}`);
                  },
                  onError: (e) => toast.error(e instanceof ApiError ? e.detail : "Could not reproduce"),
                })
              }
            >
              Reproduce
            </Button>
          )}
        </div>
      </div>
      {r.reproduces_run_id && (
        <p className="text-body text-muted">
          Reproduces{" "}
          <Link to={`/e/${id}/runs/${r.reproduces_run_id}`} className="text-ink-blue hover:underline">
            an earlier run
          </Link>
          .{" "}
          {r.reproducible === null
            ? "The comparison is made when it finishes."
            : r.reproducible
              ? "The results matched."
              : "The results differed."}
        </p>
      )}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)]">
        <Panel title="Steps" bodyClassName="p-0">
          <ul className="divide-y divide-rule">
            {r.stages.map((s: RunStage) => (
              <li key={s.stage_key}>
                <button
                  type="button"
                  className="flex w-full items-center justify-between gap-3 px-4 py-2.5 text-left hover:bg-sunk/60"
                  onClick={() => setOpen(open === s.stage_key ? null : s.stage_key)}
                  aria-expanded={open === s.stage_key}
                >
                  <span className="flex min-w-0 items-center gap-2.5">
                    <StatusGlyph
                      state={
                        s.status === "completed"
                          ? "done"
                          : s.status === "running"
                            ? "running"
                            : s.status === "failed"
                              ? "attention"
                              : "todo"
                      }
                    />
                    <span className="truncate text-body text-ink">{title(s.stage_key)}</span>
                  </span>
                  <span className="flex shrink-0 items-center gap-3 text-meta text-muted">
                    <span className="tabular">{formatCount(s.finding_count)} findings</span>
                    <EnumChip table="auditRunStageStatus" value={s.status} />
                  </span>
                </button>
                {open === s.stage_key && (
                  <div className="border-t border-rule bg-sunk/30 px-4 py-3">
                    {s.error && <p className="mb-2 text-body text-danger">{s.error}</p>}
                    <div className="mb-2 flex gap-4 text-body">
                      <Link to={stagePage(id, s.stage_key)} className="text-ink-blue hover:underline">
                        Open results
                      </Link>
                      <Link
                        to={`/e/${id}/findings?stage=${encodeURIComponent(s.stage_key)}&scope=all`}
                        className="text-ink-blue hover:underline"
                      >
                        Findings of this step
                      </Link>
                    </div>
                    <table className="w-full text-table">
                      <caption className="sr-only">Rules executed</caption>
                      <thead className="text-meta text-muted">
                        <tr>
                          <th className="py-1 text-left font-medium">Rule</th>
                          <th className="py-1 text-left font-medium">Version</th>
                          <th className="py-1 text-left font-medium">Review</th>
                          <th className="py-1 text-right font-medium">Findings</th>
                        </tr>
                      </thead>
                      <tbody>
                        {s.rules_executed.map((x) => (
                          <tr key={x.rule_id} className="border-t border-rule">
                            <td className="py-1 text-ink">
                              <Link
                                to={`/e/${id}/findings?rule_id=${encodeURIComponent(x.rule_id)}&scope=all`}
                                className="hover:underline"
                              >
                                {x.rule_id}
                              </Link>
                            </td>
                            <td className="py-1 text-muted">{x.version}</td>
                            <td className="py-1">
                              <EnumChip table="ruleReviewStatus" value={x.review_status} icon={false} />
                            </td>
                            <td className="num py-1">{formatCount(x.finding_count)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </li>
            ))}
          </ul>
        </Panel>
        <Panel title="Pinned inputs" description="Everything this run read is fixed, so the result can be reproduced.">
          <dl className="grid grid-cols-[9rem_1fr] gap-x-3 gap-y-2 text-body">
            {pins.map(([k, v]) => (
              <React.Fragment key={k}>
                <dt className="text-muted">{k}</dt>
                <dd className="min-w-0 text-ink">{v}</dd>
              </React.Fragment>
            ))}
            <dt className="text-muted">Started</dt>
            <dd className="text-ink">{formatDateTime(r.started_at)}</dd>
            <dt className="text-muted">Finished</dt>
            <dd className="text-ink">{formatDateTime(r.finished_at)}</dd>
          </dl>
        </Panel>
      </div>
    </div>
  );
}

export default function RunsRoutes() {
  return (
    <EPage
      title="Audit runs"
      subtitle="Each run executes procedures against pinned data and keeps its results unchanged."
      wide
    >
      <Routes>
        <Route index element={<RunsList />} />
        <Route path=":runId" element={<RunDetail />} />
      </Routes>
    </EPage>
  );
}

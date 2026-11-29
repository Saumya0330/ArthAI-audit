/**
 * Engagement overview (FRONTEND_PLAN §8.5). The audit journey band is the signature element and
 * the app's one orchestrated motion: completed nodes tick in sequence on first load.
 */
import * as React from "react";
import { Link, useNavigate } from "react-router-dom";
import { ArrowUpRight, Play } from "lucide-react";
import type { StageStatus } from "@/api/types";
import { Button } from "@/components/ui/button";
import { Panel, Skeleton } from "@/components/ui/misc";
import { DateText, EnumChip, StatusGlyph, type StepState } from "@/components/data/display";
import { ErrorPanel } from "@/components/feedback/feedback";
import { enumLabel } from "@/lib/enums";
import { formatCount, formatDateTime } from "@/lib/format";
import { combinedState, stageState } from "@/lib/stages";
import { cn } from "@/lib/utils";
import { useFirmUsers } from "@/features/home/api";
import { useJobs, useSnapshots } from "@/features/data/api";
import { useMappingSummary } from "@/features/mapping/api";
import { useExports } from "@/features/exports/api";
import { useRuns, useStageStatus } from "@/features/runs/api";
import { useFindings } from "@/features/findings/api";
import { useInputs, useReadiness } from "../api";
import { useEngagementCtx } from "../context";
import { rowsOf } from "@/features/inputs/InputField";

interface JourneyNode {
  key: string;
  label: string;
  to: string;
  state: StepState;
  status: string;
  tone?: "ok" | "warn" | "danger";
  next?: { title: string; body: string; action: string; to?: string; run?: string[] };
}

const READINESS_LINK: Record<string, string> = {
  client_valid: "setup/profile",
  client_scope: "setup/profile",
  gst_status: "setup/profile",
  members: "setup/members",
  member_shares: "setup/members",
  profile: "setup/profile",
  snapshot_active: "data",
  warnings_dispositioned: "data",
};

function stageNode(
  key: string,
  label: string,
  to: string,
  stages: StageStatus[] | undefined,
  keys: string[],
): JourneyNode {
  const list = keys.map((k) => stages?.find((s) => s.stage_key === k));
  const state = keys.length === 1 ? stageState(list[0]) : combinedState(list);
  const high = list.reduce((a, s) => a + (s?.head?.finding_counts.high ?? 0), 0);
  const stale = list.find((s) => s?.stale);
  const status =
    state === "running"
      ? "Running"
      : state === "stale"
        ? `Stale: ${enumLabel("staleReason", stale?.stale_reasons[0]).toLowerCase()}`
        : state === "done"
          ? high
            ? `${high} high finding${high === 1 ? "" : "s"}`
            : "Done"
          : state === "progress"
            ? "Partly run"
            : "Not run";
  return {
    key,
    label,
    to,
    state,
    status,
    tone: state === "stale" ? "warn" : state === "done" && high ? "danger" : state === "done" ? "ok" : undefined,
    next:
      state === "done" || state === "running"
        ? undefined
        : {
            title: state === "stale" ? `Re-run ${label.toLowerCase()}` : `Run ${label.toLowerCase()}`,
            body:
              state === "stale"
                ? "Something this step depends on changed since the last run."
                : "This procedure has not been run yet.",
            action: state === "stale" ? "Re-run" : "Run",
            run: keys,
          },
  };
}

export default function OverviewPage() {
  const { id, engagement, openRun, locked } = useEngagementCtx();
  const navigate = useNavigate();
  const readiness = useReadiness(id);
  const stageStatus = useStageStatus(id);
  const mapping = useMappingSummary(id);
  const snaps = useSnapshots(id);
  const jobs = useJobs(id, { limit: 1 });
  const exportsQ = useExports(id);
  const runs = useRuns(id, { limit: 3 });
  const inputs = useInputs(id);
  const users = useFirmUsers();
  const fOpen = useFindings(id, { status: "open", limit: 1 });
  const fInv = useFindings(id, { status: "investigating", limit: 1 });
  const fEsc = useFindings(id, { status: "escalated", limit: 1 });
  const fClosed = useFindings(id, { status: "closed", limit: 1 });
  const [animate] = React.useState(() => !sessionStorage.getItem(`arthai.journey.${id}`));
  React.useEffect(() => {
    try {
      sessionStorage.setItem(`arthai.journey.${id}`, "1");
    } catch {
      /* ignore */
    }
  }, [id]);

  const stages = stageStatus.data?.stages;
  const r = readiness.data;
  const active = snaps.data?.find((s) => s.is_active);
  const warningsOk = r?.items.find((i) => i.key === "warnings_dispositioned")?.status === "ok";
  const setupKeys = ["client_valid", "client_scope", "members", "profile"];
  const setupMissing = r?.items.filter((i) => setupKeys.includes(i.key) && i.status !== "ok") ?? [];
  const latestJob = jobs.data?.items[0];

  const nodes: JourneyNode[] = [
    {
      key: "data",
      label: "Tally data",
      to: "data",
      state: !active ? "todo" : warningsOk ? "done" : "attention",
      status: !active ? "Not loaded" : warningsOk ? `Snapshot #${active.snapshot_no}` : "Warnings open",
      tone: active && !warningsOk ? "warn" : active ? "ok" : undefined,
      next: !active
        ? {
            title: "Upload Tally data",
            body: "Export the company's masters and vouchers for the year from TallyPrime and upload the file.",
            action: "Open Tally data",
            to: "data",
          }
        : !warningsOk
          ? {
              title: "Acknowledge data warnings",
              body: "The active snapshot has warnings that must be dispositioned before procedures run.",
              action: "Review issues",
              to: latestJob ? `data/jobs/${latestJob.id}` : "data",
            }
          : undefined,
    },
    {
      key: "setup",
      label: "Setup",
      to: "setup/readiness",
      state: !r
        ? "todo"
        : setupMissing.length === 0
          ? "done"
          : setupMissing.some((i) => i.status === "missing")
            ? "attention"
            : "progress",
      status: !r
        ? "–"
        : setupMissing.length === 0
          ? "Complete"
          : `${setupMissing.length} item${setupMissing.length === 1 ? "" : "s"} open`,
      tone: setupMissing.length ? "warn" : "ok",
      next: setupMissing.length
        ? {
            title: "Complete the setup",
            body: setupMissing[0].message,
            action: "Open readiness",
            to: "setup/readiness",
          }
        : undefined,
    },
    {
      key: "mapping",
      label: "Mapping",
      to: "mapping",
      state:
        mapping.data?.approved && mapping.data.coverage_ok
          ? "done"
          : mapping.data?.draft || mapping.data?.approved
            ? "progress"
            : "todo",
      status:
        mapping.data?.approved && mapping.data.coverage_ok
          ? "Approved"
          : mapping.data?.draft
            ? "Draft in progress"
            : mapping.data?.approved
              ? "New ledgers unmapped"
              : "Not started",
      tone: mapping.data?.approved && mapping.data.coverage_ok ? "ok" : undefined,
      next:
        mapping.data?.approved && mapping.data.coverage_ok
          ? undefined
          : {
              title: "Approve the ledger mapping",
              body: "Classify every ledger with activity into a statement head and tax tags, then approve the version.",
              action: "Open mapping",
              to: "mapping",
            },
    },
    stageNode("opening", "Opening balances", "procedures/opening", stages, ["m4.opening_balances"]),
    stageNode("scrutiny", "Scrutiny", "procedures/scrutiny", stages, ["m6.scrutiny"]),
    stageNode("jet", "Journal entries", "procedures/jet", stages, ["m7.jet"]),
    stageNode("statements", "Statements", "statements/bs", stages, ["m8.statements"]),
    stageNode("gst", "GST", "tax/gst", stages, ["m9.gst"]),
    stageNode("tds", "TDS", "tax/tds", stages, ["m10.tds", "m10.credits"]),
    stageNode("form3cd", "Form 3CD", "tax/form3cd", stages, ["m11.form3cd"]),
    {
      key: "review",
      label: "Review",
      to: "review",
      state: ["signed_off", "archived"].includes(engagement.status)
        ? "done"
        : engagement.status === "under_review"
          ? "progress"
          : "todo",
      status: enumLabel("engagementStatus", engagement.status),
      next: ["signed_off", "archived"].includes(engagement.status)
        ? undefined
        : {
            title: "Review and sign off",
            body: "Prepare and review each stage, clear review notes, then send the engagement for review.",
            action: "Open review",
            to: "review",
          },
    },
    {
      key: "exports",
      label: "Exports",
      to: "exports",
      state: exportsQ.data?.some((j) => j.type === "full_pack_zip" && j.status === "completed")
        ? "done"
        : exportsQ.data?.length
          ? "progress"
          : "todo",
      status: exportsQ.data?.length
        ? `${exportsQ.data.length} export${exportsQ.data.length === 1 ? "" : "s"}`
        : "None yet",
      next: {
        title: "Export the audit pack",
        body: "Produce workpapers, statements, Form 3CD and the e-filing file.",
        action: "Open exports",
        to: "exports",
      },
    },
  ];
  const next = nodes.find((n) => n.state !== "done" && n.state !== "running" && n.next)?.next;

  const sevTotals = (stages ?? []).reduce(
    (a, s) => {
      const c = s.head?.finding_counts ?? {};
      (["high", "medium", "low", "info"] as const).forEach((k) => (a[k] += c[k] ?? 0));
      return a;
    },
    { high: 0, medium: 0, low: 0, info: 0 },
  );
  const team = rowsOf(inputs.data?.items.find((i) => i.key === "engagement.team")?.value ?? null);
  const loading = !stageStatus.data || !r || !mapping.data;
  let doneIdx = 0;

  return (
    <div className="mx-auto flex max-w-[1200px] flex-col gap-6 px-4 py-6 md:px-8">
      {/* Audit journey */}
      <section
        className="ledger-paper overflow-hidden rounded-panel border border-rule"
        aria-labelledby="journey-title"
      >
        <div className="flex items-baseline justify-between gap-3 px-6 pt-5">
          <h2 id="journey-title" className="font-doc text-section font-semibold text-ink">
            Audit journey
          </h2>
          {runs.data?.items[0] && (
            <p className="text-meta text-muted">
              Last run {formatDateTime(runs.data.items[0].finished_at ?? runs.data.items[0].queued_at)}
            </p>
          )}
        </div>
        {loading ? (
          <div className="px-6 pb-6 pt-4">
            <Skeleton className="h-20 w-full" />
          </div>
        ) : (
          <ol className="relative grid grid-cols-3 gap-y-6 px-4 pb-6 pt-6 sm:grid-cols-4 lg:grid-cols-6 xl:grid-cols-12">
            {nodes.map((n, i) => {
              const delay = n.state === "done" ? doneIdx++ * 45 : 0;
              return (
                <li key={n.key} className="relative flex flex-col items-center text-center">
                  {i < nodes.length - 1 && (
                    <span className="absolute left-1/2 top-4 hidden h-px w-full bg-rule xl:block" aria-hidden />
                  )}
                  <Link
                    to={n.to ? `/e/${id}/${n.to}` : `/e/${id}`}
                    className="group relative z-10 flex flex-col items-center gap-2 rounded-input px-1 outline-none focus-visible:ring-2 focus-visible:ring-ink-blue"
                  >
                    <span
                      className={cn(
                        "flex h-8 w-8 items-center justify-center rounded-full border bg-surface",
                        n.state === "stale"
                          ? "border-warn"
                          : n.state === "attention"
                            ? "border-danger"
                            : n.state === "running" || n.state === "progress"
                              ? "border-ink-blue"
                              : "border-rule",
                      )}
                    >
                      <StatusGlyph state={n.state} animate={animate && n.state === "done"} delay={delay} />
                    </span>
                    <span className="flex flex-col rounded-input bg-surface/90 px-1 py-0.5">
                      <span
                        className={cn(
                          "text-table font-medium leading-tight group-hover:underline",
                          n.state === "todo" ? "text-muted" : "text-ink",
                        )}
                      >
                        {n.label}
                      </span>
                      <span
                        className={cn(
                          "mt-0.5 text-meta leading-tight",
                          n.tone === "warn"
                            ? "text-warn"
                            : n.tone === "danger"
                              ? "text-danger"
                              : n.tone === "ok"
                                ? "text-ok"
                                : "text-muted",
                        )}
                      >
                        {n.status}
                      </span>
                    </span>
                  </Link>
                </li>
              );
            })}
          </ol>
        )}
      </section>

      {/* Next step */}
      {next && (
        <div className="flex flex-col justify-between gap-4 rounded-panel border border-rule border-l-4 border-l-ink-blue bg-surface px-5 py-4 sm:flex-row sm:items-center">
          <div className="min-w-0">
            <h3 className="text-lead font-medium text-ink">Next step: {next.title}</h3>
            <p className="mt-0.5 max-w-prose text-body text-muted">{next.body}</p>
          </div>
          {next.run ? (
            <Button variant="primary" disabled={locked} onClick={() => openRun(next.run)}>
              <Play /> {next.action}
            </Button>
          ) : (
            <Button onClick={() => navigate(`/e/${id}/${next.to}`)}>{next.action}</Button>
          )}
        </div>
      )}

      <div className="grid grid-cols-1 gap-6 xl:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)]">
        <div className="flex min-w-0 flex-col gap-6">
          <Panel
            title="Findings"
            actions={
              <Link
                to={`/e/${id}/findings`}
                className="inline-flex items-center gap-1 text-body text-ink-blue hover:underline"
              >
                Open workbench <ArrowUpRight className="h-3.5 w-3.5" />
              </Link>
            }
          >
            <div className="grid grid-cols-1 gap-6 sm:grid-cols-2">
              <div>
                <h3 className="mb-2 text-meta text-muted">By severity, current results</h3>
                <dl className="grid grid-cols-4 gap-2">
                  {(["high", "medium", "low", "info"] as const).map((s) => (
                    <div key={s} className="rounded-input px-1 py-0.5 hover:bg-sunk">
                      <dt className="text-meta text-muted">{enumLabel("severity", s)}</dt>
                      <dd
                        className={cn(
                          "tabular text-section font-medium",
                          s === "high" && sevTotals.high ? "text-danger" : "text-ink",
                        )}
                      >
                        <Link to={`/e/${id}/findings?severity=${s}`} className="hover:underline">
                          {formatCount(sevTotals[s])}
                        </Link>
                      </dd>
                    </div>
                  ))}
                </dl>
              </div>
              <div>
                <h3 className="mb-2 text-meta text-muted">By status</h3>
                <dl className="grid grid-cols-4 gap-2">
                  {[
                    ["open", fOpen],
                    ["investigating", fInv],
                    ["escalated", fEsc],
                    ["closed", fClosed],
                  ].map(([s, q]) => (
                    <div key={s as string} className="rounded-input px-1 py-0.5 hover:bg-sunk">
                      <dt className="truncate text-meta text-muted">{enumLabel("findingStatus", s as string)}</dt>
                      <dd className="tabular text-section font-medium text-ink">
                        <Link to={`/e/${id}/findings?status=${s}`} className="hover:underline">
                          {formatCount((q as typeof fOpen).data?.total ?? 0)}
                        </Link>
                      </dd>
                    </div>
                  ))}
                </dl>
              </div>
            </div>
          </Panel>

          <Panel
            title="Readiness"
            bodyClassName="p-0"
            description={
              r ? (r.ready_for_audit ? "Ready for audit procedures" : "Not ready for audit procedures yet") : undefined
            }
          >
            {readiness.error ? (
              <ErrorPanel error={readiness.error} className="m-4" />
            ) : !r ? (
              <Skeleton className="m-4 h-24" />
            ) : (
              <ReadinessList engagementId={id} items={r.items} latestJobId={latestJob?.id} />
            )}
          </Panel>
        </div>

        <div className="flex min-w-0 flex-col gap-6">
          <Panel
            title="Recent runs"
            bodyClassName="p-0"
            actions={
              <Link to={`/e/${id}/runs`} className="text-body text-ink-blue hover:underline">
                All runs
              </Link>
            }
          >
            {!runs.data ? (
              <Skeleton className="m-4 h-16" />
            ) : runs.data.items.length === 0 ? (
              <p className="px-4 py-4 text-body text-muted">No runs yet.</p>
            ) : (
              <ul className="divide-y divide-rule">
                {runs.data.items.map((run) => (
                  <li key={run.id}>
                    <Link
                      to={`/e/${id}/runs/${run.id}`}
                      className="flex items-center justify-between gap-3 px-4 py-2 hover:bg-sunk/60"
                    >
                      <span className="min-w-0">
                        <span className="block truncate text-body text-ink">
                          {run.stages.map((s) => s.stage_key).join(", ") || "Run"}
                        </span>
                        <span className="block text-meta text-muted">
                          <DateText value={run.queued_at} time />
                        </span>
                      </span>
                      <EnumChip table="auditRunStatus" value={run.status} />
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </Panel>
          <Panel
            title="Team"
            bodyClassName="p-0"
            actions={
              <Link to={`/e/${id}/setup/team`} className="text-body text-ink-blue hover:underline">
                Edit
              </Link>
            }
          >
            {team.length === 0 ? (
              <p className="px-4 py-4 text-body text-muted">
                No team entered. Reviews and sign-off need a preparer, reviewer and partner.
              </p>
            ) : (
              <ul className="divide-y divide-rule">
                {team.map((t, i) => (
                  <li key={i} className="flex items-center justify-between gap-3 px-4 py-2 text-body">
                    <span className="truncate text-ink">
                      {users.data?.find((u) => u.id === t.user_id)?.email ?? String(t.user_id)}
                    </span>
                    <span className="text-muted">{String(t.role ?? "").replace(/^./, (c) => c.toUpperCase())}</span>
                  </li>
                ))}
              </ul>
            )}
          </Panel>
        </div>
      </div>
    </div>
  );
}

export function ReadinessList({
  engagementId,
  items,
  latestJobId,
}: {
  engagementId: string;
  items: { key: string; status: string; blocking: boolean; message: string }[];
  latestJobId?: string;
}) {
  return (
    <ul className="divide-y divide-rule">
      {items.map((it) => {
        const to =
          it.key === "warnings_dispositioned" && latestJobId ? `data/jobs/${latestJobId}` : READINESS_LINK[it.key];
        return (
          <li key={it.key} className="flex items-start justify-between gap-3 px-4 py-2.5">
            <div className="flex min-w-0 items-start gap-2.5">
              <StatusGlyph
                state={it.status === "ok" ? "done" : it.status === "missing" && it.blocking ? "attention" : "stale"}
                className="mt-0.5"
              />
              <div className="min-w-0">
                <p className="text-body text-ink">{it.message}</p>
                {it.status !== "ok" && it.blocking && (
                  <p className="text-meta text-muted">Blocks audit procedures until fixed.</p>
                )}
              </div>
            </div>
            {it.status !== "ok" && to && (
              <Link to={`/e/${engagementId}/${to}`} className="shrink-0 text-body text-ink-blue hover:underline">
                Fix
              </Link>
            )}
          </li>
        );
      })}
    </ul>
  );
}

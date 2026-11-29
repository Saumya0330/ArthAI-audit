import * as React from "react";
import { Link, useNavigate } from "react-router-dom";
import type { ColumnDef } from "@tanstack/react-table";
import { AlertTriangle, ChevronRight, Plus } from "lucide-react";
import { Page } from "@/app/AppShell";
import { Button } from "@/components/ui/button";
import { Panel, Skeleton } from "@/components/ui/misc";
import { DataTable } from "@/components/data/DataTable";
import { DateText, EnumChip } from "@/components/data/display";
import { EmptyState, ErrorPanel } from "@/components/feedback/feedback";
import { useSession } from "@/features/auth/session";
import type { Dashboard, EngagementListItem } from "@/api/types";
import { emailName, formatCount, formatDateTime, formatFy, humanize } from "@/lib/format";
import { ENUMS, enumLabel } from "@/lib/enums";
import { cn } from "@/lib/utils";
import { useDashboard, useEngagementList } from "../api";

const ATTENTION_LINK: Record<string, string> = {
  READINESS_BLOCKED: "setup/readiness",
  SNAPSHOT_WARNINGS_OPEN: "data",
  STAGES_STALE: "",
  MAPPING_DRAFT_PENDING: "mapping",
  REVIEW_NOTES_OPEN: "review/notes",
};
const ATTENTION_LABEL: Record<string, string> = {
  READINESS_BLOCKED: "Setup incomplete",
  SNAPSHOT_WARNINGS_OPEN: "Data warnings open",
  STAGES_STALE: "Results out of date",
  MAPPING_DRAFT_PENDING: "Mapping awaiting approval",
  REVIEW_NOTES_OPEN: "Review notes open",
};

function greeting(): string {
  const h = new Date().getHours();
  return h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening";
}

const SEVERITY_ORDER = ["high", "medium", "low", "info"] as const;

function FindingsBySeverity({ data }: { data: Dashboard["open_findings_by_severity"] }) {
  return (
    <dl className="grid grid-cols-4 divide-x divide-rule">
      {SEVERITY_ORDER.map((s) => (
        <div key={s} className="flex flex-col gap-1 px-3 first:pl-0">
          <dt className="text-meta text-muted">{enumLabel("severity", s)}</dt>
          <dd
            className={cn("tabular text-section font-medium", s === "high" && data[s] > 0 ? "text-danger" : "text-ink")}
          >
            <Link to="/engagements" className="hover:underline">
              {formatCount(data[s] ?? 0)}
            </Link>
          </dd>
        </div>
      ))}
    </dl>
  );
}

function StatusBar({ byStatus }: { byStatus: Record<string, number> }) {
  const order = Object.keys(ENUMS.engagementStatus);
  const entries = order.map((k) => [k, byStatus[k] ?? 0] as const).filter(([, n]) => n > 0);
  const extra = Object.entries(byStatus).filter(([k]) => !order.includes(k));
  const all = [...entries, ...extra];
  const total = all.reduce((a, [, n]) => a + n, 0);
  if (!total) return <p className="text-body text-muted">No engagements yet.</p>;
  const shade: Record<string, string> = {
    active: "bg-info/60",
    in_audit: "bg-ink-blue",
    under_review: "bg-warn",
    signed_off: "bg-ok",
    archived: "bg-rule",
  };
  return (
    <div className="flex flex-col gap-3">
      <div
        className="flex h-2.5 w-full gap-0.5 overflow-hidden rounded-full"
        role="img"
        aria-label="Engagements by status"
      >
        {all.map(([k, n]) => (
          <div key={k} className={cn("h-full", shade[k] ?? "bg-muted")} style={{ width: `${(n / total) * 100}%` }} />
        ))}
      </div>
      <ul className="grid grid-cols-2 gap-x-4 gap-y-1">
        {all.map(([k, n]) => (
          <li key={k} className="flex items-center justify-between gap-2 text-body">
            <span className="flex items-center gap-1.5 text-muted">
              <span className={cn("h-2 w-2 rounded-full", shade[k] ?? "bg-muted")} />
              {enumLabel("engagementStatus", k)}
            </span>
            <span className="tabular text-ink">{formatCount(n)}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

export default function HomePage() {
  const session = useSession();
  const navigate = useNavigate();
  const dash = useDashboard();
  const recent = useEngagementList({ limit: 8 });

  const columns = React.useMemo<ColumnDef<EngagementListItem, unknown>[]>(
    () => [
      {
        header: "Client",
        id: "client",
        meta: { fixed: true },
        cell: ({ row }) => (
          <div className="min-w-0 py-1">
            <div className="truncate font-medium">{row.original.client_name}</div>
            <div className="ids text-meta text-muted">{row.original.client_pan}</div>
          </div>
        ),
      },
      {
        header: "Year",
        id: "fy",
        cell: ({ row }) => <span className="tabular whitespace-nowrap">{formatFy(row.original.fy_label)}</span>,
      },
      {
        header: "Status",
        id: "status",
        cell: ({ row }) => <EnumChip table="engagementStatus" value={row.original.status} />,
      },
      {
        header: "Tally data",
        id: "snap",
        cell: ({ row }) =>
          row.original.active_snapshot ? (
            <EnumChip table="snapshotStatus" value={row.original.active_snapshot.status} />
          ) : (
            <span className="text-meta text-muted">Not loaded</span>
          ),
      },
      {
        header: "Updated",
        id: "updated",
        meta: { align: "right" },
        cell: ({ row }) => <DateText value={row.original.updated_at} />,
      },
    ],
    [],
  );

  const d = dash.data;
  const noClients = d && d.counts.clients === 0;

  return (
    <Page wide>
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-greeting font-medium tracking-tight text-ink">
            {greeting()}, {emailName(session?.email)}
          </h1>
          <p className="mt-1 text-lead text-muted">{session?.firmName}</p>
        </div>
        <Button variant="primary" size="lg" onClick={() => navigate("/engagements/new")}>
          <Plus /> New engagement
        </Button>
      </div>

      {dash.error ? <ErrorPanel error={dash.error} onRetry={() => void dash.refetch()} /> : null}

      {noClients ? (
        <EmptyState
          title="Start by adding your first client"
          body="Enter the client's PAN and the financial year. ArthAI then walks you through GST registrations, the engagement team and loading Tally data."
          action={
            <Button variant="primary" onClick={() => navigate("/engagements/new")}>
              <Plus /> New engagement
            </Button>
          }
        />
      ) : (
        <div className="grid grid-cols-1 gap-6 xl:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)]">
          <div className="flex min-w-0 flex-col gap-6">
            <Panel
              title="Needs attention"
              bodyClassName="p-0"
              description={d ? `${d.attention.length} item${d.attention.length === 1 ? "" : "s"}` : undefined}
            >
              {!d ? (
                <div className="flex flex-col gap-2 p-4">
                  <Skeleton className="h-5 w-3/4" />
                  <Skeleton className="h-5 w-2/3" />
                  <Skeleton className="h-5 w-1/2" />
                </div>
              ) : d.attention.length === 0 ? (
                <p className="px-4 py-5 text-body text-muted">Nothing needs your attention right now.</p>
              ) : (
                <ul className="divide-y divide-rule">
                  {d.attention.map((a, i) => (
                    <li key={`${a.engagement_id}-${a.reason_code}-${i}`}>
                      <Link
                        to={`/e/${a.engagement_id}/${ATTENTION_LINK[a.reason_code] ?? ""}`}
                        className="group flex items-start gap-3 px-4 py-2.5 hover:bg-sunk/60"
                      >
                        <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-warn" />
                        <div className="min-w-0 flex-1">
                          <div className="flex flex-wrap items-baseline gap-x-2">
                            <span className="font-medium text-ink">{a.client_name}</span>
                            <span className="tabular text-meta text-muted">{formatFy(a.fy_label)}</span>
                          </div>
                          <p className="text-body text-muted">
                            <span className="text-ink">
                              {ATTENTION_LABEL[a.reason_code] ?? humanize(a.reason_code)}.
                            </span>{" "}
                            {a.message}
                          </p>
                        </div>
                        <ChevronRight className="mt-0.5 h-4 w-4 shrink-0 text-muted group-hover:text-ink" />
                      </Link>
                    </li>
                  ))}
                </ul>
              )}
            </Panel>

            <section className="flex flex-col gap-2">
              <div className="flex items-center justify-between">
                <h2 className="text-section font-medium text-ink">Recent engagements</h2>
                <Link to="/engagements" className="text-body text-ink-blue hover:underline">
                  View all
                </Link>
              </div>
              <DataTable
                caption="Recent engagements"
                columns={columns}
                data={recent.data?.items}
                loading={recent.isLoading}
                error={recent.error}
                onRetry={() => void recent.refetch()}
                rowId={(r) => r.id}
                onRowClick={(r) => navigate(`/e/${r.id}`)}
                emptyTitle="No engagements yet"
                hideToolbar
                maxHeight="none"
              />
            </section>
          </div>

          <div className="flex min-w-0 flex-col gap-6">
            <Panel title="Open findings">
              {d ? <FindingsBySeverity data={d.open_findings_by_severity} /> : <Skeleton className="h-10 w-full" />}
            </Panel>
            <Panel
              title="Engagements by status"
              description={
                d ? `${formatCount(d.counts.clients)} active client${d.counts.clients === 1 ? "" : "s"}` : undefined
              }
            >
              {d ? <StatusBar byStatus={d.counts.engagements_by_status} /> : <Skeleton className="h-10 w-full" />}
            </Panel>
            <Panel title="Recent activity" bodyClassName="p-0">
              {!d ? (
                <div className="p-4">
                  <Skeleton className="h-16 w-full" />
                </div>
              ) : d.recent_activity.length === 0 ? (
                <p className="px-4 py-5 text-body text-muted">No activity yet.</p>
              ) : (
                <ol className="divide-y divide-rule">
                  {d.recent_activity.map((a, i) => (
                    <li key={i} className="flex items-start justify-between gap-3 px-4 py-2">
                      <div className="min-w-0">
                        <p className="text-body text-ink">
                          {humanize(a.action.replace(/\./g, " "))}
                          {a.engagement_id && (
                            <Link to={`/e/${a.engagement_id}`} className="ml-1 text-ink-blue hover:underline">
                              open
                            </Link>
                          )}
                        </p>
                        <p className="truncate text-meta text-muted">{a.actor_email ?? "System"}</p>
                      </div>
                      <span className="tabular shrink-0 text-meta text-muted">{formatDateTime(a.at)}</span>
                    </li>
                  ))}
                </ol>
              )}
            </Panel>
          </div>
        </div>
      )}
    </Page>
  );
}

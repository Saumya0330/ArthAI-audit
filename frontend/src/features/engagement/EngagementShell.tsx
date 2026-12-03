/**
 * Engagement workspace (FRONTEND_PLAN §5.3): header with client, PAN, FY/AY, status, lock,
 * snapshot and "Run procedures"; the phase rail (red margin rule) with per-item status; the
 * engagement's routes; URL-addressable overlays (?voucher=, ?finding=); `g`-letter shortcuts.
 */
import * as React from "react";
import { Link, NavLink, Route, Routes, useLocation, useNavigate, useParams } from "react-router-dom";
import { Lock, Menu, Play, Settings2, History, X } from "lucide-react";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Tooltip } from "@/components/ui/overlay";
import { Skeleton } from "@/components/ui/misc";
import { Chip, EnumChip, Identifier, StatusGlyph } from "@/components/data/display";
import { LockedBanner, PageError } from "@/components/feedback/feedback";
import { enumLabel } from "@/lib/enums";
import { formatAy, formatFy } from "@/lib/format";
import { useKeySequence } from "@/lib/hooks";
import { NotFoundPage } from "@/app/router";
import { useClient } from "@/features/clients/api";
import { useSnapshots } from "@/features/data/api";
import { useMappingSummary } from "@/features/mapping/api";
import { useReview } from "@/features/review/api";
import { useExports } from "@/features/exports/api";
import { useAiSettings } from "@/features/settings/api";
import { AskWidget } from "@/features/assistant/AskWidget";
import { useStageStatus } from "@/features/runs/api";
import { RunDialog } from "@/features/runs/RunDialog";
import { VoucherDrawer } from "@/components/overlays/VoucherDrawer";
import { FindingDrawer } from "@/features/findings/FindingDrawer";
import { useEngagement, useInputs, useReadiness } from "./api";
import { EngagementContext, type EngagementCtx } from "./context";
import { buildRail, phaseProgress, type RailPhase } from "./rail";

const lazy = (f: () => Promise<{ default: React.ComponentType }>) => {
  const C = React.lazy(f);
  return (
    <React.Suspense fallback={<PageSkeleton />}>
      <C />
    </React.Suspense>
  );
};

function PageSkeleton() {
  return (
    <div className="flex flex-col gap-3 p-8">
      <Skeleton className="h-7 w-64" />
      <Skeleton className="h-4 w-96" />
      <Skeleton className="mt-4 h-64 w-full" />
    </div>
  );
}

const ROUTES = (
  <Routes>
    <Route index element={lazy(() => import("./pages/OverviewPage"))} />
    <Route path="setup/*" element={lazy(() => import("@/features/setup/SetupPage"))} />
    <Route path="data/*" element={lazy(() => import("@/features/data/DataRoutes"))} />
    <Route path="books/*" element={lazy(() => import("@/features/books/BooksRoutes"))} />
    <Route path="mapping/*" element={lazy(() => import("@/features/mapping/MappingRoutes"))} />
    <Route path="procedures/*" element={lazy(() => import("@/features/procedures/ProceduresRoutes"))} />
    <Route path="findings" element={lazy(() => import("@/features/findings/FindingsPage"))} />
    <Route path="statements/*" element={lazy(() => import("@/features/statements/StatementsRoutes"))} />
    <Route path="tax/gst/*" element={lazy(() => import("@/features/gst/GstRoutes"))} />
    <Route path="tax/tds/*" element={lazy(() => import("@/features/tds/TdsRoutes"))} />
    <Route path="tax/form3cd/*" element={lazy(() => import("@/features/form3cd/Form3cdRoutes"))} />
    <Route path="review/*" element={lazy(() => import("@/features/review/ReviewRoutes"))} />
    <Route path="exports" element={lazy(() => import("@/features/exports/ExportsPage"))} />
    <Route path="runs/*" element={lazy(() => import("@/features/runs/RunsRoutes"))} />
    <Route path="inputs" element={lazy(() => import("@/features/inputs/InputsPage"))} />
    <Route path="assistant/*" element={lazy(() => import("@/features/assistant/AssistantRoutes"))} />
    <Route path="*" element={<NotFoundPage />} />
  </Routes>
);

function Rail({
  phases,
  base,
  collapsed,
  onNavigate,
  rulePack,
}: {
  phases: RailPhase[];
  base: string;
  collapsed?: boolean;
  onNavigate?: () => void;
  rulePack: string;
}) {
  const location = useLocation();
  const isActive = (to: string) => {
    const full = to ? `${base}/${to}` : base;
    return to
      ? location.pathname === full || location.pathname.startsWith(`${full}/`)
      : location.pathname === base || location.pathname === `${base}/`;
  };
  const footer = [
    { to: "inputs", label: "Inputs", icon: Settings2 },
    { to: "runs", label: "Runs", icon: History },
  ];
  return (
    <nav aria-label="Audit program" className="flex h-full flex-col">
      <div className="min-h-0 flex-1 overflow-y-auto py-3">
        {phases.map((p) => {
          const prog = phaseProgress(p);
          return (
            <div key={p.key} className="mb-3">
              {!collapsed && (
                <div className="flex items-center justify-between px-4 pb-1 text-meta text-muted">
                  <span className="font-medium">{p.label}</span>
                  <span className="tabular">
                    {prog.done} of {prog.total}
                  </span>
                </div>
              )}
              {collapsed && <div className="mx-3 my-1 h-px bg-rule" aria-hidden />}
              <ul>
                {p.items.map((it) => {
                  const active = isActive(it.to);
                  const link = (
                    <Link
                      to={it.to ? `${base}/${it.to}` : base}
                      onClick={onNavigate}
                      aria-current={active ? "page" : undefined}
                      className={cn(
                        "group flex items-center gap-2.5 py-1.5 text-body transition-colors",
                        collapsed ? "justify-center px-2" : "px-4",
                        active ? "bg-sunk font-medium text-ink" : "text-ink hover:bg-sunk/60",
                      )}
                    >
                      {collapsed ? (
                        <it.icon className={cn("h-4 w-4", active ? "text-ink" : "text-muted")} />
                      ) : (
                        <StatusGlyph state={it.state} />
                      )}
                      {!collapsed && <span className="min-w-0 flex-1 truncate">{it.label}</span>}
                      {!collapsed && it.badge ? (
                        <span
                          className="tabular rounded-input bg-danger/10 px-1.5 text-meta font-medium text-danger"
                          aria-label={`${it.badge} high or medium findings`}
                        >
                          {it.badge}
                        </span>
                      ) : null}
                    </Link>
                  );
                  return (
                    <li key={it.key}>
                      {collapsed || it.tooltip ? (
                        <Tooltip
                          content={collapsed ? `${it.label}${it.badge ? ` (${it.badge} open)` : ""}` : it.tooltip}
                          side="right"
                        >
                          {link}
                        </Tooltip>
                      ) : (
                        link
                      )}
                    </li>
                  );
                })}
              </ul>
            </div>
          );
        })}
      </div>
      <div className="border-t border-rule py-2">
        {footer.map((f) => (
          <NavLink
            key={f.to}
            to={`${base}/${f.to}`}
            onClick={onNavigate}
            className={({ isActive: a }) =>
              cn(
                "flex items-center gap-2.5 py-1.5 text-body",
                collapsed ? "justify-center px-2" : "px-4",
                a ? "bg-sunk font-medium text-ink" : "text-muted hover:text-ink",
              )
            }
          >
            <f.icon className="h-4 w-4" />
            {!collapsed && f.label}
          </NavLink>
        ))}
        {!collapsed && <p className="px-4 pt-1 text-meta text-muted">Rule pack {enumLabel("rulePack", rulePack)}</p>}
      </div>
    </nav>
  );
}

export default function EngagementShell() {
  const { engagementId = "" } = useParams();
  const navigate = useNavigate();
  const eng = useEngagement(engagementId);
  const client = useClient(eng.data?.client_id);
  const readiness = useReadiness(engagementId);
  const stageStatus = useStageStatus(engagementId);
  const snapshots = useSnapshots(engagementId);
  const mapping = useMappingSummary(engagementId);
  const review = useReview(engagementId);
  const exportsQ = useExports(engagementId);
  const inputs = useInputs(engagementId);
  const ai = useAiSettings();
  const [runOpen, setRunOpen] = React.useState(false);
  const [preselect, setPreselect] = React.useState<string[] | undefined>();
  const [mobileRail, setMobileRail] = React.useState(false);

  const base = `/e/${engagementId}`;
  const go = (p: string) => () => navigate(p ? `${base}/${p}` : base);
  useKeySequence(
    React.useMemo(
      () => ({
        "g o": go(""),
        "g b": go("books/tb"),
        "g f": go("findings"),
        "g m": go("mapping"),
        "g s": go("statements/bs"),
        "g t": go("tax/form3cd"),
        "g r": go("review"),
      }),
      // eslint-disable-next-line react-hooks/exhaustive-deps
      [base],
    ),
  );

  const activeSnapshot = snapshots.data?.find((s) => s.is_active) ?? null;
  const e = eng.data;
  const locked = e ? e.status === "signed_off" || e.status === "archived" : false;
  const aiEnabled = !!ai.data?.enabled;

  const phases = React.useMemo(
    () =>
      buildRail({
        readiness: readiness.data,
        stages: stageStatus.data?.stages,
        mapping: mapping.data,
        review: review.data,
        exports: exportsQ.data,
        teamEntered: inputs.data?.items.find((i) => i.key === "engagement.team")?.source === "entered",
        engagementStatus: e?.status ?? "active",
        hasSnapshot: !!activeSnapshot,
        aiEnabled,
      }),
    [
      readiness.data,
      stageStatus.data,
      mapping.data,
      review.data,
      exportsQ.data,
      inputs.data,
      e?.status,
      activeSnapshot,
      aiEnabled,
    ],
  );

  const ctx = React.useMemo<EngagementCtx | null>(
    () =>
      e
        ? {
            id: engagementId,
            engagement: e,
            client: client.data,
            locked,
            activeSnapshot,
            aiEnabled,
            openRun: (pre?: string[]) => {
              setPreselect(pre);
              setRunOpen(true);
            },
          }
        : null,
    [e, client.data, locked, activeSnapshot, aiEnabled, engagementId],
  );

  if (eng.error) return <PageError error={eng.error} onRetry={() => void eng.refetch()} />;
  if (!ctx || !e)
    return (
      <div className="flex w-full">
        <div className="hidden w-[264px] border-r border-rule bg-surface md:block" />
        <PageSkeleton />
      </div>
    );

  const c = client.data;
  return (
    <EngagementContext.Provider value={ctx}>
      <div className="flex min-h-0 w-full">
        {/* full rail ≥1280, icon rail 768–1279, sheet below 768 */}
        <aside className="margin-rule hidden w-[264px] shrink-0 border-r border-rule bg-surface xl:block">
          <Rail phases={phases} base={base} rulePack={e.rule_pack} />
        </aside>
        <aside className="margin-rule hidden w-14 shrink-0 border-r border-rule bg-surface md:block xl:hidden">
          <Rail phases={phases} base={base} collapsed rulePack={e.rule_pack} />
        </aside>
        {mobileRail && (
          <div className="fixed inset-0 z-40 bg-ink/30 md:hidden" onClick={() => setMobileRail(false)}>
            <aside
              className="margin-rule absolute inset-x-0 top-0 max-h-[80vh] overflow-y-auto border-b border-rule bg-surface shadow-overlay"
              onClick={(ev) => ev.stopPropagation()}
            >
              <div className="flex items-center justify-between border-b border-rule py-2 pl-5 pr-3">
                <span className="font-medium text-ink">Audit program</span>
                <Button size="icon-sm" variant="subtle" aria-label="Close" onClick={() => setMobileRail(false)}>
                  <X />
                </Button>
              </div>
              <Rail phases={phases} base={base} onNavigate={() => setMobileRail(false)} rulePack={e.rule_pack} />
            </aside>
          </div>
        )}

        <div className="flex min-w-0 flex-1 flex-col">
          <header className="flex flex-wrap items-center justify-between gap-3 border-b border-rule bg-surface px-4 py-3 md:px-6">
            <div className="flex min-w-0 items-center gap-3">
              <Button
                size="icon"
                variant="subtle"
                className="md:hidden"
                aria-label="Open audit program"
                onClick={() => setMobileRail(true)}
              >
                <Menu />
              </Button>
              <div className="min-w-0">
                <div className="flex items-center gap-2">
                  {c ? (
                    <Link
                      to={`/clients/${c.id}`}
                      className="truncate font-doc text-[22px] font-semibold leading-tight tracking-tight text-ink hover:underline"
                    >
                      {c.name}
                    </Link>
                  ) : (
                    <Skeleton className="h-6 w-56" />
                  )}
                  {locked && (
                    <Tooltip content="Signed off: read only">
                      <Lock className="h-4 w-4 shrink-0 text-muted" aria-label="Locked" />
                    </Tooltip>
                  )}
                </div>
                <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-meta text-muted">
                  {c?.pan && <Identifier value={c.pan} label="PAN" />}
                  <span className="tabular">{formatFy(e.fy_label)}</span>
                  <span className="tabular">{formatAy(e.assessment_year)}</span>
                  <EnumChip table="engagementStatus" value={e.status} />
                  {activeSnapshot ? (
                    <Chip tone="ok" title="Tally data in use">
                      Snapshot #{activeSnapshot.snapshot_no}
                    </Chip>
                  ) : (
                    <Chip>No Tally data</Chip>
                  )}
                </div>
              </div>
            </div>
            <Tooltip content={locked ? "Engagement is signed off" : undefined}>
              <span>
                <Button variant="primary" disabled={locked} onClick={() => ctx.openRun()}>
                  <Play /> Run procedures
                </Button>
              </span>
            </Tooltip>
          </header>
          {locked && (
            <div className="border-b border-rule px-4 py-2 md:px-6">
              <LockedBanner status={e.status} />
            </div>
          )}
          <main className="min-h-0 flex-1 overflow-y-auto">{ROUTES}</main>
        </div>
      </div>
      <RunDialog
        open={runOpen}
        onOpenChange={setRunOpen}
        engagementId={engagementId}
        preselect={preselect}
        clientName={c?.name ?? "Audit run"}
      />
      <VoucherDrawer engagementId={engagementId} />
      <FindingDrawer engagementId={engagementId} locked={locked} />
      <AskWidget />
    </EngagementContext.Provider>
  );
}

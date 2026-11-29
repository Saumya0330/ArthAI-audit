/**
 * "Run procedures" dialog (FRONTEND_PLAN §6.3): stages from GET /stages grouped by module, each
 * with its status and dependencies; include-dependencies on by default; 409 → FixList.
 */
import * as React from "react";
import { toast } from "sonner";
import { ApiError } from "@/api/errors";
import { Button } from "@/components/ui/button";
import { Checkbox, Switch } from "@/components/ui/form-controls";
import { Dialog, DialogContent, DialogFooter } from "@/components/ui/overlay";
import { Skeleton } from "@/components/ui/misc";
import { Chip, StatusGlyph } from "@/components/data/display";
import { FixList } from "@/components/feedback/feedback";
import { enumLabel } from "@/lib/enums";
import { formatDateTime } from "@/lib/format";
import { HIDDEN_STAGES, orderStages, stageState, withDependencies } from "@/lib/stages";
import { useStages, useStageStatus, useStartRun } from "./api";
import { trackRun } from "./runStore";

export function RunDialog({
  open,
  onOpenChange,
  engagementId,
  preselect,
  clientName,
}: {
  open: boolean;
  onOpenChange: (o: boolean) => void;
  engagementId: string;
  preselect?: string[];
  clientName: string;
}) {
  const stages = useStages();
  const status = useStageStatus(engagementId);
  const start = useStartRun(engagementId);
  const [selected, setSelected] = React.useState<Set<string>>(new Set());
  const [includeDeps, setIncludeDeps] = React.useState(true);
  const [gateError, setGateError] = React.useState<ApiError | null>(null);

  const visible = React.useMemo(
    () => orderStages((stages.data ?? []).filter((s) => !HIDDEN_STAGES.has(s.key))),
    [stages.data],
  );
  const st = (k: string) => status.data?.stages.find((s) => s.stage_key === k);

  React.useEffect(() => {
    if (!open) return;
    setGateError(null);
    if (preselect?.length) setSelected(new Set(preselect));
    else {
      // default: everything stale or not yet run
      const pick = visible.filter((s) => {
        const x = st(s.key);
        return !x?.head || x.stale;
      });
      setSelected(new Set(pick.map((s) => s.key)));
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, preselect?.join(","), visible.length, status.dataUpdatedAt]);

  const planned = includeDeps ? withDependencies([...selected], visible) : [...selected];
  const groups = React.useMemo(() => {
    const m = new Map<string, typeof visible>();
    visible.forEach((s) => m.set(s.module, [...(m.get(s.module) ?? []), s]));
    return [...m.entries()].sort(([a], [b]) => Number(a.replace(/\D/g, "")) - Number(b.replace(/\D/g, "")));
  }, [visible]);
  const title = (k: string) => visible.find((s) => s.key === k)?.title ?? k;

  const run = () => {
    setGateError(null);
    start.mutate(
      { stages: [...selected], include_dependencies: includeDeps },
      {
        onSuccess: (r) => {
          toast.success("Run started", { description: `${r.stages_planned?.length ?? selected.size} step(s) queued` });
          trackRun({ runId: r.audit_run_id, engagementId, label: clientName, startedAt: new Date().toISOString() });
          onOpenChange(false);
        },
        onError: (e) => {
          if (e instanceof ApiError) setGateError(e);
        },
      },
    );
  };

  const toggle = (k: string, v: boolean) =>
    setSelected((prev) => {
      const n = new Set(prev);
      if (v) n.add(k);
      else n.delete(k);
      return n;
    });

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        title="Run procedures"
        description="Each run uses the active Tally data, the approved mapping and the current inputs, and is kept as a pinned record."
        size="lg"
      >
        {gateError && (
          <FixList
            error={gateError}
            engagementId={engagementId}
            className="mb-4"
            onNavigate={() => onOpenChange(false)}
          />
        )}
        {!stages.data || !status.data ? (
          <div className="flex flex-col gap-2">
            {Array.from({ length: 6 }).map((_, i) => (
              <Skeleton key={i} className="h-8 w-full" />
            ))}
          </div>
        ) : (
          <div className="flex flex-col gap-4">
            {groups.map(([module, list]) => (
              <section key={module}>
                <h3 className="mb-1 text-meta font-medium text-muted">{module}</h3>
                <ul className="divide-y divide-rule rounded-panel border border-rule">
                  {list.map((s) => {
                    const x = st(s.key);
                    const state = stageState(x);
                    const isDep = includeDeps && !selected.has(s.key) && planned.includes(s.key);
                    return (
                      <li key={s.key} className="flex items-start gap-3 px-3 py-2">
                        <Checkbox
                          id={`run-${s.key}`}
                          checked={selected.has(s.key) || isDep}
                          disabled={isDep}
                          onCheckedChange={(v) => toggle(s.key, v === true)}
                          className="mt-0.5"
                        />
                        <label htmlFor={`run-${s.key}`} className="min-w-0 flex-1 cursor-pointer">
                          <span className="flex flex-wrap items-center gap-2">
                            <span className="text-body text-ink">{s.title}</span>
                            {isDep && <Chip icon={false}>Dependency</Chip>}
                          </span>
                          {s.depends_on.length > 0 && (
                            <span className="block text-meta text-muted">
                              Needs {s.depends_on.map(title).join(", ")}
                            </span>
                          )}
                        </label>
                        <span className="flex shrink-0 items-center gap-1.5 text-meta text-muted">
                          <StatusGlyph state={state} className="h-3.5 w-3.5" />
                          {state === "done"
                            ? `Current, run ${formatDateTime(x?.head?.finished_at)}`
                            : state === "stale"
                              ? (x?.stale_reasons ?? []).map((r) => enumLabel("staleReason", r)).join(", ") ||
                                "Needs re-run"
                              : state === "running"
                                ? "Running"
                                : "Not run"}
                        </span>
                      </li>
                    );
                  })}
                </ul>
              </section>
            ))}
          </div>
        )}
        <DialogFooter className="justify-between">
          <label className="flex items-center gap-2 text-body text-ink">
            <Switch checked={includeDeps} onCheckedChange={setIncludeDeps} /> Include dependencies
          </label>
          <div className="flex items-center gap-2">
            <span className="tabular text-meta text-muted">{planned.length} step(s)</span>
            <Button variant="ghost" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button variant="primary" onClick={run} disabled={selected.size === 0} loading={start.isPending}>
              Run procedures
            </Button>
          </div>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

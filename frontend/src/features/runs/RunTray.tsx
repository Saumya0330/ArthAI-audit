import * as React from "react";
import { Link } from "react-router-dom";
import { X } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Progress } from "@/components/ui/misc";
import { EnumChip, StatusGlyph } from "@/components/data/display";
import { TERMINAL_RUN, useCancelRun, useInvalidateAfterRun, useRun, useStages } from "./api";
import { dismissRun, markNotified, useTrackedRuns, type TrackedRun } from "./runStore";

function TrayItem({ run }: { run: TrackedRun }) {
  const q = useRun(run.runId);
  const stages = useStages();
  const cancel = useCancelRun();
  const invalidate = useInvalidateAfterRun();
  const notified = React.useRef(false);
  const r = q.data;
  const done = r ? r.stages.filter((s) => ["completed", "failed", "skipped"].includes(s.status)).length : 0;
  const total = r?.stages.length ?? 0;
  const terminal = r ? TERMINAL_RUN.has(r.status) : false;

  React.useEffect(() => {
    if (!r || !terminal || notified.current || run.notified) return;
    notified.current = true;
    markNotified(run.runId);
    invalidate(run.engagementId);
    if (r.status === "completed") toast.success("Run finished", { description: run.label });
    else if (r.status === "cancelled") toast("Run cancelled", { description: run.label });
    else toast.error(`Run ${r.status}`, { description: "Open the run to see which step failed." });
  }, [r, terminal, invalidate, run]);

  const title = (key: string) => stages.data?.find((s) => s.key === key)?.title ?? key;

  return (
    <li className="flex flex-col gap-2 border-b border-rule px-4 py-3 last:border-0">
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <Link
            to={`/e/${run.engagementId}/runs/${run.runId}`}
            className="block truncate font-medium text-ink hover:underline"
          >
            {run.label}
          </Link>
          <p className="tabular text-meta text-muted">{total ? `${done} of ${total} steps` : "Starting…"}</p>
        </div>
        <div className="flex items-center gap-1">
          {r && <EnumChip table="auditRunStatus" value={r.status} />}
          {terminal && (
            <button
              className="rounded-input p-1 text-muted hover:bg-sunk hover:text-ink"
              aria-label="Dismiss"
              onClick={() => dismissRun(run.runId)}
            >
              <X className="h-3.5 w-3.5" />
            </button>
          )}
        </div>
      </div>
      {!terminal && <Progress value={total ? (done / total) * 100 : 5} label="Run progress" />}
      {r && !terminal && r.stages.length > 0 && (
        <ul className="flex flex-col gap-1">
          {r.stages.map((s) => (
            <li key={s.stage_key} className="flex items-center gap-2 text-meta text-ink">
              <StatusGlyph
                className="h-3.5 w-3.5"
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
              <span className="truncate">{title(s.stage_key)}</span>
            </li>
          ))}
        </ul>
      )}
      {!terminal && r && (
        <div>
          <Button
            size="sm"
            variant="subtle"
            loading={cancel.isPending}
            disabled={r.cancel_requested}
            onClick={() => cancel.mutate(r.id)}
          >
            {r.cancel_requested ? "Cancelling…" : "Cancel run"}
          </Button>
        </div>
      )}
    </li>
  );
}

export function RunTray() {
  const runs = useTrackedRuns();
  if (!runs.length) return null;
  return (
    <aside
      aria-label="Audit runs"
      className="fixed bottom-4 right-4 z-30 w-80 overflow-hidden rounded-panel border border-rule bg-surface shadow-overlay"
    >
      <ul className="max-h-[50vh] overflow-y-auto">
        {runs.map((r) => (
          <TrayItem key={r.runId} run={r} />
        ))}
      </ul>
    </aside>
  );
}

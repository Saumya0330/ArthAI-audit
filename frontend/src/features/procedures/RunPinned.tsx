/**
 * Frame for run-pinned pages (FRONTEND_PLAN §8.10): reads the stage head, shows the run time and
 * a stale banner, or an empty state that opens the run dialog preselected.
 */
import * as React from "react";
import { Link } from "react-router-dom";
import { Play } from "lucide-react";
import { useQuery, type QueryKey } from "@tanstack/react-query";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/misc";
import { EmptyState, ErrorPanel, StaleBanner } from "@/components/feedback/feedback";
import { formatDateTime } from "@/lib/format";
import { useEngagementCtx } from "@/features/engagement/context";
import { useStageHead } from "@/features/runs/api";

export function RunPinned({
  stageKey,
  label,
  children,
}: {
  stageKey: string;
  label: string;
  children: (runId: string) => React.ReactNode;
}) {
  const { id, openRun, locked } = useEngagementCtx();
  const head = useStageHead(id, stageKey);
  if (head.error) return <ErrorPanel error={head.error} />;
  if (!head.data) return <Skeleton className="h-64 w-full" />;
  const st = head.status;
  if (!st?.head)
    return (
      <EmptyState
        title={st?.running ? `${label} is running` : `Run ${label.toLowerCase()}`}
        body={
          st?.running
            ? "Results appear here when the run finishes."
            : "This procedure has not been run on the current data yet."
        }
        action={
          !st?.running && (
            <Button variant="primary" disabled={locked} onClick={() => openRun([stageKey])}>
              <Play /> Run {label.toLowerCase()}
            </Button>
          )
        }
      />
    );
  return (
    <div className="flex flex-col gap-4">
      <p className="text-meta text-muted">
        Results of the run finished {formatDateTime(st.head.finished_at)}.{" "}
        <Link to={`/e/${id}/runs/${st.head.audit_run_id}`} className="text-ink-blue hover:underline">
          Open the run
        </Link>
      </p>
      {st.stale && <StaleBanner reasons={st.stale_reasons} onRerun={() => openRun([stageKey])} disabled={locked} />}
      {children(st.head.audit_run_id)}
    </div>
  );
}

/** Query helper for run outputs keyed under ["run-output", runId, ...]. */
export function useRunOutput<T>(runId: string | null | undefined, key: QueryKey, fn: () => Promise<T>, enabled = true) {
  return useQuery({ queryKey: ["run-output", runId, ...key], queryFn: fn, enabled: !!runId && enabled });
}

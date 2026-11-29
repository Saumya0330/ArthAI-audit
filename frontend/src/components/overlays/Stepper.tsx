import { AuditTick } from "@/components/data/display";
import { cn } from "@/lib/utils";

/** Vertical stepper; completed steps carry the audit tick. */
export function Stepper({
  steps,
  current,
  onJump,
  maxReached,
}: {
  steps: { title: string; hint?: string }[];
  current: number;
  maxReached: number;
  onJump?: (i: number) => void;
}) {
  return (
    <ol className="flex flex-col gap-1" aria-label="Steps">
      {steps.map((s, i) => {
        const done = i < current || i < maxReached;
        const active = i === current;
        const reachable = i <= maxReached && onJump;
        return (
          <li key={s.title}>
            <button
              type="button"
              disabled={!reachable}
              onClick={() => reachable && onJump?.(i)}
              aria-current={active ? "step" : undefined}
              className={cn(
                "flex w-full items-start gap-3 rounded-input px-2 py-2 text-left transition-colors",
                active ? "bg-sunk" : reachable ? "hover:bg-sunk/60" : "cursor-default",
              )}
            >
              <span
                className={cn(
                  "mt-px flex h-5 w-5 shrink-0 items-center justify-center rounded-full border text-meta tabular",
                  active ? "border-ink bg-ink text-paper" : done ? "border-transparent" : "border-rule text-muted",
                )}
              >
                {done && !active ? <AuditTick className="h-4 w-4" /> : i + 1}
              </span>
              <span className="min-w-0">
                <span className={cn("block text-body", active ? "font-medium text-ink" : "text-ink")}>{s.title}</span>
                {s.hint && <span className="block text-meta text-muted">{s.hint}</span>}
              </span>
            </button>
          </li>
        );
      })}
    </ol>
  );
}

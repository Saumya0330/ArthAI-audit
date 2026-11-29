import * as React from "react";
import * as ProgressPrimitive from "@radix-ui/react-progress";
import { cn } from "@/lib/utils";

export function Skeleton({ className }: { className?: string }) {
  return <div className={cn("animate-pulse rounded-input bg-sunk", className)} aria-hidden />;
}

export function Progress({ value, className, label }: { value: number; className?: string; label?: string }) {
  const v = Math.max(0, Math.min(100, value));
  return (
    <ProgressPrimitive.Root
      value={v}
      aria-label={label}
      className={cn("relative h-1.5 w-full overflow-hidden rounded-full bg-sunk", className)}
    >
      <ProgressPrimitive.Indicator
        className="h-full bg-ink-blue transition-[width] duration-300"
        style={{ width: `${v}%` }}
      />
    </ProgressPrimitive.Root>
  );
}

export function Separator({ className, vertical }: { className?: string; vertical?: boolean }) {
  return <div role="separator" className={cn(vertical ? "h-5 w-px" : "h-px w-full", "bg-rule", className)} />;
}

/** A plain bordered panel (borders do the work; no shadows). */
export function Panel({
  title,
  actions,
  children,
  className,
  bodyClassName,
  description,
}: {
  title?: React.ReactNode;
  actions?: React.ReactNode;
  children: React.ReactNode;
  className?: string;
  bodyClassName?: string;
  description?: React.ReactNode;
}) {
  return (
    <section className={cn("rounded-panel border border-rule bg-surface", className)}>
      {(title || actions) && (
        <header className="flex flex-wrap items-center justify-between gap-2 border-b border-rule px-4 py-2.5">
          <div className="min-w-0">
            {title && <h2 className="text-body font-medium text-ink">{title}</h2>}
            {description && <p className="text-meta text-muted">{description}</p>}
          </div>
          {actions && <div className="flex items-center gap-2">{actions}</div>}
        </header>
      )}
      <div className={cn("p-4", bodyClassName)}>{children}</div>
    </section>
  );
}

export function Kbd({ children }: { children: React.ReactNode }) {
  return <kbd className="rounded-[3px] font-ui border border-rule bg-sunk px-1 text-meta text-muted">{children}</kbd>;
}

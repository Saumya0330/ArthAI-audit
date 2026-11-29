import * as React from "react";
import { cn } from "@/lib/utils";

/** Standard page frame inside the engagement workspace. */
export function EPage({
  title,
  subtitle,
  actions,
  children,
  wide,
  className,
}: {
  title: React.ReactNode;
  subtitle?: React.ReactNode;
  actions?: React.ReactNode;
  children: React.ReactNode;
  wide?: boolean;
  className?: string;
}) {
  return (
    <div
      className={cn(
        "mx-auto flex flex-col gap-5 px-4 py-6 md:px-8",
        wide ? "max-w-[1600px]" : "max-w-[1200px]",
        className,
      )}
    >
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="min-w-0">
          <h1 className="text-title font-medium text-ink">{title}</h1>
          {subtitle && <div className="mt-0.5 max-w-prose text-body text-muted">{subtitle}</div>}
        </div>
        {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
      </div>
      {children}
    </div>
  );
}

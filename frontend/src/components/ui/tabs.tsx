import * as React from "react";
import * as TabsPrimitive from "@radix-ui/react-tabs";
import { NavLink } from "react-router-dom";
import { cn } from "@/lib/utils";

export const Tabs = TabsPrimitive.Root;
export const TabsContent = TabsPrimitive.Content;

export function TabsList({ className, ...props }: React.ComponentPropsWithoutRef<typeof TabsPrimitive.List>) {
  return <TabsPrimitive.List className={cn("flex gap-4 border-b border-rule", className)} {...props} />;
}

export function TabsTrigger({ className, ...props }: React.ComponentPropsWithoutRef<typeof TabsPrimitive.Trigger>) {
  return (
    <TabsPrimitive.Trigger
      className={cn(
        "-mb-px border-b-2 border-transparent px-0.5 pb-2 pt-1 text-body text-muted transition-colors hover:text-ink data-[state=active]:border-ink data-[state=active]:font-medium data-[state=active]:text-ink",
        className,
      )}
      {...props}
    />
  );
}

/** Route-backed tabs: each tab is a link, so tabs are bookmarkable. */
export function LinkTabs({
  tabs,
  className,
}: {
  tabs: { to: string; label: React.ReactNode; end?: boolean; count?: number | null }[];
  className?: string;
}) {
  return (
    <nav className={cn("flex gap-5 overflow-x-auto border-b border-rule", className)} aria-label="Sections">
      {tabs.map((t) => (
        <NavLink
          key={t.to}
          to={t.to}
          end={t.end}
          className={({ isActive }) =>
            cn(
              "-mb-px flex shrink-0 items-center gap-1.5 border-b-2 px-0.5 pb-2 pt-1 text-body transition-colors",
              isActive ? "border-ink font-medium text-ink" : "border-transparent text-muted hover:text-ink",
            )
          }
        >
          {t.label}
          {t.count !== undefined && t.count !== null && (
            <span className="tabular rounded-input bg-sunk px-1.5 text-meta text-muted">{t.count}</span>
          )}
        </NavLink>
      ))}
    </nav>
  );
}

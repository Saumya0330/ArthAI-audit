import * as React from "react";
import { Check, Copy, AlertTriangle, AlertOctagon, Info, Circle, Loader2, CircleDashed } from "lucide-react";
import { toast } from "sonner";
import { cn } from "@/lib/utils";
import { enumEntry, type EnumName, type Tone } from "@/lib/enums";
import { formatDate, formatDateTime, formatMoney, formatPct, type MoneyOptions } from "@/lib/format";
import { Tooltip } from "@/components/ui/overlay";

// ------------------------------------------------------------------ Money
export function Money({
  value,
  className,
  ...opts
}: { value: string | null | undefined; className?: string } & MoneyOptions) {
  const text = formatMoney(value, opts);
  const negative = text.startsWith("-") || text.startsWith("(");
  return <span className={cn("tabular whitespace-nowrap", negative && "text-danger", className)}>{text}</span>;
}

/** Table cell pair: Dr / Cr shown separately, zero as an en-dash. */
export function DrCr({ debit, credit }: { debit: string | null | undefined; credit: string | null | undefined }) {
  return (
    <>
      <td className="num px-3">{formatMoney(debit, { zero: "–" })}</td>
      <td className="num px-3">{formatMoney(credit, { zero: "–" })}</td>
    </>
  );
}

/** A net amount with a small Dr/Cr suffix. `side` from the API, or derived from the sign (Dr positive). */
export function NetAmount({
  value,
  side,
  className,
  symbol,
}: {
  value: string | null | undefined;
  side?: string | null;
  className?: string;
  symbol?: boolean;
}) {
  if (value === null || value === undefined) return <span className="text-muted">–</span>;
  const negative = value.trim().startsWith("-");
  const abs = negative ? value.trim().slice(1) : value.trim();
  const zero = /^[0.]*$/.test(abs.replace(/,/g, ""));
  const s = side ?? (zero ? "" : negative ? "Cr" : "Dr");
  return (
    <span className={cn("tabular whitespace-nowrap", className)}>
      {formatMoney(abs, { symbol })}
      {s && !zero && <span className="ml-1 text-meta text-muted">{s}</span>}
    </span>
  );
}

export function Pct({ value }: { value: string | number | null | undefined }) {
  return <span className="tabular">{formatPct(value)}</span>;
}

export function DateText({ value, time }: { value: string | null | undefined; time?: boolean }) {
  return <span className="tabular whitespace-nowrap">{time ? formatDateTime(value) : formatDate(value)}</span>;
}

// ------------------------------------------------------------------ Chips
const toneClass: Record<Tone, string> = {
  ok: "border-ok/30 bg-ok/10 text-ok",
  warn: "border-warn/40 bg-warn/10 text-ink",
  danger: "border-danger/30 bg-danger/10 text-danger",
  info: "border-info/25 bg-info/10 text-info",
  neutral: "border-rule bg-sunk text-muted",
  accent: "border-ink-blue/30 bg-ink-blue/10 text-ink-blue",
};

const toneIcon: Partial<Record<Tone, React.ComponentType<{ className?: string }>>> = {
  ok: Check,
  warn: AlertTriangle,
  danger: AlertOctagon,
  info: Info,
};

export function Chip({
  tone = "neutral",
  children,
  className,
  icon = true,
  title,
}: {
  tone?: Tone;
  children: React.ReactNode;
  className?: string;
  icon?: boolean;
  title?: string;
}) {
  const Icon = icon ? toneIcon[tone] : undefined;
  return (
    <span
      title={title}
      className={cn(
        "inline-flex h-5 items-center gap-1 whitespace-nowrap rounded-input border px-1.5 text-meta font-medium",
        toneClass[tone],
        className,
      )}
    >
      {Icon && <Icon className={cn("h-3 w-3 shrink-0", tone === "warn" && "text-warn")} />}
      {children}
    </span>
  );
}

export function EnumChip({
  table,
  value,
  className,
  icon,
}: {
  table: EnumName;
  value: string | null | undefined;
  className?: string;
  icon?: boolean;
}) {
  if (value === null || value === undefined || value === "") return <span className="text-muted">–</span>;
  const e = enumEntry(table, value);
  return (
    <Chip tone={e.tone} className={className} icon={icon}>
      {e.label}
    </Chip>
  );
}

const SEVERITY_DOT: Record<string, string> = {
  high: "bg-danger",
  medium: "bg-warn",
  low: "bg-info",
  info: "bg-rule",
};
export function SeverityBadge({ value, className }: { value: string; className?: string }) {
  const e = enumEntry("severity", value);
  return (
    <span className={cn("inline-flex items-center gap-1.5 text-table font-medium text-ink", className)}>
      <span className={cn("h-2 w-2 shrink-0 rounded-full", SEVERITY_DOT[value] ?? "bg-rule")} aria-hidden />
      {e.label}
    </span>
  );
}

// ------------------------------------------------------------------ Audit tick
/** The brand's red-ink audit tick: a pen-stroke check, used for completed/vouched/passed. */
export function AuditTick({
  className,
  label = "Complete",
  animate,
  delay = 0,
}: {
  className?: string;
  label?: string;
  animate?: boolean;
  delay?: number;
}) {
  return (
    <svg
      viewBox="0 0 20 20"
      className={cn("h-4 w-4 shrink-0 text-ledger-red", className)}
      role="img"
      aria-label={label}
    >
      <path
        d="M3.2 10.6c1.4 1 2.6 2.3 3.6 3.9.3.4.8.4 1-.1C9.6 9.9 12.6 6.3 16.9 3.4"
        fill="none"
        stroke="currentColor"
        strokeWidth="2.1"
        strokeLinecap="round"
        strokeLinejoin="round"
        style={
          animate
            ? { strokeDasharray: 24, strokeDashoffset: 24, animation: `tick-in 260ms ease-out ${delay}ms forwards` }
            : undefined
        }
      />
    </svg>
  );
}

export type StepState = "done" | "running" | "stale" | "attention" | "progress" | "todo";

/** Status glyph for rail items and journey nodes (FRONTEND_PLAN §6.2). */
export function StatusGlyph({
  state,
  className,
  animate,
  delay,
}: {
  state: StepState;
  className?: string;
  animate?: boolean;
  delay?: number;
}) {
  switch (state) {
    case "done":
      return <AuditTick className={className} animate={animate} delay={delay} />;
    case "running":
      return <Loader2 className={cn("h-4 w-4 animate-spin text-ink-blue", className)} aria-label="Running" />;
    case "stale":
      return <AlertTriangle className={cn("h-4 w-4 text-warn", className)} aria-label="Needs re-run" />;
    case "attention":
      return <AlertOctagon className={cn("h-4 w-4 text-danger", className)} aria-label="Needs attention" />;
    case "progress":
      return <CircleDashed className={cn("h-4 w-4 text-ink-blue", className)} aria-label="In progress" />;
    default:
      return <Circle className={cn("h-4 w-4 text-rule", className)} strokeWidth={2} aria-label="Not started" />;
  }
}

// ------------------------------------------------------------------ Identifiers
export function Identifier({ value, label }: { value: string | null | undefined; label?: string }) {
  if (!value) return <span className="text-muted">–</span>;
  return (
    <span className="inline-flex items-center gap-1">
      <span className="ids tabular text-table text-ink">{value.toUpperCase()}</span>
      <Tooltip content={`Copy ${label ?? "value"}`}>
        <button
          type="button"
          aria-label={`Copy ${label ?? "value"}`}
          className="rounded-input p-0.5 text-muted hover:bg-sunk hover:text-ink"
          onClick={(e) => {
            e.stopPropagation();
            void navigator.clipboard?.writeText(value.toUpperCase());
            toast.success("Copied");
          }}
        >
          <Copy className="h-3 w-3" />
        </button>
      </Tooltip>
    </span>
  );
}

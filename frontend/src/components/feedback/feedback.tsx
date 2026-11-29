import * as React from "react";
import { Link } from "react-router-dom";
import {
  AlertOctagon,
  AlertTriangle,
  Lock,
  RotateCw,
  Info,
  WifiOff,
  ShieldCheck,
  ShieldAlert,
  ShieldQuestion,
} from "lucide-react";
import { ApiError } from "@/api/errors";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { enumLabel } from "@/lib/enums";
import { gateFix, type GateFix } from "@/lib/gateFix";

export function EmptyState({
  title,
  body,
  action,
  className,
  compact,
}: {
  title: string;
  body?: React.ReactNode;
  action?: React.ReactNode;
  className?: string;
  compact?: boolean;
}) {
  return (
    <div
      className={cn(
        "flex flex-col items-start gap-2 rounded-panel border border-dashed border-rule bg-surface",
        compact ? "px-4 py-5" : "px-6 py-10",
        className,
      )}
    >
      <h3 className="text-lead font-medium text-ink">{title}</h3>
      {body && <p className="max-w-prose text-body text-muted">{body}</p>}
      {action && <div className="mt-2">{action}</div>}
    </div>
  );
}

export function ErrorPanel({
  error,
  onRetry,
  className,
  title,
}: {
  error: unknown;
  onRetry?: () => void;
  className?: string;
  title?: string;
}) {
  const err = error instanceof ApiError ? error : null;
  const message = err?.detail ?? (error instanceof Error ? error.message : "Something went wrong.");
  const offline = err?.isNetwork;
  // A 404 from a result endpoint means "nothing to show" (e.g. a run with no output), not a failure.
  if (err?.status === 404)
    return (
      <div
        role="status"
        className={cn("flex items-start gap-2 rounded-panel border border-rule bg-surface px-4 py-3", className)}
      >
        <Info className="mt-0.5 h-4 w-4 shrink-0 text-info" />
        <div className="min-w-0">
          <p className="font-medium text-ink">{title ?? "Nothing to show"}</p>
          <p className="text-body text-muted">{message}</p>
        </div>
      </div>
    );
  return (
    <div
      role="alert"
      className={cn("flex flex-col gap-2 rounded-panel border border-danger/30 bg-danger/5 px-4 py-3", className)}
    >
      <div className="flex items-start gap-2">
        {offline ? (
          <WifiOff className="mt-0.5 h-4 w-4 text-danger" />
        ) : (
          <AlertOctagon className="mt-0.5 h-4 w-4 text-danger" />
        )}
        <div className="min-w-0">
          <p className="font-medium text-ink">
            {title ?? (err?.status === 404 ? "Not found" : "This could not be loaded")}
          </p>
          <p className="text-body text-muted">{message}</p>
          {err && err.fieldErrors.length > 0 && (
            <ul className="mt-1 list-disc pl-4 text-meta text-muted">
              {err.fieldErrors.map((f, i) => (
                <li key={i}>
                  {f.field && <span className="font-medium text-ink">{f.field}: </span>}
                  {f.message}
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
      {onRetry && (
        <div>
          <Button size="sm" onClick={onRetry}>
            <RotateCw /> Try again
          </Button>
        </div>
      )}
    </div>
  );
}

/** Gate failures (409 errors[]) as a list of actionable fixes (FRONTEND_PLAN §6.4). */
export function FixList({
  error,
  engagementId,
  onAction,
  onNavigate,
  className,
}: {
  error: ApiError | { code: string; message: string }[];
  engagementId: string;
  onAction?: (fix: GateFix) => void;
  /** Called when a fix link is followed (e.g. to close the dialog showing the list). */
  onNavigate?: () => void;
  className?: string;
}) {
  const items = Array.isArray(error)
    ? error
    : error.fieldErrors.length
      ? error.fieldErrors.map((f) => ({ code: f.code, message: f.message }))
      : [{ code: error.code ?? "ERROR", message: error.detail }];
  return (
    <div className={cn("rounded-panel border border-danger/30 bg-danger/5 px-4 py-3", className)} role="alert">
      <p className="mb-2 font-medium text-ink">{Array.isArray(error) ? "Fix these first" : error.detail}</p>
      <ul className="flex flex-col gap-1.5">
        {items.map((it, i) => {
          const fix = gateFix(it.code, it.message, engagementId);
          return (
            <li key={i} className="flex flex-wrap items-start justify-between gap-2 text-body">
              <span className="flex items-start gap-2 text-ink">
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-warn" />
                {fix.message}
              </span>
              {fix.to ? (
                <Link to={fix.to} onClick={onNavigate} className="text-ink-blue hover:underline">
                  {fix.action}
                </Link>
              ) : fix.kind === "run" && onAction ? (
                <button className="text-ink-blue hover:underline" onClick={() => onAction(fix)}>
                  {fix.action}
                </button>
              ) : fix.kind === "contact" ? (
                <span className="text-meta text-muted">Contact your administrator</span>
              ) : null}
            </li>
          );
        })}
      </ul>
    </div>
  );
}

export function Banner({
  tone,
  title,
  children,
  action,
  className,
  icon: IconProp,
}: {
  tone: "info" | "warn" | "danger" | "ok" | "locked";
  title: React.ReactNode;
  children?: React.ReactNode;
  action?: React.ReactNode;
  className?: string;
  icon?: React.ComponentType<{ className?: string }>;
}) {
  const styles = {
    info: "border-info/25 bg-info/5",
    warn: "border-warn/40 bg-warn/10",
    danger: "border-danger/30 bg-danger/5",
    ok: "border-ok/30 bg-ok/5",
    locked: "border-rule bg-sunk",
  }[tone];
  const Icon =
    IconProp ?? { info: Info, warn: AlertTriangle, danger: AlertOctagon, ok: ShieldCheck, locked: Lock }[tone];
  const iconTone = { info: "text-info", warn: "text-warn", danger: "text-danger", ok: "text-ok", locked: "text-muted" }[
    tone
  ];
  return (
    <div
      className={cn(
        "flex flex-wrap items-start justify-between gap-3 rounded-panel border px-4 py-2.5",
        styles,
        className,
      )}
      role={tone === "danger" ? "alert" : "status"}
    >
      <div className="flex min-w-0 items-start gap-2">
        <Icon className={cn("mt-0.5 h-4 w-4 shrink-0", iconTone)} />
        <div className="min-w-0">
          <p className="font-medium text-ink">{title}</p>
          {children && <div className="text-body text-muted">{children}</div>}
        </div>
      </div>
      {action && <div className="shrink-0">{action}</div>}
    </div>
  );
}

export function LockedBanner({ status }: { status: string }) {
  return (
    <Banner tone="locked" title={`Engagement is ${enumLabel("engagementStatus", status).toLowerCase()}`}>
      Editing is switched off. Downloads and exports stay available.
    </Banner>
  );
}

export function StaleBanner({
  reasons,
  onRerun,
  disabled,
}: {
  reasons: string[];
  onRerun?: () => void;
  disabled?: boolean;
}) {
  return (
    <Banner
      tone="warn"
      title="These results are out of date"
      action={
        onRerun && (
          <Button size="sm" onClick={onRerun} disabled={disabled}>
            <RotateCw /> Re-run
          </Button>
        )
      }
    >
      {reasons.length
        ? reasons.map((r) => enumLabel("staleReason", r)).join(", ")
        : "Something this step depends on changed."}{" "}
      since the last run.
    </Banner>
  );
}

/** Short statutory caveat labels: "Estimate", "Lead", "Exception for review"… */
export function ReadOnlyNote({ children, className }: { children: React.ReactNode; className?: string }) {
  return (
    <span
      className={cn(
        "inline-flex items-center rounded-input border border-dashed border-muted/50 px-1.5 text-meta font-medium text-muted",
        className,
      )}
    >
      {children}
    </span>
  );
}

export function AiLabel({ className }: { className?: string }) {
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 rounded-input border border-ink-blue/30 bg-ink-blue/5 px-1.5 text-meta font-medium text-ink-blue",
        className,
      )}
    >
      AI suggestion — requires review
    </span>
  );
}

export function VerifierBadge({ status, onClick }: { status: string | null | undefined; onClick?: () => void }) {
  const s = status ?? "not_required";
  const Icon = s === "passed" ? ShieldCheck : s === "failed" ? ShieldAlert : ShieldQuestion;
  const tone = s === "passed" ? "text-ok" : s === "failed" ? "text-danger" : "text-muted";
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={!onClick}
      className={cn("inline-flex items-center gap-1 text-meta font-medium", tone, onClick && "hover:underline")}
    >
      <Icon className="h-3.5 w-3.5" />
      {enumLabel("verifierStatus", s)}
    </button>
  );
}

export function PageError({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  return (
    <div className="p-6">
      <ErrorPanel error={error} onRetry={onRetry} />
    </div>
  );
}

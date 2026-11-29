/** Financial statements (FRONTEND_PLAN §8.12): BS / P&L documents, drill, notes, tie-outs, adjustments. */
import * as React from "react";
import { Link, Navigate, Route, Routes } from "react-router-dom";
import type { ColumnDef } from "@tanstack/react-table";
import { Plus, Trash2 } from "lucide-react";
import Big from "big.js";
import { toast } from "sonner";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError } from "@/api/errors";
import { api, unwrap } from "@/api/client";
import { qk } from "@/api/queryKeys";
import type {
  AdjustmentLine,
  FsAdjustment,
  FsLine,
  FsNote,
  Json,
  JsonObject,
  LineDrill,
  Statements,
  TieOut,
} from "@/api/types";
import { Button } from "@/components/ui/button";
import { Field, Input, NativeSelect, Switch, Textarea } from "@/components/ui/form-controls";
import { Dialog, DialogContent, DialogFooter, Drawer } from "@/components/ui/overlay";
import { LinkTabs } from "@/components/ui/tabs";
import { Skeleton } from "@/components/ui/misc";
import { DataTable } from "@/components/data/DataTable";
import { AuditTick, Chip, DateText, EnumChip } from "@/components/data/display";
import { FilterSelect } from "@/components/data/filters";
import { KeyValue } from "@/components/data/KeyValue";
import { Banner, ErrorPanel } from "@/components/feedback/feedback";
import { enumOptions } from "@/lib/enums";
import { formatMoney, humanize } from "@/lib/format";
import { useOverlayParam } from "@/lib/hooks";
import { cn } from "@/lib/utils";
import { EPage } from "@/features/engagement/EPage";
import { useEngagementCtx } from "@/features/engagement/context";
import { InputsSection } from "@/features/inputs/InputsPage";
import { useMappingSummary, useMappingVersion, useTaxonomyHeads } from "@/features/mapping/api";
import { RunPinned, useRunOutput } from "@/features/procedures/RunPinned";

// ------------------------------------------------------------------ statement document
function useStatements(runId: string) {
  return useRunOutput(runId, ["m8-statements"], () =>
    unwrap<Statements>(api.GET("/api/v1/audit-runs/{run_id}/m8/statements", { params: { path: { run_id: runId } } })),
  );
}

function DrillDrawer({ runId }: { runId: string }) {
  const [code, , close] = useOverlayParam("line");
  const { id } = useEngagementCtx();
  const q = useRunOutput(
    runId,
    ["m8-drill", code],
    () =>
      unwrap<LineDrill>(
        api.GET("/api/v1/audit-runs/{run_id}/m8/lines/{line_code}/drill", {
          params: { path: { run_id: runId, line_code: code! } },
        }),
      ),
    !!code,
  );
  const d = q.data;
  return (
    <Drawer
      open={!!code}
      onOpenChange={(o) => !o && close()}
      title={d?.label ?? "Line"}
      subtitle={
        d
          ? `Current ${formatMoney(d.current)}${d.previous !== null ? `, previous ${formatMoney(d.previous)}` : ""}`
          : undefined
      }
    >
      {q.error ? (
        <ErrorPanel error={q.error} />
      ) : !d ? (
        <Skeleton className="h-40 w-full" />
      ) : d.components.length === 0 ? (
        <p className="text-body text-muted">
          A total line: it adds the lines above it{d.current ? "" : " and has no rounding difference"}.
        </p>
      ) : (
        <table className="w-full text-table">
          <caption className="sr-only">Components</caption>
          <thead className="bg-sunk text-meta text-muted">
            <tr>
              <th className="h-8 px-3 text-left font-medium">Component</th>
              <th className="px-3 text-left font-medium">Source</th>
              <th className="px-3 text-right font-medium">Amount</th>
            </tr>
          </thead>
          <tbody>
            {d.components.map((c, i) => (
              <tr key={i} className="border-t border-rule align-top">
                <td className="px-3 py-2">
                  <div className="text-ink">{c.ledger ?? c.head ?? "Rounding"}</div>
                  {c.adjustments.length > 0 && (
                    <div className="text-meta text-muted">
                      Adjustment{c.adjustments.length > 1 ? "s" : ""}{" "}
                      {c.adjustments.map((n) => (
                        <Link key={n} to={`/e/${id}/statements/adjustments`} className="text-ink-blue hover:underline">
                          #{n}{" "}
                        </Link>
                      ))}
                    </div>
                  )}
                  {c.reasons.map((r, j) => (
                    <div key={j} className="text-meta text-muted">
                      {r}
                    </div>
                  ))}
                </td>
                <td className="px-3 py-2 text-muted">{humanize(c.source)}</td>
                <td className="num px-3 py-2">{formatMoney(c.amount)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Drawer>
  );
}

function StatementDoc({ runId, which }: { runId: string; which: "balance_sheet" | "profit_and_loss" }) {
  const { client, engagement } = useEngagementCtx();
  const q = useStatements(runId);
  const [, openLine] = useOverlayParam("line");
  if (q.error) return <ErrorPanel error={q.error} />;
  if (!q.data) return <Skeleton className="h-96 w-full" />;
  const lines = q.data[which];
  const hasPrev = lines.some((l) => l.previous !== null);
  const title =
    which === "balance_sheet"
      ? `Balance sheet as at 31 March ${engagement.fy_end.slice(0, 4)}`
      : `Statement of profit and loss for the year ended 31 March ${engagement.fy_end.slice(0, 4)}`;
  return (
    <div className="flex flex-col gap-4">
      {q.data.tie_outs_ok ? (
        <p className="flex items-center gap-2 text-body text-ink">
          <AuditTick /> All tie-outs agree.
        </p>
      ) : (
        <Banner tone="danger" title="A tie-out does not agree">
          See the tie-outs tab.
        </Banner>
      )}
      <article className="mx-auto w-full max-w-[880px] rounded-panel border border-rule bg-surface px-6 py-8 font-doc md:px-12">
        <header className="mb-6 text-center">
          <p className="text-lead font-semibold text-ink">{client?.name}</p>
          <h2 className="text-section text-ink">{title}</h2>
          <p className="mt-1 text-meta text-muted">Amounts in rupees</p>
        </header>
        <table className="w-full text-[14px] leading-6">
          <caption className="sr-only">{title}</caption>
          <thead>
            <tr className="border-b border-ink/60 text-meta text-muted">
              <th className="py-1.5 text-left font-normal">Particulars</th>
              <th className="w-14 py-1.5 text-center font-normal">Note</th>
              <th className="w-40 py-1.5 text-right font-normal">Current year</th>
              {hasPrev && <th className="w-40 py-1.5 text-right font-normal">Previous year</th>}
            </tr>
          </thead>
          <tbody>
            {lines.map((l: FsLine) => {
              const isHeader = (l.current === null && l.previous === null) || (l.level === 0 && !l.is_total);
              return (
                <tr
                  key={l.line_code}
                  onClick={isHeader ? undefined : () => openLine(l.line_code)}
                  className={cn(
                    !isHeader && "cursor-pointer hover:bg-sunk/50",
                    l.is_total && "border-t border-ink/50 font-semibold",
                    l.level === 0 && l.is_total && "border-b-[3px] border-double border-b-ink/60",
                  )}
                >
                  <td
                    className={cn("py-1 text-ink", isHeader && "pt-4 font-semibold")}
                    style={{ paddingLeft: Math.max(0, l.level - 1) * 18 }}
                  >
                    {l.label}
                  </td>
                  <td className="py-1 text-center text-muted">{l.note_no ?? ""}</td>
                  <td className="num py-1 font-ui text-[13px] text-ink">
                    {!isHeader && l.current_rounded !== null
                      ? formatMoney(l.current_rounded, { parens: true, zero: "–" })
                      : ""}
                  </td>
                  {hasPrev && (
                    <td className="num py-1 font-ui text-[13px] text-ink">
                      {!isHeader && l.previous_rounded !== null
                        ? formatMoney(l.previous_rounded, { parens: true, zero: "–" })
                        : ""}
                    </td>
                  )}
                </tr>
              );
            })}
          </tbody>
        </table>
        {!hasPrev && (
          <p className="mt-4 text-meta text-muted">No prior-year figures: the engagement has no prior-year data.</p>
        )}
      </article>
      <DrillDrawer runId={runId} />
    </div>
  );
}

// ------------------------------------------------------------------ notes
function NoteTable({ content }: { content: FsNote["content"] }) {
  const cols = (content.columns ?? []) as string[];
  const rows = (content.rows ?? []) as Json[];
  if (!cols.length || !rows.length) return null;
  return (
    <table className="mt-2 w-full text-[13px]">
      <thead>
        <tr className="border-b border-ink/50 text-meta text-muted">
          {cols.map((c, i) => (
            <th key={i} className={cn("py-1 font-normal", i === 0 ? "text-left" : "text-right")}>
              {humanize(c)}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {rows.map((r, i) => {
          const cells = Array.isArray(r) ? r : cols.map((c) => (r as JsonObject)[c]);
          return (
            <tr key={i} className="border-b border-rule">
              {cells.map((v, j) => (
                <td key={j} className={cn("py-1 font-ui text-ink", j === 0 ? "text-left" : "num")}>
                  {typeof v === "string" && /^-?\d+\.\d{2}$/.test(v)
                    ? formatMoney(v, { parens: true })
                    : String(v ?? "")}
                </td>
              ))}
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

function NotesView({ runId }: { runId: string }) {
  const [suppressed, setSuppressed] = React.useState(false);
  const q = useRunOutput(runId, ["m8-notes", suppressed], () =>
    unwrap<FsNote[]>(
      api.GET("/api/v1/audit-runs/{run_id}/m8/notes", {
        params: { path: { run_id: runId }, query: { include_suppressed: suppressed } },
      }),
    ),
  );
  if (q.error) return <ErrorPanel error={q.error} />;
  return (
    <div className="flex flex-col gap-4">
      <label className="flex items-center gap-2 self-end text-body text-ink">
        <Switch checked={suppressed} onCheckedChange={setSuppressed} /> Show suppressed notes
      </label>
      {!q.data ? (
        <Skeleton className="h-96 w-full" />
      ) : (
        <article className="mx-auto flex w-full max-w-[880px] flex-col gap-8 rounded-panel border border-rule bg-surface px-6 py-8 font-doc md:px-12">
          {q.data.map((n) => {
            const c = n.content as JsonObject;
            const appropriation = c.appropriation as JsonObject | undefined;
            const unknown = c.unknown_status as Json[] | undefined;
            return (
              <section key={n.note_code} id={`note-${n.note_code}`} className={cn(n.suppressed && "opacity-60")}>
                <h3 className="text-lead font-semibold text-ink">
                  {n.note_no ? `${n.note_no}. ` : ""}
                  {n.title}
                </h3>
                {n.suppressed && <p className="font-ui text-meta text-muted">Suppressed: {n.suppression_reason}</p>}
                {n.text && (
                  <p className="mt-1 max-w-prose whitespace-pre-wrap text-[14px] leading-6 text-ink">{n.text}</p>
                )}
                <NoteTable content={n.content} />
                {appropriation && String(appropriation.mode ?? "") === "by_ratio" && (
                  <div className="mt-3">
                    <Chip tone="warn" className="font-ui">
                      Not booked in the accounts
                    </Chip>
                    {appropriation.label ? (
                      <p className="mt-1 text-[14px] text-muted">{String(appropriation.label)}</p>
                    ) : null}
                    {Array.isArray(appropriation.rows) && appropriation.rows.length > 0 && (
                      <NoteTable
                        content={{
                          columns: Object.keys(appropriation.rows[0] as JsonObject),
                          rows: appropriation.rows as JsonObject[],
                        }}
                      />
                    )}
                  </div>
                )}
                {Array.isArray(unknown) && unknown.length > 0 && (
                  <p className="mt-2 font-ui text-meta text-muted">
                    MSE status unrecorded for {unknown.length} creditor{unknown.length === 1 ? "" : "s"}; shown under
                    others.
                  </p>
                )}
              </section>
            );
          })}
        </article>
      )}
    </div>
  );
}

function TieOutsView({ runId }: { runId: string }) {
  const q = useRunOutput(runId, ["m8-tieouts"], () =>
    unwrap<TieOut[]>(api.GET("/api/v1/audit-runs/{run_id}/m8/tie-outs", { params: { path: { run_id: runId } } })),
  );
  const label: Record<string, string> = {
    BS_BALANCE: "Balance sheet balances",
    TB_TIE: "Statements tie to the trial balance",
    PROFIT_TO_CAPITAL_TIE: "Profit carried to capital",
  };
  if (q.error) return <ErrorPanel error={q.error} />;
  if (!q.data) return <Skeleton className="h-40 w-full" />;
  return (
    <ul className="flex flex-col divide-y divide-rule rounded-panel border border-rule bg-surface">
      {q.data.map((t) => (
        <li key={t.check_code} className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
          <div className="flex items-start gap-2.5">
            {t.ok ? (
              <AuditTick className="mt-0.5" />
            ) : (
              <span className="mt-1 h-2.5 w-2.5 rounded-full bg-danger" aria-hidden />
            )}
            <div>
              <p className="text-body text-ink">{label[t.check_code] ?? humanize(t.check_code)}</p>
              {t.detail !== null && t.detail !== undefined && (
                <div className="mt-1 text-meta text-muted">
                  {typeof t.detail === "object" ? (
                    <KeyValue data={t.detail as Json} className="text-meta" />
                  ) : (
                    String(t.detail)
                  )}
                </div>
              )}
            </div>
          </div>
          <dl className="flex gap-6 text-body">
            <div>
              <dt className="text-meta text-muted">Expected</dt>
              <dd className="tabular text-ink">{formatMoney(t.expected ?? null)}</dd>
            </div>
            <div>
              <dt className="text-meta text-muted">Actual</dt>
              <dd className="tabular text-ink">{formatMoney(t.actual ?? null)}</dd>
            </div>
            <div>
              <dt className="text-meta text-muted">Difference</dt>
              <dd className={cn("tabular", t.ok ? "text-ink" : "text-danger")}>
                {formatMoney(t.difference, { parens: true })}
              </dd>
            </div>
          </dl>
        </li>
      ))}
    </ul>
  );
}

// ------------------------------------------------------------------ adjustments
function useAdjustments(id: string, status?: string) {
  return useQuery({
    queryKey: qk.fsAdjustments(id, { status }),
    queryFn: () =>
      unwrap<FsAdjustment[] | { items: FsAdjustment[] }>(
        api.GET("/api/v1/engagements/{engagement_id}/fs-adjustments", {
          params: { path: { engagement_id: id }, query: { status: status || undefined } },
        }),
      ),
    select: (d) => (Array.isArray(d) ? d : d.items),
  });
}

function useAdjustmentMutations(id: string) {
  const qc = useQueryClient();
  const inv = () => {
    for (const k of [["fs-adjustments", id], qk.stageStatus(id), qk.review(id)])
      void qc.invalidateQueries({ queryKey: k });
  };
  return {
    create: useMutation({
      mutationFn: (body: Record<string, unknown>) =>
        unwrap<FsAdjustment>(
          api.POST("/api/v1/engagements/{engagement_id}/fs-adjustments", {
            params: { path: { engagement_id: id } },
            body: body as never,
          }),
        ),
      onSuccess: inv,
    }),
    patch: useMutation({
      mutationFn: ({ adjId, body }: { adjId: string; body: Record<string, unknown> }) =>
        unwrap<FsAdjustment>(
          api.PATCH("/api/v1/fs-adjustments/{adjustment_id}", {
            params: { path: { adjustment_id: adjId } },
            body: body as never,
          }),
        ),
      onSuccess: inv,
    }),
    decide: useMutation({
      mutationFn: ({ adjId, body }: { adjId: string; body: Record<string, unknown> }) =>
        unwrap<FsAdjustment>(
          api.POST("/api/v1/fs-adjustments/{adjustment_id}/decide", {
            params: { path: { adjustment_id: adjId } },
            body: body as never,
          }),
        ),
      onSuccess: inv,
    }),
  };
}

interface DraftLine {
  target: "ledger" | "head";
  ref: string;
  debit: string;
  credit: string;
}
const sumCol = (lines: DraftLine[], k: "debit" | "credit") => {
  try {
    return lines.reduce((a, l) => a.plus(new Big(l[k] || "0")), new Big(0));
  } catch {
    return null;
  }
};

function AdjustmentDialog({
  open,
  onOpenChange,
  existing,
}: {
  open: boolean;
  onOpenChange: (o: boolean) => void;
  existing: FsAdjustment | null;
}) {
  const { id } = useEngagementCtx();
  const m = useAdjustmentMutations(id);
  const mapping = useMappingSummary(id);
  const version = useMappingVersion(mapping.data?.approved?.id ?? mapping.data?.draft?.id);
  const heads = useTaxonomyHeads(version.data?.taxonomy.code, version.data?.taxonomy.version);
  const [type, setType] = React.useState("adjustment");
  const [desc, setDesc] = React.useState("");
  const [reason, setReason] = React.useState("");
  const [lines, setLines] = React.useState<DraftLine[]>([]);
  const [error, setError] = React.useState<string | null>(null);
  React.useEffect(() => {
    if (!open) return;
    setError(null);
    setType(existing?.type ?? "adjustment");
    setDesc(existing?.description ?? "");
    setReason(existing?.reason ?? "");
    setLines(
      existing?.lines.map((l: AdjustmentLine) => ({
        target: l.head_code ? "head" : "ledger",
        ref: (l.head_code ?? l.ledger_key ?? "") as string,
        debit: l.debit === "0.00" ? "" : l.debit,
        credit: l.credit === "0.00" ? "" : l.credit,
      })) ?? [
        { target: "ledger", ref: "", debit: "", credit: "" },
        { target: "ledger", ref: "", debit: "", credit: "" },
      ],
    );
  }, [open, existing]);
  const dr = sumCol(lines, "debit");
  const cr = sumCol(lines, "credit");
  const amountOk = (v: string) => !v || /^\d+(\.\d{1,2})?$/.test(v);
  const balanced = !!dr && !!cr && dr.eq(cr) && dr.gt(0);
  const valid =
    desc.trim() &&
    balanced &&
    lines.every((l) => l.ref.trim() && amountOk(l.debit) && amountOk(l.credit) && !!l.debit !== !!l.credit);
  const set = (i: number, patch: Partial<DraftLine>) =>
    setLines((p) => p.map((l, k) => (k === i ? { ...l, ...patch } : l)));
  const save = () => {
    setError(null);
    const body = {
      type,
      description: desc.trim(),
      reason: reason.trim() || null,
      lines: lines.map((l) => ({
        [l.target === "head" ? "head_code" : "ledger_key"]: l.ref.trim(),
        debit: l.debit || "0.00",
        credit: l.credit || "0.00",
      })),
    };
    const opts = {
      onSuccess: () => {
        toast.success(existing ? "Adjustment updated" : "Adjustment proposed");
        onOpenChange(false);
      },
      onError: (e: unknown) =>
        setError(e instanceof ApiError ? [e.detail, ...e.fieldErrors.map((f) => f.message)].join(" ") : String(e)),
    };
    if (existing) m.patch.mutate({ adjId: existing.id, body }, opts);
    else m.create.mutate(body, opts);
  };
  const headOptions = (heads.data?.heads ?? []).flatMap((h) => [h, ...h.sub_heads]).filter((h) => h.mappable !== false);
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        title={existing ? `Edit adjustment #${existing.adj_no}` : "Propose an adjustment"}
        description="Adjustments change the statements only when accepted. They never post to the books."
        size="xl"
      >
        <div className="flex flex-col gap-4">
          <div className="grid grid-cols-1 gap-3 md:grid-cols-[12rem_1fr]">
            <Field label="Type">
              <NativeSelect value={type} onChange={(e) => setType(e.target.value)}>
                {enumOptions("fsAdjustmentType").map((o) => (
                  <option key={o.value} value={o.value}>
                    {o.label}
                  </option>
                ))}
              </NativeSelect>
            </Field>
            <Field label="Description" required>
              <Input value={desc} onChange={(e) => setDesc(e.target.value)} />
            </Field>
          </div>
          <div className="overflow-x-auto rounded-panel border border-rule">
            <table className="w-full text-table">
              <caption className="sr-only">Adjustment lines</caption>
              <thead className="bg-sunk text-meta text-muted">
                <tr>
                  <th className="h-8 px-2 text-left font-medium">Applies to</th>
                  <th className="px-2 text-left font-medium">Ledger or head</th>
                  <th className="w-36 px-2 text-right font-medium">Dr</th>
                  <th className="w-36 px-2 text-right font-medium">Cr</th>
                  <th className="w-8" />
                </tr>
              </thead>
              <tbody>
                {lines.map((l, i) => (
                  <tr key={i} className="border-t border-rule">
                    <td className="px-2 py-1">
                      <NativeSelect
                        className="h-7 text-table"
                        value={l.target}
                        onChange={(e) => set(i, { target: e.target.value as "ledger" | "head", ref: "" })}
                      >
                        <option value="ledger">Ledger</option>
                        <option value="head">Head</option>
                      </NativeSelect>
                    </td>
                    <td className="px-2 py-1">
                      {l.target === "head" ? (
                        <NativeSelect
                          className="h-7 text-table"
                          value={l.ref}
                          onChange={(e) => set(i, { ref: e.target.value })}
                        >
                          <option value="">Choose a head</option>
                          {headOptions.map((h) => (
                            <option key={h.code} value={h.code}>
                              {h.label}
                            </option>
                          ))}
                        </NativeSelect>
                      ) : (
                        <Input
                          className="h-7 text-table"
                          placeholder="Ledger name as in Tally"
                          value={l.ref}
                          onChange={(e) => set(i, { ref: e.target.value })}
                        />
                      )}
                    </td>
                    <td className="px-2 py-1">
                      <Input
                        className="h-7 text-right tabular"
                        inputMode="decimal"
                        value={l.debit}
                        aria-invalid={!amountOk(l.debit)}
                        onChange={(e) => set(i, { debit: e.target.value, credit: e.target.value ? "" : l.credit })}
                      />
                    </td>
                    <td className="px-2 py-1">
                      <Input
                        className="h-7 text-right tabular"
                        inputMode="decimal"
                        value={l.credit}
                        aria-invalid={!amountOk(l.credit)}
                        onChange={(e) => set(i, { credit: e.target.value, debit: e.target.value ? "" : l.debit })}
                      />
                    </td>
                    <td className="px-1">
                      <Button
                        size="icon-sm"
                        variant="subtle"
                        aria-label="Remove line"
                        disabled={lines.length <= 2}
                        onClick={() => setLines((p) => p.filter((_, k) => k !== i))}
                      >
                        <Trash2 />
                      </Button>
                    </td>
                  </tr>
                ))}
              </tbody>
              <tfoot className="border-t-2 border-ink/60 font-medium">
                <tr className="h-row">
                  <td className="px-2" colSpan={2}>
                    <span className="flex items-center gap-2">
                      Total {balanced ? <AuditTick label="Balanced" /> : <Chip tone="warn">Dr and Cr must agree</Chip>}
                    </span>
                  </td>
                  <td className="num px-2">{dr ? formatMoney(dr.toFixed(2)) : "–"}</td>
                  <td className="num px-2">{cr ? formatMoney(cr.toFixed(2)) : "–"}</td>
                  <td />
                </tr>
              </tfoot>
            </table>
          </div>
          <div>
            <Button
              size="sm"
              variant="subtle"
              onClick={() => setLines((p) => [...p, { target: "ledger", ref: "", debit: "", credit: "" }])}
            >
              <Plus /> Add line
            </Button>
          </div>
          <Field label="Reason">
            <Textarea rows={2} value={reason} onChange={(e) => setReason(e.target.value)} />
          </Field>
          {error && (
            <p className="text-body text-danger" role="alert">
              {error}
            </p>
          )}
        </div>
        <DialogFooter>
          <Button variant="ghost" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button variant="primary" disabled={!valid} loading={m.create.isPending || m.patch.isPending} onClick={save}>
            {existing ? "Save adjustment" : "Propose adjustment"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function DecideDialog({ adj, onOpenChange }: { adj: FsAdjustment | null; onOpenChange: (o: boolean) => void }) {
  const { id } = useEngagementCtx();
  const { decide } = useAdjustmentMutations(id);
  const [decision, setDecision] = React.useState("accepted");
  const [note, setNote] = React.useState("");
  const [ack, setAck] = React.useState(false);
  React.useEffect(() => {
    setDecision("accepted");
    setNote("");
    setAck(false);
  }, [adj]);
  const valid = decision === "accepted" || note.trim();
  return (
    <Dialog open={!!adj} onOpenChange={onOpenChange}>
      <DialogContent title={`Decide adjustment #${adj?.adj_no ?? ""}`} description={adj?.description} size="sm">
        <div className="flex flex-col gap-4">
          <Field label="Decision">
            <NativeSelect value={decision} onChange={(e) => setDecision(e.target.value)}>
              <option value="accepted">Accept</option>
              <option value="rejected">Reject</option>
            </NativeSelect>
          </Field>
          <Field label="Note" required={decision === "rejected"}>
            <Textarea rows={3} value={note} onChange={(e) => setNote(e.target.value)} />
          </Field>
          <label className="flex items-center gap-2 text-body text-ink">
            <Switch checked={ack} onCheckedChange={setAck} /> Client acknowledged
          </label>
        </div>
        <DialogFooter>
          <Button variant="ghost" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button
            variant="primary"
            disabled={!valid}
            loading={decide.isPending}
            onClick={() =>
              adj &&
              decide.mutate(
                { adjId: adj.id, body: { decision, note: note.trim() || undefined, client_acknowledged: ack } },
                {
                  onSuccess: () => {
                    toast.success(
                      decision === "accepted"
                        ? "Adjustment accepted. Re-run statements to apply it."
                        : "Adjustment rejected",
                    );
                    onOpenChange(false);
                  },
                  onError: (e) => toast.error(e instanceof ApiError ? e.detail : "Could not save the decision"),
                },
              )
            }
          >
            Save decision
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function AdjustmentsView() {
  const { id, locked } = useEngagementCtx();
  const [status, setStatus] = React.useState("");
  const q = useAdjustments(id, status);
  const [editing, setEditing] = React.useState<FsAdjustment | null>(null);
  const [creating, setCreating] = React.useState(false);
  const [deciding, setDeciding] = React.useState<FsAdjustment | null>(null);
  const [, openFinding] = useOverlayParam("finding");
  const total = (a: FsAdjustment, k: "debit" | "credit") => {
    try {
      return a.lines.reduce((s, l) => s.plus(new Big(l[k] || "0")), new Big(0)).toFixed(2);
    } catch {
      return null;
    }
  };
  const columns = React.useMemo<ColumnDef<FsAdjustment, unknown>[]>(
    () => [
      {
        header: "No.",
        id: "no",
        cell: ({ row }) => <span className="tabular font-medium">#{row.original.adj_no}</span>,
      },
      {
        header: "Type",
        id: "type",
        cell: ({ row }) => <EnumChip table="fsAdjustmentType" value={row.original.type} icon={false} />,
      },
      {
        header: "Description",
        id: "desc",
        cell: ({ row }) => <span className="block max-w-[24rem] truncate">{row.original.description}</span>,
      },
      {
        header: "Dr",
        id: "dr",
        meta: { align: "right" },
        cell: ({ row }) => formatMoney(total(row.original, "debit")),
      },
      {
        header: "Cr",
        id: "cr",
        meta: { align: "right" },
        cell: ({ row }) => formatMoney(total(row.original, "credit")),
      },
      {
        header: "Status",
        id: "status",
        cell: ({ row }) => <EnumChip table="fsAdjustmentStatus" value={row.original.status} />,
      },
      {
        header: "Source",
        id: "src",
        cell: ({ row }) =>
          row.original.source_finding_id ? (
            <button
              className="text-ink-blue hover:underline"
              onClick={() => openFinding(row.original.source_finding_id!)}
            >
              Finding
            </button>
          ) : (
            <span className="text-muted">–</span>
          ),
      },
      {
        header: "",
        id: "act",
        meta: { fixed: true, align: "right" },
        cell: ({ row }) =>
          !locked && row.original.status === "proposed" ? (
            <span className="inline-flex gap-1">
              <Button size="sm" variant="subtle" onClick={() => setEditing(row.original)}>
                Edit
              </Button>
              <Button size="sm" onClick={() => setDeciding(row.original)}>
                Decide
              </Button>
            </span>
          ) : row.original.decided_at ? (
            <span className="text-meta text-muted">
              <DateText value={row.original.decided_at} />
            </span>
          ) : null,
      },
    ],
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [locked],
  );
  return (
    <div className="flex flex-col gap-4">
      <DataTable
        caption="Audit adjustments"
        columns={columns}
        data={q.data}
        loading={q.isLoading}
        error={q.error}
        rowId={(r) => r.id}
        emptyTitle="No adjustments"
        emptyBody="Propose reclassifications or adjustments; only accepted ones change the statements."
        toolbar={
          <FilterSelect
            label="Status"
            value={status}
            onChange={setStatus}
            options={enumOptions("fsAdjustmentStatus")}
          />
        }
        actions={
          !locked && (
            <Button size="sm" variant="primary" onClick={() => setCreating(true)}>
              <Plus /> Propose adjustment
            </Button>
          )
        }
      />
      <AdjustmentDialog open={creating} onOpenChange={setCreating} existing={null} />
      <AdjustmentDialog open={!!editing} onOpenChange={(o) => !o && setEditing(null)} existing={editing} />
      <DecideDialog adj={deciding} onOpenChange={(o) => !o && setDeciding(null)} />
    </div>
  );
}

export default function StatementsRoutes() {
  const { id } = useEngagementCtx();
  const base = `/e/${id}/statements`;
  const pinned = (node: (runId: string) => React.ReactNode) => (
    <RunPinned stageKey="m8.statements" label="Financial statements">
      {node}
    </RunPinned>
  );
  return (
    <EPage
      title="Financial statements"
      subtitle="Prepared from the approved mapping in the ICAI format for non-corporate entities. Click a line to see what it is made of."
      wide
    >
      <LinkTabs
        tabs={[
          { to: `${base}/bs`, label: "Balance sheet" },
          { to: `${base}/pl`, label: "Profit and loss" },
          { to: `${base}/notes`, label: "Notes" },
          { to: `${base}/tieouts`, label: "Tie-outs" },
          { to: `${base}/adjustments`, label: "Adjustments" },
          { to: `${base}/settings`, label: "Settings" },
        ]}
      />
      <Routes>
        <Route index element={<Navigate to={`${base}/bs`} replace />} />
        <Route
          path="bs"
          element={pinned((r) => (
            <StatementDoc runId={r} which="balance_sheet" />
          ))}
        />
        <Route
          path="pl"
          element={pinned((r) => (
            <StatementDoc runId={r} which="profit_and_loss" />
          ))}
        />
        <Route
          path="notes"
          element={pinned((r) => (
            <NotesView runId={r} />
          ))}
        />
        <Route
          path="tieouts"
          element={pinned((r) => (
            <TieOutsView runId={r} />
          ))}
        />
        <Route path="adjustments" element={<AdjustmentsView />} />
        <Route
          path="settings"
          element={
            <InputsSection
              prefixes={["fs.", "inventory.closing_stock_value"]}
              description="Entity level, rounding, current tax, appropriation and notes text used by the statements."
            />
          }
        />
      </Routes>
    </EPage>
  );
}

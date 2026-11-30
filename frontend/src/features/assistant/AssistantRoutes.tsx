/** AI assistant (FRONTEND_PLAN §8.20): suggestions inbox, Ask your books, agent runs. Only when AI is on. */
import * as React from "react";
import { Link, Navigate, Route, Routes } from "react-router-dom";
import type { ColumnDef } from "@tanstack/react-table";
import { toast } from "sonner";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError } from "@/api/errors";
import { api, unwrap } from "@/api/client";
import { backoffInterval, qk } from "@/api/queryKeys";
import type { AgentRun, AskResult, Json, JsonObject, Page, SavedQuery, Suggestion } from "@/api/types";
import { Button } from "@/components/ui/button";
import { Field, Input, Textarea } from "@/components/ui/form-controls";
import { Drawer } from "@/components/ui/overlay";
import { LinkTabs } from "@/components/ui/tabs";
import { Panel, Skeleton } from "@/components/ui/misc";
import { DataTable } from "@/components/data/DataTable";
import { DateText, EnumChip, Money } from "@/components/data/display";
import { KeyValue } from "@/components/data/KeyValue";
import { FilterSelect } from "@/components/data/filters";
import { AiLabel, Banner, EmptyState, VerifierBadge } from "@/components/feedback/feedback";
import { enumOptions } from "@/lib/enums";
import { formatCount, humanize } from "@/lib/format";
import { cn } from "@/lib/utils";
import { EPage } from "@/features/engagement/EPage";
import { useEngagementCtx } from "@/features/engagement/context";
import { useMappingSummary } from "@/features/mapping/api";
import { useFindings } from "@/features/findings/api";

function aiError(e: unknown): string {
  if (!(e instanceof ApiError)) return "Something went wrong.";
  if (e.code === "LLMDisabled" || e.status === 403) return "AI is switched off for this firm.";
  if (e.code === "LLMBudgetExceeded" || e.status === 429) return "The monthly AI budget is used up.";
  if (e.code === "LLMRefusal") return "The model declined this request.";
  if (e.status === 504) return "The AI model took too long to answer. Try again, or ask a narrower question.";
  if (e.status === 502) return "The AI answer could not be read. Try again.";
  if (e.status === 503) return `The AI service is unavailable: ${e.detail.slice(0, 200)}`;
  return e.detail;
}

// ------------------------------------------------------------------ suggestions
/** A triage suggestion holds finding ids; show them as a numbered list of the findings themselves. */
function TriageOrder({ payload }: { payload: JsonObject }) {
  const { id } = useEngagementCtx();
  const q = useFindings(id, { limit: 500 });
  const order = Array.isArray(payload.order) ? (payload.order as string[]) : [];
  const reasons = (payload.reasons ?? {}) as Record<string, string>;
  const groups = (Array.isArray(payload.groups) ? payload.groups : []) as { finding_ids: string[]; reason: string }[];
  if (!q.data) return <Skeleton className="h-24" />;
  const byId = new Map(q.data.items.map((f) => [f.id, f]));
  const titleOf = (fid: string) => byId.get(fid)?.title ?? "Finding no longer listed";
  return (
    <div className="flex flex-col gap-3">
      <p className="text-meta text-muted">
        Suggested order for reviewing the {formatCount(order.length)} open findings, most important first.
      </p>
      <ol className="flex flex-col divide-y divide-rule rounded-panel border border-rule">
        {order.map((fid, i) => {
          const f = byId.get(fid);
          return (
            <li key={fid} className="flex gap-3 px-3 py-2">
              <span className="w-6 shrink-0 text-right text-meta text-muted tabular">{i + 1}</span>
              <span className="flex min-w-0 flex-1 flex-col gap-0.5">
                <span className="flex flex-wrap items-center gap-2">
                  <Link to={`/e/${id}/findings?finding=${fid}`} className="text-body text-ink hover:underline">
                    {titleOf(fid)}
                  </Link>
                  {f && <EnumChip table="severity" value={f.severity} />}
                  {f?.amount && <Money value={f.amount} className="text-meta text-muted" />}
                </span>
                {reasons[fid] && <span className="text-meta text-muted">{reasons[fid]}</span>}
              </span>
            </li>
          );
        })}
      </ol>
      {groups.length > 0 && (
        <section>
          <h4 className="mb-1 text-body font-medium text-ink">Possible duplicates</h4>
          <ul className="flex flex-col gap-2">
            {groups.map((g, i) => (
              <li key={i} className="rounded-panel border border-rule px-3 py-2">
                <p className="text-meta text-muted">{g.reason}</p>
                <ul className="list-disc pl-5 text-body text-ink">
                  {g.finding_ids.map((fid) => (
                    <li key={fid}>{titleOf(fid)}</li>
                  ))}
                </ul>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

function useSuggestions(id: string, p: { kind?: string; status?: string; offset?: number }) {
  return useQuery({
    queryKey: qk.suggestions(id, p),
    queryFn: () =>
      unwrap<Page<Suggestion>>(
        api.GET("/api/v1/engagements/{engagement_id}/suggestions", {
          params: { path: { engagement_id: id }, query: { ...p, limit: 50 } },
        }),
      ),
    placeholderData: keepPreviousData,
  });
}

function SuggestionDetail({ s, onDone }: { s: Suggestion; onDone: () => void }) {
  const { id, locked } = useEngagementCtx();
  const qc = useQueryClient();
  const text = typeof s.payload.text === "string" ? s.payload.text : null;
  const [edit, setEdit] = React.useState(text ?? "");
  const [note, setNote] = React.useState("");
  const [showReport, setShowReport] = React.useState(false);
  React.useEffect(() => {
    setEdit(text ?? "");
    setNote("");
  }, [s.id, text]);
  const after = () => {
    for (const k of [
      ["suggestions", id],
      qk.mapping(id),
      ["mapping-version"],
      ["findings", id],
      qk.form3cd(id),
      qk.inputs(id),
      ["fs-adjustments", id],
      qk.reviewOrder(id),
    ])
      void qc.invalidateQueries({ queryKey: k });
    onDone();
  };
  const accept = useMutation({
    mutationFn: () =>
      unwrap<Suggestion>(
        api.POST("/api/v1/suggestions/{suggestion_id}/accept", {
          params: { path: { suggestion_id: s.id } },
          body: (text !== null && edit !== text ? { edits: { text: edit } } : {}) as never,
        }),
      ),
    onSuccess: () => {
      toast.success("Suggestion accepted");
      after();
    },
    onError: (e) => toast.error(aiError(e)),
  });
  const reject = useMutation({
    mutationFn: () =>
      unwrap<Suggestion>(
        api.POST("/api/v1/suggestions/{suggestion_id}/reject", {
          params: { path: { suggestion_id: s.id } },
          body: { note } as never,
        }),
      ),
    onSuccess: () => {
      toast.success("Suggestion rejected");
      after();
    },
    onError: (e) => toast.error(aiError(e)),
  });
  const pending = s.status === "pending";
  const report = s.verifier_report as JsonObject | null;
  return (
    <div className="flex flex-col gap-5">
      <div className="flex flex-wrap items-center gap-2">
        <AiLabel />
        <EnumChip table="suggestionKind" value={s.kind} icon={false} />
        <EnumChip table="suggestionStatus" value={s.status} />
        <VerifierBadge status={s.verifier_status} onClick={report ? () => setShowReport((x) => !x) : undefined} />
        {s.confidence && (
          <span className="text-meta text-muted">confidence {Math.round(Number(s.confidence) * 100)}%</span>
        )}
      </div>
      {showReport && report && (
        <Panel title="Verifier report">
          <KeyValue data={report as Json} />
        </Panel>
      )}
      {s.rationale && (
        <section>
          <h3 className="mb-1 text-body font-medium text-ink">Why</h3>
          <p className="max-w-prose whitespace-pre-wrap text-body text-ink">{s.rationale}</p>
        </section>
      )}
      <section>
        <h3 className="mb-1 text-body font-medium text-ink">Proposed change</h3>
        {text !== null && pending && !locked ? (
          <Textarea rows={6} value={edit} onChange={(e) => setEdit(e.target.value)} aria-label="Draft text" />
        ) : s.kind === "triage_rank" ? (
          <TriageOrder payload={s.payload as JsonObject} />
        ) : (
          <KeyValue data={s.payload} />
        )}
        {s.target_type && (
          <p className="mt-1 text-meta text-muted">
            Applies to {humanize(s.target_type)} {s.target_ref ?? ""}
          </p>
        )}
      </section>
      {s.cited_evidence && s.cited_evidence.length > 0 && (
        <section>
          <h3 className="mb-1 text-body font-medium text-ink">Evidence cited</h3>
          <KeyValue data={s.cited_evidence} />
        </section>
      )}
      {pending && !locked && (
        <div className="flex flex-col gap-3 border-t border-rule pt-4">
          {s.verifier_status === "failed" && (
            <Banner tone="danger" title="The check failed, so this cannot be accepted" />
          )}
          <Field label="Note (needed to reject)">
            <Textarea rows={2} value={note} onChange={(e) => setNote(e.target.value)} />
          </Field>
          <div className="flex gap-2">
            <Button
              variant="primary"
              disabled={s.verifier_status === "failed"}
              loading={accept.isPending}
              onClick={() => accept.mutate()}
            >
              Accept
            </Button>
            <Button disabled={!note.trim()} loading={reject.isPending} onClick={() => reject.mutate()}>
              Reject
            </Button>
          </div>
        </div>
      )}
      {!pending && s.decision_note && <p className="text-body text-muted">Decision note: {s.decision_note}</p>}
    </div>
  );
}

function Suggestions() {
  const { id } = useEngagementCtx();
  const [kind, setKind] = React.useState("");
  const [status, setStatus] = React.useState("pending");
  const [offset, setOffset] = React.useState(0);
  const [open, setOpen] = React.useState<Suggestion | null>(null);
  const q = useSuggestions(id, { kind: kind || undefined, status: status || undefined, offset });
  const columns = React.useMemo<ColumnDef<Suggestion, unknown>[]>(
    () => [
      {
        header: "Kind",
        id: "k",
        cell: ({ row }) => <EnumChip table="suggestionKind" value={row.original.kind} icon={false} />,
      },
      {
        header: "Suggestion",
        id: "s",
        cell: ({ row }) => {
          const p = row.original.payload;
          const label =
            row.original.kind === "triage_rank" && Array.isArray(p.order)
              ? `Review order for ${formatCount(p.order.length)} open findings`
              : String(p.title ?? p.ledger_key ?? p.text ?? row.original.target_ref ?? row.original.rationale ?? "");
          return <span className="block max-w-[32rem] truncate">{label}</span>;
        },
      },
      {
        header: "Confidence",
        id: "c",
        meta: { align: "right" },
        cell: ({ row }) => (row.original.confidence ? `${Math.round(Number(row.original.confidence) * 100)}%` : "–"),
      },
      { header: "Check", id: "v", cell: ({ row }) => <VerifierBadge status={row.original.verifier_status} /> },
      {
        header: "Status",
        id: "st",
        cell: ({ row }) => <EnumChip table="suggestionStatus" value={row.original.status} />,
      },
      { header: "Created", id: "at", cell: ({ row }) => <DateText value={row.original.created_at} time /> },
    ],
    [],
  );
  return (
    <>
      <DataTable
        caption="AI suggestions"
        columns={columns}
        data={q.data?.items}
        loading={q.isLoading}
        error={q.error}
        rowId={(r) => r.id}
        onRowClick={setOpen}
        paging={q.data ? { total: q.data.total, limit: 50, offset, onChange: setOffset } : undefined}
        emptyTitle="No suggestions"
        emptyBody="Run an agent from the Agent runs tab, or wait for one to finish."
        toolbar={
          <>
            <FilterSelect
              label="Kind"
              value={kind}
              onChange={(v) => {
                setKind(v);
                setOffset(0);
              }}
              options={enumOptions("suggestionKind")}
            />
            <FilterSelect
              label="Status"
              value={status}
              onChange={(v) => {
                setStatus(v);
                setOffset(0);
              }}
              options={enumOptions("suggestionStatus")}
            />
          </>
        }
      />
      <Drawer
        open={!!open}
        onOpenChange={(o) => !o && setOpen(null)}
        title="Suggestion"
        subtitle={open ? `${humanize(open.kind)} from ${open.task_alias ?? "an agent"}` : undefined}
      >
        {open && <SuggestionDetail s={open} onDone={() => setOpen(null)} />}
      </Drawer>
    </>
  );
}

// ------------------------------------------------------------------ ask your books
function ResultTable({ r }: { r: AskResult }) {
  if (!r.validation.valid)
    return (
      <Banner tone="warn" title="The plan was not run because it failed validation">
        <ul className="list-disc pl-5">
          {r.validation.errors.map((e, i) => (
            <li key={i}>
              {e.message} <span className="text-meta">({e.path})</span>
            </li>
          ))}
        </ul>
      </Banner>
    );
  if (r.rows.length === 0)
    return (
      <Banner tone="info" title="No rows matched">
        The plan ran on the active snapshot but nothing in the books fits it. Check the filters under What was run, for
        example a ledger name that is spelt differently in Tally, and ask again.
      </Banner>
    );
  return (
    <div className="flex flex-col gap-2">
      <div className="overflow-x-auto rounded-panel border border-rule bg-surface">
        <table className="w-full text-table">
          <caption className="sr-only">Query result</caption>
          <thead className="bg-sunk text-meta text-muted">
            <tr>
              {r.columns.map((c) => (
                <th key={c} className="h-8 whitespace-nowrap px-3 text-left font-medium">
                  {humanize(c)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {r.rows.map((row, i) => (
              <tr key={i} className="h-row border-t border-rule">
                {(Array.isArray(row) ? row : r.columns.map((c) => row[c] ?? null)).map((v, j) => (
                  <td
                    key={j}
                    className={cn(
                      "px-3",
                      typeof v === "number" || (typeof v === "string" && /^-?\d+\.\d{2}$/.test(v)) ? "num" : "text-ink",
                    )}
                  >
                    {v === null ? "–" : typeof v === "object" ? JSON.stringify(v) : String(v)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="text-meta text-muted">
        {formatCount(r.stats?.row_count ?? r.rows.length)} rows{r.truncated ? ", truncated" : ""}
        {r.stats ? ` in ${r.stats.ms} ms` : ""}.
      </p>
    </div>
  );
}

function Ask() {
  const { id } = useEngagementCtx();
  const qc = useQueryClient();
  const [question, setQuestion] = React.useState("");
  const [result, setResult] = React.useState<AskResult | null>(null);
  const [name, setName] = React.useState("");
  const ask = useMutation({
    mutationFn: (qn: string) =>
      unwrap<AskResult>(
        api.POST("/api/v1/engagements/{engagement_id}/ask", {
          params: { path: { engagement_id: id } },
          body: { question: qn } as never,
        }),
      ),
    onSuccess: setResult,
    onError: (e) => toast.error(aiError(e)),
  });
  const saved = useQuery({
    queryKey: qk.savedQueries(id),
    queryFn: () =>
      unwrap<SavedQuery[]>(
        api.GET("/api/v1/engagements/{engagement_id}/saved-queries", { params: { path: { engagement_id: id } } }),
      ),
  });
  const save = useMutation({
    mutationFn: () =>
      unwrap<unknown>(
        api.POST("/api/v1/engagements/{engagement_id}/saved-queries", {
          params: { path: { engagement_id: id } },
          body: { plan_id: result!.plan_id, name } as never,
        }),
      ),
    onSuccess: () => {
      toast.success("Saved as a report");
      setName("");
      void qc.invalidateQueries({ queryKey: qk.savedQueries(id) });
    },
    onError: (e) => toast.error(aiError(e)),
  });
  const runSaved = useMutation({
    mutationFn: (planId: string) =>
      unwrap<AskResult>(api.POST("/api/v1/saved-queries/{plan_id}/run", { params: { path: { plan_id: planId } } })),
    onSuccess: setResult,
    onError: (e) => toast.error(aiError(e)),
  });
  return (
    <div className="grid grid-cols-1 gap-6 xl:grid-cols-[minmax(0,1fr)_18rem]">
      <div className="flex min-w-0 flex-col gap-4">
        <form
          className="flex flex-col gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            if (question.trim()) ask.mutate(question.trim());
          }}
        >
          <Textarea
            rows={3}
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            placeholder="For example: cash payments above 10,000 in March, by ledger"
            aria-label="Question"
          />
          <div>
            <Button type="submit" variant="primary" loading={ask.isPending} disabled={!question.trim()}>
              Ask
            </Button>
          </div>
        </form>
        <p className="text-meta text-muted">
          The question becomes a query plan that is checked before it runs. Only the plan, never your data, is written
          by the model.
        </p>
        {result && (
          <div className="flex flex-col gap-3">
            <AiLabel className="self-start" />
            {result.explanation && (
              <Panel title="What was run">
                <p className="max-w-prose text-body text-ink">{result.explanation}</p>
              </Panel>
            )}
            <ResultTable r={result} />
            {result.validation.valid && result.plan_id && (
              <div className="flex items-end gap-2">
                <Field label="Save as report">
                  <Input
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                    placeholder="Report name"
                    className="w-64"
                  />
                </Field>
                <Button disabled={!name.trim()} loading={save.isPending} onClick={() => save.mutate()}>
                  Save
                </Button>
              </div>
            )}
          </div>
        )}
      </div>
      <Panel title="Saved reports" bodyClassName="p-0" description="Run again without calling the model.">
        {!saved.data ? (
          <Skeleton className="m-4 h-16" />
        ) : saved.data.length === 0 ? (
          <p className="px-4 py-4 text-body text-muted">Nothing saved yet.</p>
        ) : (
          <ul className="divide-y divide-rule">
            {saved.data.map((s) => (
              <li key={s.id} className="flex items-center justify-between gap-2 px-4 py-2">
                <span className="min-w-0">
                  <span className="block truncate text-body text-ink">{s.name}</span>
                  {s.question && <span className="block truncate text-meta text-muted">{s.question}</span>}
                </span>
                <Button
                  size="sm"
                  loading={runSaved.isPending && runSaved.variables === s.id}
                  onClick={() => runSaved.mutate(s.id)}
                >
                  Run
                </Button>
              </li>
            ))}
          </ul>
        )}
      </Panel>
    </div>
  );
}

// ------------------------------------------------------------------ agent runs
const AGENTS: { alias: string; title: string; body: string }[] = [
  {
    alias: "mapping_suggest",
    title: "Suggest ledger mapping",
    body: "Proposes heads, tags and party details for the draft mapping.",
  },
  {
    alias: "narration_leads",
    title: "Narration leads",
    body: "Reads voucher narrations for items worth a closer look.",
  },
  { alias: "triage", title: "Suggest a review order", body: "Ranks open findings for review." },
  { alias: "py_ledger_link", title: "Link prior-year ledgers", body: "Matches renamed ledgers to last year's names." },
];

function AgentRuns() {
  const { id, locked } = useEngagementCtx();
  const qc = useQueryClient();
  const mapping = useMappingSummary(id);
  const runs = useQuery({
    queryKey: qk.agentRuns(id),
    queryFn: () =>
      unwrap<AgentRun[]>(
        api.GET("/api/v1/engagements/{engagement_id}/agent-runs", { params: { path: { engagement_id: id } } }),
      ),
    refetchInterval: (q) =>
      q.state.data?.some((r) => r.status === "queued" || r.status === "running")
        ? backoffInterval(q.state.dataUpdateCount)
        : false,
  });
  const start = useMutation({
    mutationFn: (alias: string) =>
      unwrap<{ agent_run_id: string }>(
        api.POST("/api/v1/engagements/{engagement_id}/agents/{alias}/run", {
          params: { path: { engagement_id: id, alias } },
          body: {} as never,
        }),
      ),
    onSuccess: () => {
      toast.success("Agent started", { description: "Its suggestions arrive in the inbox for your review." });
      void qc.invalidateQueries({ queryKey: qk.agentRuns(id) });
    },
    onError: (e) => toast.error(aiError(e)),
  });
  const [notesFor, setNotesFor] = React.useState<AgentRun | null>(null);
  return (
    <div className="flex flex-col gap-5">
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-4">
        {AGENTS.map((a) => {
          const needsDraft = a.alias === "mapping_suggest" && !mapping.data?.draft;
          return (
            <div key={a.alias} className="flex flex-col gap-2 rounded-panel border border-rule bg-surface p-4">
              <h3 className="font-medium text-ink">{a.title}</h3>
              <p className="text-meta text-muted">{a.body}</p>
              {needsDraft && (
                <p className="text-meta text-warn">
                  Needs a draft mapping.{" "}
                  <Link to={`/e/${id}/mapping`} className="text-ink-blue hover:underline">
                    Open mapping
                  </Link>
                </p>
              )}
              <div className="mt-auto pt-1">
                <Button
                  size="sm"
                  disabled={locked || needsDraft}
                  loading={start.isPending && start.variables === a.alias}
                  onClick={() => start.mutate(a.alias)}
                >
                  Run
                </Button>
              </div>
            </div>
          );
        })}
      </div>
      <DataTable
        caption="Agent runs"
        columns={[
          {
            header: "Agent",
            id: "a",
            cell: ({ row }) =>
              AGENTS.find((x) => x.alias === row.original.alias)?.title ?? humanize(row.original.alias),
          },
          {
            header: "Status",
            id: "s",
            cell: ({ row }) => <EnumChip table="agentRunStatus" value={row.original.status} />,
          },
          {
            header: "Suggestions",
            id: "n",
            meta: { align: "right" },
            cell: ({ row }) => formatCount(row.original.suggestion_count),
          },
          {
            header: "Cost",
            id: "c",
            meta: { align: "right" },
            cell: ({ row }) => (row.original.cost_usd ? `$${row.original.cost_usd}` : "–"),
          },
          { header: "Started", id: "t", cell: ({ row }) => <DateText value={row.original.created_at} time /> },
          {
            header: "Error",
            id: "e",
            cell: ({ row }) => (
              <span className="block max-w-[16rem] truncate text-danger">{row.original.error ?? ""}</span>
            ),
          },
        ]}
        data={runs.data}
        loading={runs.isLoading}
        error={runs.error}
        rowId={(r) => r.id}
        onRowClick={setNotesFor}
        emptyTitle="No agent runs yet"
        hideToolbar
      />
      <Drawer
        open={!!notesFor}
        onOpenChange={(o) => !o && setNotesFor(null)}
        title="Agent run notes"
        subtitle={notesFor ? humanize(notesFor.alias) : undefined}
      >
        {notesFor &&
          (notesFor.notes.length ? (
            <ul className="list-disc pl-5 text-body text-ink">
              {notesFor.notes.map((n, i) => (
                <li key={i}>{n}</li>
              ))}
            </ul>
          ) : (
            <p className="text-body text-muted">Nothing was dropped, refused or skipped.</p>
          ))}
      </Drawer>
    </div>
  );
}

export default function AssistantRoutes() {
  const { id, aiEnabled } = useEngagementCtx();
  const base = `/e/${id}/assistant`;
  if (!aiEnabled)
    return (
      <div className="mx-auto max-w-[1200px] px-8 py-6">
        <EmptyState
          title="AI is switched off for this firm"
          body="An administrator can switch it on in the AI settings."
          action={
            <Link to="/settings/ai" className="text-ink-blue hover:underline">
              Open AI settings
            </Link>
          }
        />
      </div>
    );
  return (
    <EPage title="Assistant" subtitle="Every AI output is a suggestion. Nothing changes until you accept it." wide>
      <LinkTabs
        tabs={[
          { to: `${base}/suggestions`, label: "Suggestions" },
          { to: `${base}/ask`, label: "Ask your books" },
          { to: `${base}/runs`, label: "Agent runs" },
        ]}
      />
      <Routes>
        <Route index element={<Navigate to={`${base}/suggestions`} replace />} />
        <Route path="suggestions" element={<Suggestions />} />
        <Route path="ask" element={<Ask />} />
        <Route path="runs" element={<AgentRuns />} />
      </Routes>
    </EPage>
  );
}

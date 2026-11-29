/** Form 3CD (FRONTEND_PLAN §8.15): workspace, clause editor, report particulars. */
import * as React from "react";
import { Link, Route, Routes, useNavigate, useParams } from "react-router-dom";
import { AlertTriangle, Plus, Trash2 } from "lucide-react";
import { toast } from "sonner";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError } from "@/api/errors";
import { api, unwrap } from "@/api/client";
import { qk } from "@/api/queryKeys";
import type { Clause, ClauseEntryField, Form3cd, Json, JsonObject, ReportParticulars } from "@/api/types";
import { Button } from "@/components/ui/button";
import { Field, Input, NativeSelect, RadioGroup, RadioItem, Segmented, Textarea } from "@/components/ui/form-controls";
import { Dialog, DialogContent, DialogFooter } from "@/components/ui/overlay";
import { Panel, Progress, Skeleton } from "@/components/ui/misc";
import { Chip, DateText, EnumChip } from "@/components/data/display";
import { KeyValue } from "@/components/data/KeyValue";
import { FilterChips, SearchBox } from "@/components/data/filters";
import { Banner, EmptyState, ErrorPanel, PageError } from "@/components/feedback/feedback";
import { enumLabel } from "@/lib/enums";
import { encodeClause, formatMoney, humanize } from "@/lib/format";
import { EPage } from "@/features/engagement/EPage";
import { useEngagementCtx } from "@/features/engagement/context";
import { useFirmMembers } from "@/features/settings/api";
import { NewNoteDialog } from "@/features/review/NewNoteDialog";

const ep = (engagement_id: string) => ({ params: { path: { engagement_id } } });

function useForm3cd(id: string) {
  return useQuery({
    queryKey: qk.form3cd(id),
    queryFn: () => unwrap<Form3cd>(api.GET("/api/v1/engagements/{engagement_id}/form3cd", ep(id))),
  });
}
function useClause(id: string, clause: string) {
  return useQuery({
    queryKey: qk.clause(id, clause),
    queryFn: () =>
      unwrap<Clause>(
        api.GET("/api/v1/engagements/{engagement_id}/form3cd/clauses/{clause}", {
          params: { path: { engagement_id: id, clause } },
        }),
      ),
  });
}
function useSaveClause(id: string, clause: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { status: string; override_value?: Json; remarks?: string | null; reason?: string | null }) =>
      unwrap<Clause>(
        api.PUT("/api/v1/engagements/{engagement_id}/form3cd/clauses/{clause}", {
          params: { path: { engagement_id: id, clause } },
          body: body as never,
        }),
      ),
    onSuccess: () => {
      for (const k of [qk.form3cd(id), qk.stageStatus(id), qk.review(id)]) void qc.invalidateQueries({ queryKey: k });
    },
  });
}

const clauseNum = (c: string) => Number.parseInt(c, 10) || 0;
const isPartA = (c: string) => clauseNum(c) <= 8;

// ------------------------------------------------------------------ value renderers
function ValueView({ value }: { value: Json }) {
  if (value === null || value === undefined || value === "") return <span className="text-muted">No value</span>;
  if (typeof value === "string") return <p className="whitespace-pre-wrap text-body text-ink">{value}</p>;
  if (typeof value === "boolean") return <span>{value ? "Yes" : "No"}</span>;
  const rows = (value as JsonObject).rows;
  if (Array.isArray(rows)) {
    if (!rows.length) return <span className="text-muted">Nil</span>;
    const cols = Object.keys(rows[0] as JsonObject);
    return (
      <div className="overflow-x-auto rounded-panel border border-rule">
        <table className="w-full text-table">
          <thead className="bg-sunk text-meta text-muted">
            <tr>
              {cols.map((c) => (
                <th key={c} className="h-8 whitespace-nowrap px-3 text-left font-medium">
                  {humanize(c)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((r, i) => (
              <tr key={i} className="h-row border-t border-rule">
                {cols.map((c) => {
                  const v = (r as JsonObject)[c];
                  return (
                    <td key={c} className="px-3 text-ink">
                      {typeof v === "string" && /^-?\d+\.\d{2}$/.test(v)
                        ? formatMoney(v)
                        : typeof v === "object" && v !== null
                          ? JSON.stringify(v)
                          : String(v ?? "–")}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    );
  }
  return <KeyValue data={value} />;
}

// ------------------------------------------------------------------ typed editors
type RowVal = Record<string, Json>;

function FieldControl({ f, value, onChange }: { f: ClauseEntryField; value: Json; onChange: (v: Json) => void }) {
  const s = value === null || value === undefined ? "" : typeof value === "object" ? "" : String(value);
  switch (f.kind) {
    case "yn":
      return (
        <NativeSelect className="h-7 text-table" value={s} onChange={(e) => onChange(e.target.value)}>
          <option value="">Choose</option>
          <option value="Y">Yes</option>
          <option value="N">No</option>
        </NativeSelect>
      );
    case "enum":
      return (
        <NativeSelect className="h-7 text-table" value={s} onChange={(e) => onChange(e.target.value)}>
          <option value="">Choose</option>
          {(f.options ?? []).map((o) => (
            <option key={o.code} value={o.code}>
              {o.label}
            </option>
          ))}
        </NativeSelect>
      );
    case "date":
      return <Input type="date" className="h-7 text-table" value={s} onChange={(e) => onChange(e.target.value)} />;
    case "amount":
    case "number":
      return (
        <Input
          inputMode="decimal"
          className="h-7 text-right tabular text-table"
          value={s}
          onChange={(e) => onChange(e.target.value)}
        />
      );
    case "pan":
      return (
        <Input
          className="ids h-7 text-table"
          maxLength={10}
          value={s}
          onChange={(e) => onChange(e.target.value.toUpperCase())}
        />
      );
    case "aadhaar":
      return (
        <Input
          inputMode="numeric"
          maxLength={12}
          className="h-7 text-table"
          value={s}
          onChange={(e) => onChange(e.target.value.replace(/\D/g, ""))}
        />
      );
    case "address": {
      const a = (value && typeof value === "object" ? value : {}) as JsonObject;
      const set = (k: string, v: string) => onChange({ ...a, [k]: v });
      return (
        <div className="grid min-w-[22rem] grid-cols-2 gap-1">
          <Input
            className="col-span-2 h-7 text-table"
            placeholder="Line 1"
            value={String(a.line1 ?? "")}
            onChange={(e) => set("line1", e.target.value)}
          />
          <Input
            className="col-span-2 h-7 text-table"
            placeholder="Line 2"
            value={String(a.line2 ?? "")}
            onChange={(e) => set("line2", e.target.value)}
          />
          <Input
            className="h-7 text-table"
            placeholder="City"
            value={String(a.city ?? "")}
            onChange={(e) => set("city", e.target.value)}
          />
          <Input
            className="h-7 text-table"
            placeholder="PIN"
            value={String(a.pincode ?? "")}
            onChange={(e) => set("pincode", e.target.value)}
          />
          <Input
            className="col-span-2 h-7 text-table"
            placeholder="State (e-filing utility code)"
            value={String(a.state ?? "")}
            onChange={(e) => set("state", e.target.value)}
          />
        </div>
      );
    }
    default:
      return <Input className="h-7 text-table" value={s} onChange={(e) => onChange(e.target.value)} />;
  }
}

function RowsEditor({
  fields,
  rows,
  onChange,
}: {
  fields: ClauseEntryField[];
  rows: RowVal[];
  onChange: (r: RowVal[]) => void;
}) {
  return (
    <div className="flex flex-col gap-2">
      <div className="overflow-x-auto rounded-panel border border-rule">
        <table className="w-full text-table">
          <thead className="bg-sunk text-meta text-muted">
            <tr>
              {fields.map((f) => (
                <th key={f.key} className="h-8 whitespace-nowrap px-2 text-left font-medium">
                  {f.label}
                  {f.required && <span className="text-danger">*</span>}
                </th>
              ))}
              <th className="w-8" />
            </tr>
          </thead>
          <tbody>
            {rows.length === 0 && (
              <tr>
                <td colSpan={fields.length + 1} className="px-3 py-3 text-body text-muted">
                  Nil. Add a row if there is something to report.
                </td>
              </tr>
            )}
            {rows.map((r, i) => (
              <tr key={i} className="border-t border-rule align-top">
                {fields.map((f) => (
                  <td key={f.key} className="px-1.5 py-1">
                    <FieldControl
                      f={f}
                      value={r[f.key] ?? null}
                      onChange={(v) => onChange(rows.map((x, k) => (k === i ? { ...x, [f.key]: v } : x)))}
                    />
                  </td>
                ))}
                <td className="px-1 py-1">
                  <Button
                    size="icon-sm"
                    variant="subtle"
                    aria-label={`Remove row ${i + 1}`}
                    onClick={() => onChange(rows.filter((_, k) => k !== i))}
                  >
                    <Trash2 />
                  </Button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div>
        <Button size="sm" variant="subtle" onClick={() => onChange([...rows, {}])}>
          <Plus /> Add row
        </Button>
      </div>
    </div>
  );
}

function normaliseRows(fields: ClauseEntryField[], rows: RowVal[]): RowVal[] {
  return rows.map((r) =>
    Object.fromEntries(
      fields
        .filter((f) => r[f.key] !== undefined && r[f.key] !== "")
        .map((f) => {
          const v = r[f.key];
          if ((f.kind === "amount" || f.kind === "number") && typeof v === "string" && v.trim() !== "")
            return [f.key, Number(v.replace(/,/g, ""))];
          return [f.key, v];
        }),
    ),
  );
}

// ------------------------------------------------------------------ clause page
function ClausePage() {
  const { clause: raw = "" } = useParams();
  const clause = decodeURIComponent(raw);
  const { id, locked, aiEnabled } = useEngagementCtx();
  const q = useClause(id, clause);
  const save = useSaveClause(id, clause);
  const [rows, setRows] = React.useState<RowVal[]>([]);
  const [answer, setAnswer] = React.useState<string>("");
  const [detail, setDetail] = React.useState<string>("");
  const [remarks, setRemarks] = React.useState("");
  const [naOpen, setNaOpen] = React.useState(false);
  const [naReason, setNaReason] = React.useState("");
  const [error, setError] = React.useState<string | null>(null);
  const [noteOpen, setNoteOpen] = React.useState(false);
  const navigate = useNavigate();
  const qc = useQueryClient();

  const c = q.data;
  React.useEffect(() => {
    if (!c) return;
    setRemarks(c.remarks ?? "");
    const v = c.value as Json;
    if (c.entry?.type === "rows")
      setRows(
        v && typeof v === "object" && Array.isArray((v as JsonObject).rows) ? ((v as JsonObject).rows as RowVal[]) : [],
      );
    if (c.entry?.type === "answer") {
      if (typeof v === "string") {
        setAnswer(v);
        setDetail("");
      } else if (v && typeof v === "object" && !Array.isArray(v)) {
        setAnswer(String((v as JsonObject).answer ?? ""));
        setDetail(String((v as JsonObject).amount ?? (v as JsonObject).details ?? ""));
      }
    }
    setError(null);
  }, [c]);

  const draft = useMutation({
    mutationFn: () =>
      unwrap<{ agent_run_id: string }>(
        api.POST("/api/v1/engagements/{engagement_id}/agents/{alias}/run", {
          params: { path: { engagement_id: id, alias: "clause_draft" } },
          body: { scope: { target: "clause_remark", clause } } as never,
        }),
      ),
    onSuccess: () => {
      toast.success("Drafting a remark", { description: "The draft will appear in AI suggestions for your review." });
      void qc.invalidateQueries({ queryKey: qk.agentRuns(id) });
    },
    onError: (e) =>
      toast.error(
        e instanceof ApiError
          ? e.code === "LLMDisabled"
            ? "AI is switched off for this firm"
            : e.detail
          : "Could not start the draft",
      ),
  });

  if (q.error) return <PageError error={q.error} />;
  if (!c) return <Skeleton className="h-96 w-full" />;
  const entry = c.entry;
  const lineage = (c.baseline?.lineage ?? {}) as JsonObject;
  const pending = (lineage.pending_findings ?? []) as string[];
  const concluded = (lineage.concluded ?? []) as string[];

  const submit = (status: "edited" | "reviewed" | "not_applicable", reason?: string) => {
    setError(null);
    let override_value: Json | undefined;
    if (status === "edited") {
      if (entry?.type === "rows") override_value = { rows: normaliseRows(entry.fields, rows) } as Json;
      else if (entry?.type === "answer")
        override_value =
          detail.trim() && entry.detail
            ? ({ answer, [entry.detail]: entry.detail === "amount" ? Number(detail) : detail } as Json)
            : answer;
    }
    save.mutate(
      { status, override_value, remarks: remarks.trim() || null, reason: reason ?? null },
      {
        onSuccess: () => {
          toast.success(
            status === "reviewed"
              ? "Clause marked reviewed"
              : status === "not_applicable"
                ? "Clause marked not applicable"
                : "Clause saved",
          );
          setNaOpen(false);
        },
        onError: (e) =>
          setError(
            e instanceof ApiError
              ? [e.detail, ...e.fieldErrors.map((f) => `${f.field}: ${f.message}`)].join(" ")
              : String(e),
          ),
      },
    );
  };

  const canEdit = !locked;
  return (
    <div className="flex flex-col gap-5">
      <div className="flex items-center gap-2 text-body">
        <Link to={`/e/${id}/tax/form3cd`} className="text-ink-blue hover:underline">
          Form 3CD
        </Link>
        <span className="text-muted">/</span>
        <span className="text-ink">Clause {c.clause}</span>
      </div>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 max-w-3xl">
          <h2 className="font-doc text-section font-semibold leading-snug text-ink">
            {c.clause}. {c.title}
          </h2>
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <EnumChip table="clauseStatus" value={c.status} />
            {c.baseline && c.baseline.status !== c.status && (
              <span className="text-meta text-muted">Computed: {enumLabel("clauseStatus", c.baseline.status)}</span>
            )}
            <span className="text-meta text-muted">Source: {humanize(c.source)}</span>
          </div>
        </div>
        <div className="flex gap-2">
          {!locked && (
            <Button variant="subtle" onClick={() => setNoteOpen(true)}>
              Comment for review
            </Button>
          )}
          {aiEnabled && !locked && (
            <Button variant="subtle" loading={draft.isPending} onClick={() => draft.mutate()}>
              Draft remark with AI
            </Button>
          )}
        </div>
        <NewNoteDialog open={noteOpen} onOpenChange={setNoteOpen} objectType="clause" objectId={c.clause} />
      </div>
      {c.baseline_changed && (
        <Banner tone="warn" title="The computed value changed after your edit — reconfirm" icon={AlertTriangle}>
          Compare the computed value with your edit and save or mark the clause reviewed again.
        </Banner>
      )}
      <div className="grid grid-cols-1 gap-5 xl:grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)]">
        <div className="flex min-w-0 flex-col gap-5">
          <Panel title="Computed value" description={c.baseline?.note ?? undefined}>
            <ValueView value={c.baseline?.value ?? null} />
          </Panel>
          {(c.edited || c.status !== c.baseline?.status) && (
            <Panel title="Value in the report">
              <ValueView value={c.value} />
            </Panel>
          )}
          {canEdit && (
            <Panel
              title="Your entry"
              description={
                entry
                  ? undefined
                  : "This clause is computed or not yet mapped for entry. You can add remarks, mark it reviewed or not applicable."
              }
            >
              <div className="flex flex-col gap-4">
                {entry?.type === "rows" && <RowsEditor fields={entry.fields} rows={rows} onChange={setRows} />}
                {entry?.type === "answer" && (
                  <div className="flex flex-col gap-3">
                    <RadioGroup value={answer} onValueChange={setAnswer} className="flex flex-wrap gap-6">
                      {entry.answers.map((a) => (
                        <RadioItem key={a} value={a} label={a} />
                      ))}
                    </RadioGroup>
                    {entry.detail && answer === "Yes" && (
                      <Field label={entry.detail === "amount" ? "Amount" : "Details"}>
                        {entry.detail === "amount" ? (
                          <Input
                            className="w-56 text-right tabular"
                            inputMode="decimal"
                            value={detail}
                            onChange={(e) => setDetail(e.target.value)}
                          />
                        ) : (
                          <Textarea rows={3} value={detail} onChange={(e) => setDetail(e.target.value)} />
                        )}
                      </Field>
                    )}
                  </div>
                )}
                <Field label="Remarks">
                  <Textarea rows={3} value={remarks} onChange={(e) => setRemarks(e.target.value)} />
                </Field>
                {error && (
                  <p className="text-body text-danger" role="alert">
                    {error}
                  </p>
                )}
                <div className="flex flex-wrap gap-2">
                  <Button
                    variant="primary"
                    loading={save.isPending}
                    disabled={entry?.type === "answer" ? !answer : !entry && !remarks.trim()}
                    onClick={() => submit("edited")}
                  >
                    Save as edited
                  </Button>
                  <Button loading={save.isPending} onClick={() => submit("reviewed")}>
                    Mark reviewed
                  </Button>
                  <Button variant="ghost" onClick={() => setNaOpen(true)}>
                    Mark not applicable
                  </Button>
                </div>
              </div>
            </Panel>
          )}
        </div>
        <div className="flex min-w-0 flex-col gap-5">
          <Panel title="Where it comes from">
            <dl className="flex flex-col gap-2 text-body">
              {lineage.source ? (
                <div>
                  <dt className="text-meta text-muted">Source</dt>
                  <dd className="text-ink">{String(lineage.source)}</dd>
                </div>
              ) : null}
              {pending.length > 0 && (
                <div>
                  <dt className="text-meta text-muted">Findings still open</dt>
                  <dd className="flex flex-wrap gap-1">
                    {pending.map((f) => (
                      <button
                        key={f}
                        onClick={() => navigate(`?finding=${f}`)}
                        className="text-ink-blue hover:underline"
                      >
                        Open finding
                      </button>
                    ))}
                  </dd>
                </div>
              )}
              {concluded.length > 0 && (
                <div>
                  <dt className="text-meta text-muted">Concluded findings used</dt>
                  <dd className="flex flex-wrap gap-2">
                    {concluded.map((f, i) => (
                      <button
                        key={f}
                        onClick={() => navigate(`?finding=${f}`)}
                        className="text-ink-blue hover:underline"
                      >
                        Finding {i + 1}
                      </button>
                    ))}
                  </dd>
                </div>
              )}
              {c.baseline?.used_heads && Object.keys(c.baseline.used_heads).length > 0 && (
                <div>
                  <dt className="text-meta text-muted">Runs used</dt>
                  <dd>
                    <KeyValue data={c.baseline.used_heads} />
                  </dd>
                </div>
              )}
              {!lineage.source && !pending.length && !concluded.length && (
                <p className="text-muted">No lineage recorded.</p>
              )}
            </dl>
          </Panel>
          {c.history && c.history.length > 0 && (
            <Panel title="History" bodyClassName="p-0">
              <ol className="divide-y divide-rule">
                {c.history.map((h, i) => (
                  <li key={i} className="px-4 py-2 text-body">
                    <div className="flex items-center justify-between gap-2">
                      <EnumChip table="clauseStatus" value={String(h.status ?? "")} />
                      <span className="text-meta text-muted">
                        <DateText value={String(h.at ?? h.created_at ?? "")} time />
                      </span>
                    </div>
                    {h.remarks ? <p className="mt-1 text-muted">{String(h.remarks)}</p> : null}
                    {h.reason ? <p className="mt-1 text-muted">Reason: {String(h.reason)}</p> : null}
                  </li>
                ))}
              </ol>
            </Panel>
          )}
        </div>
      </div>
      <Dialog open={naOpen} onOpenChange={setNaOpen}>
        <DialogContent title={`Mark clause ${c.clause} not applicable`} size="sm">
          <Field label="Reason" required>
            <Textarea rows={3} value={naReason} onChange={(e) => setNaReason(e.target.value)} />
          </Field>
          <DialogFooter>
            <Button variant="ghost" onClick={() => setNaOpen(false)}>
              Cancel
            </Button>
            <Button
              variant="primary"
              disabled={!naReason.trim()}
              loading={save.isPending}
              onClick={() => submit("not_applicable", naReason.trim())}
            >
              Mark not applicable
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}

// ------------------------------------------------------------------ workspace
function Workspace() {
  const { id, openRun, locked } = useEngagementCtx();
  const q = useForm3cd(id);
  const navigate = useNavigate();
  const [status, setStatus] = React.useState("all");
  const [search, setSearch] = React.useState("");
  if (q.error) return <ErrorPanel error={q.error} />;
  if (!q.data) return <Skeleton className="h-96 w-full" />;
  const d = q.data;
  if (!d.audit_run_id)
    return (
      <EmptyState
        title="Run the Form 3CD procedure"
        body="It assembles every clause from the books, the procedures and your inputs."
        action={
          <Button variant="primary" disabled={locked} onClick={() => openRun(["m11.form3cd"])}>
            Run Form 3CD
          </Button>
        }
      />
    );
  const list = d.clauses.filter(
    (c) =>
      (status === "all" || c.status === status || (status === "changed" && c.baseline_changed)) &&
      (!search || `${c.clause} ${c.title}`.toLowerCase().includes(search.toLowerCase())),
  );
  const groups: [string, Clause[]][] = [
    ["Part A", list.filter((c) => isPartA(c.clause))],
    ["Part B", list.filter((c) => !isPartA(c.clause))],
  ];
  const pct = d.total ? (d.resolved / d.total) * 100 : 0;
  return (
    <div className="flex flex-col gap-5">
      <div className="grid grid-cols-1 gap-4 md:grid-cols-[minmax(0,1fr)_minmax(0,2fr)]">
        <Panel title="Form">
          <p className="text-section font-medium text-ink">
            {d.form && d.form !== "unknown" ? `Form ${d.form}` : "Not yet determined"}
          </p>
          {d.form_reason && <p className="mt-1 text-meta text-muted">{d.form_reason}</p>}
          <Link
            to={`/e/${id}/tax/form3cd/particulars`}
            className="mt-2 inline-block text-body text-ink-blue hover:underline"
          >
            Report particulars
          </Link>
        </Panel>
        <Panel
          title="Progress"
          description={`${d.resolved} of ${d.total} clauses resolved, form version ${d.form_version}`}
        >
          <Progress value={pct} label="Clauses resolved" />
          <dl className="mt-3 flex flex-wrap gap-x-5 gap-y-1 text-body">
            {Object.entries(d.counts).map(([k, n]) => (
              <div key={k} className="flex items-center gap-1.5">
                <dt className="text-muted">{enumLabel("clauseStatus", k)}</dt>
                <dd className="tabular text-ink">{n}</dd>
              </div>
            ))}
          </dl>
        </Panel>
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <FilterChips
          value={status}
          onChange={setStatus}
          options={[
            { value: "all", label: "All", count: d.total },
            ...Object.entries(d.counts).map(([k, n]) => ({ value: k, label: enumLabel("clauseStatus", k), count: n })),
            {
              value: "changed",
              label: "Changed since edit",
              count: d.clauses.filter((c) => c.baseline_changed).length,
            },
          ]}
        />
        <SearchBox value={search} onChange={setSearch} placeholder="Clause number or words" className="w-56" />
      </div>
      {groups.map(([g, cs]) =>
        cs.length ? (
          <section key={g} className="flex flex-col gap-2">
            <h2 className="text-section font-medium text-ink">{g}</h2>
            <ul className="divide-y divide-rule rounded-panel border border-rule bg-surface">
              {cs.map((c) => (
                <li key={c.clause}>
                  <button
                    type="button"
                    onClick={() => navigate(`/e/${id}/tax/form3cd/clauses/${encodeClause(c.clause)}`)}
                    className="flex w-full items-center gap-3 px-4 py-2 text-left hover:bg-sunk/60"
                  >
                    <span className="tabular w-12 shrink-0 text-body font-medium text-ink">{c.clause}</span>
                    <span className="min-w-0 flex-1 truncate text-body text-ink">{c.title}</span>
                    {c.baseline_changed && (
                      <span className="flex items-center gap-1 text-meta text-warn">
                        <span className="h-2 w-2 rounded-full bg-warn" aria-hidden /> Reconfirm
                      </span>
                    )}
                    <EnumChip table="clauseStatus" value={c.status} />
                  </button>
                </li>
              ))}
            </ul>
          </section>
        ) : null,
      )}
    </div>
  );
}

// ------------------------------------------------------------------ particulars
function Particulars() {
  const { id, locked } = useEngagementCtx();
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: qk.particulars(id),
    queryFn: () => unwrap<ReportParticulars>(api.GET("/api/v1/engagements/{engagement_id}/report-particulars", ep(id))),
  });
  const members = useFirmMembers();
  const save = useMutation({
    mutationFn: (body: Partial<ReportParticulars>) =>
      unwrap<ReportParticulars>(
        api.PUT("/api/v1/engagements/{engagement_id}/report-particulars", { ...ep(id), body: body as never }),
      ),
    onSuccess: () => {
      for (const k of [qk.particulars(id), qk.review(id)]) void qc.invalidateQueries({ queryKey: k });
    },
  });
  const [d, setD] = React.useState<ReportParticulars | null>(null);
  const [error, setError] = React.useState<string | null>(null);
  React.useEffect(() => {
    if (q.data)
      setD({ ...q.data, observations: q.data.observations ?? [], report_options: q.data.report_options ?? {} });
  }, [q.data]);
  if (q.error) return <ErrorPanel error={q.error} />;
  if (!d) return <Skeleton className="h-96 w-full" />;
  const set = <K extends keyof ReportParticulars>(k: K, v: ReportParticulars[K]) =>
    setD((x) => (x ? { ...x, [k]: v } : x));
  const opt = d.report_options ?? {};
  const setOpt = (k: string, v: unknown) => set("report_options", { ...opt, [k]: v });
  const lawObj = (d.other_law ?? {}) as JsonObject;
  const audObj = (d.other_auditor ?? {}) as JsonObject;
  return (
    <form
      className="flex flex-col gap-5"
      onSubmit={(e) => {
        e.preventDefault();
        setError(null);
        const body: Partial<ReportParticulars> = { ...d };
        delete (body as Record<string, unknown>).version;
        save.mutate(body, {
          onSuccess: () => toast.success("Report particulars saved"),
          onError: (err) =>
            setError(
              err instanceof ApiError ? [err.detail, ...err.fieldErrors.map((f) => f.message)].join(" ") : String(err),
            ),
        });
      }}
    >
      <fieldset disabled={locked} className="flex flex-col gap-5">
        <Panel title="Report">
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            <Field label="Form">
              <Segmented
                value={d.form ?? ""}
                onChange={(v) => set("form", v)}
                options={[
                  { value: "3CA", label: "Form 3CA" },
                  { value: "3CB", label: "Form 3CB" },
                ]}
              />
            </Field>
            <Field
              label="Signing member"
              help={members.data?.length ? undefined : "Add the firm's CA members in Settings first."}
            >
              <NativeSelect
                value={d.signing_member_id ?? ""}
                onChange={(e) => set("signing_member_id", e.target.value || null)}
              >
                <option value="">Choose</option>
                {members.data?.map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.name} ({m.membership_no})
                  </option>
                ))}
              </NativeSelect>
            </Field>
            <Field label="Place">
              <Input value={d.place ?? ""} onChange={(e) => set("place", e.target.value || null)} />
            </Field>
            <Field label="Report date">
              <Input
                type="date"
                value={d.report_date ?? ""}
                onChange={(e) => set("report_date", e.target.value || null)}
              />
            </Field>
            <Field label="UDIN">
              <Input value={d.udin ?? ""} onChange={(e) => set("udin", e.target.value || null)} />
            </Field>
          </div>
        </Panel>
        <Panel title="Report wording">
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            <Field label="Signing style">
              <Segmented
                value={String(opt.style ?? "")}
                onChange={(v) => setOpt("style", v)}
                options={[
                  { value: "I", label: "I" },
                  { value: "We", label: "We" },
                ]}
              />
            </Field>
            <Field label="Accounts">
              <NativeSelect
                value={String(opt.account_type ?? "")}
                onChange={(e) => setOpt("account_type", e.target.value || null)}
              >
                <option value="">Not set</option>
                <option value="profit_and_loss">Profit and loss account</option>
                <option value="income_and_expenditure">Income and expenditure account</option>
              </NativeSelect>
            </Field>
            <Field label="Head office">
              <Input
                value={String(opt.head_office ?? "")}
                onChange={(e) => setOpt("head_office", e.target.value || null)}
              />
            </Field>
            <Field label="Number of branches">
              <Input
                inputMode="numeric"
                value={opt.branches === null || opt.branches === undefined ? "" : String(opt.branches)}
                onChange={(e) =>
                  setOpt("branches", e.target.value === "" ? null : Number.parseInt(e.target.value, 10) || 0)
                }
              />
            </Field>
          </div>
        </Panel>
        {d.form === "3CA" && (
          <Panel
            title="Audit under another law (Form 3CA)"
            description="Act code from the utility's list (67 = Others)."
          >
            <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
              <Field label="Act code">
                <Input
                  value={String(lawObj.act_code ?? "")}
                  onChange={(e) => set("other_law", { ...lawObj, act_code: e.target.value })}
                />
              </Field>
              <Field label="Other act (when 67)">
                <Input
                  value={String(lawObj.other_act ?? "")}
                  onChange={(e) => set("other_law", { ...lawObj, other_act: e.target.value })}
                />
              </Field>
              <Field label="Audit report date">
                <Input
                  type="date"
                  value={String(lawObj.audit_report_date ?? "")}
                  onChange={(e) => set("other_law", { ...lawObj, audit_report_date: e.target.value })}
                />
              </Field>
              <Field label="Auditor's firm">
                <Input
                  value={String(audObj.firm_name ?? "")}
                  onChange={(e) => set("other_auditor", { ...audObj, firm_name: e.target.value })}
                />
              </Field>
            </div>
          </Panel>
        )}
        <Panel title="Observations" description="Printed in the report's observations paragraph.">
          <div className="flex flex-col gap-3">
            {d.observations.map((o, i) => (
              <div key={i} className="flex items-start gap-2">
                <Textarea
                  rows={2}
                  value={o.text}
                  onChange={(e) =>
                    set(
                      "observations",
                      d.observations.map((x, k) => (k === i ? { ...x, text: e.target.value } : x)),
                    )
                  }
                />
                {o.finding_ids.length > 0 && <Chip icon={false}>{o.finding_ids.length} finding(s)</Chip>}
                <Button
                  type="button"
                  size="icon-sm"
                  variant="subtle"
                  aria-label="Remove observation"
                  onClick={() =>
                    set(
                      "observations",
                      d.observations.filter((_, k) => k !== i),
                    )
                  }
                >
                  <Trash2 />
                </Button>
              </div>
            ))}
            <div>
              <Button
                type="button"
                size="sm"
                variant="subtle"
                onClick={() => set("observations", [...d.observations, { text: "", finding_ids: [] }])}
              >
                <Plus /> Add observation
              </Button>
            </div>
          </div>
        </Panel>
      </fieldset>
      {error && (
        <p className="text-body text-danger" role="alert">
          {error}
        </p>
      )}
      {!locked && (
        <div className="flex items-center justify-end gap-3">
          {d.version !== null && <span className="text-meta text-muted">Version {d.version}</span>}
          <Button type="submit" variant="primary" loading={save.isPending}>
            Save particulars
          </Button>
        </div>
      )}
    </form>
  );
}

export default function Form3cdRoutes() {
  return (
    <EPage
      title="Form 3CD"
      subtitle="The tax audit report clause by clause. Your edits apply on top of the computed values and never need a new run."
      wide
    >
      <Routes>
        <Route index element={<Workspace />} />
        <Route path="clauses/:clause" element={<ClausePage />} />
        <Route path="particulars" element={<Particulars />} />
      </Routes>
    </EPage>
  );
}

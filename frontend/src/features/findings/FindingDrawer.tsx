/**
 * `?finding=<id>` drawer (FRONTEND_PLAN §8.11): details, population, parameters, extra chips,
 * citations, evidence (row → voucher), timeline and the valid transitions / comment / assign.
 */
import * as React from "react";
import type { ColumnDef } from "@tanstack/react-table";
import { AlertTriangle, BookOpen, ChevronDown } from "lucide-react";
import { toast } from "sonner";
import { ApiError } from "@/api/errors";
import type { Evidence, FindingEvent, Json, JsonObject, LawRef } from "@/api/types";
import { Button } from "@/components/ui/button";
import { Field, NativeSelect, Textarea } from "@/components/ui/form-controls";
import { Drawer } from "@/components/ui/overlay";
import { Skeleton } from "@/components/ui/misc";
import { DataTable } from "@/components/data/DataTable";
import { Chip, DateText, EnumChip, Money, SeverityBadge } from "@/components/data/display";
import { KeyValue } from "@/components/data/KeyValue";
import { Banner, ErrorPanel, ReadOnlyNote } from "@/components/feedback/feedback";
import { enumLabel, enumOptions } from "@/lib/enums";
import { formatCount, formatMoney, humanize } from "@/lib/format";
import { useOverlayParam } from "@/lib/hooks";
import { cn } from "@/lib/utils";
import { useFirmUsers } from "@/features/home/api";
import { NewNoteDialog } from "@/features/review/NewNoteDialog";
import { TRANSITION_TOAST, TRANSITIONS, useFinding, useFindingMutations } from "./api";

const EVIDENCE_PAGE = 50;

function Citation({ c }: { c: LawRef }) {
  const [open, setOpen] = React.useState(false);
  return (
    <li className="rounded-panel border border-rule">
      <button
        type="button"
        className="flex w-full items-start justify-between gap-2 px-3 py-2 text-left"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
      >
        <span className="flex items-start gap-2">
          <BookOpen className="mt-0.5 h-4 w-4 shrink-0 text-muted" />
          <span>
            <span className="block text-body text-ink">{String(c.title ?? c.ref_id)}</span>
            <span className="block text-meta text-muted">{String(c.citation_text ?? c.ref_id)}</span>
          </span>
        </span>
        <ChevronDown className={cn("mt-0.5 h-4 w-4 shrink-0 text-muted transition-transform", open && "rotate-180")} />
      </button>
      {open && (
        <div className="border-t border-rule px-3 py-2 text-body text-ink">
          <p className="max-w-prose">{String(c.summary ?? c.text ?? "No summary in the law pack.")}</p>
          {c.url && (
            <a
              href={String(c.url)}
              target="_blank"
              rel="noreferrer"
              className="mt-1 inline-block text-meta text-ink-blue hover:underline"
            >
              Open source
            </a>
          )}
        </div>
      )}
    </li>
  );
}

function evidenceColumns(): ColumnDef<Evidence, unknown>[] {
  const pick = (r: Evidence, k: string) => (r.display ? (r.display as JsonObject)[k] : undefined);
  return [
    { header: "Date", id: "date", cell: ({ row }) => <DateText value={pick(row.original, "date") as string} /> },
    {
      header: "Type",
      id: "type",
      cell: ({ row }) => String(pick(row.original, "voucher_type") ?? humanize(row.original.evidence_type)),
    },
    { header: "Number", id: "no", cell: ({ row }) => String(pick(row.original, "number") ?? "–") },
    {
      header: "Party / ledger",
      id: "party",
      cell: ({ row }) => (
        <span className="block max-w-[12rem] truncate">
          {String(pick(row.original, "party") ?? pick(row.original, "ledger") ?? pick(row.original, "name") ?? "–")}
        </span>
      ),
    },
    {
      header: "Narration",
      id: "narr",
      cell: ({ row }) => (
        <span className="block max-w-[14rem] truncate text-muted">{String(pick(row.original, "narration") ?? "")}</span>
      ),
    },
    {
      header: "Amount",
      id: "amt",
      meta: { align: "right" },
      cell: ({ row }) =>
        formatMoney(row.original.amount ?? (pick(row.original, "debit") as string) ?? null, { zero: "–" }),
    },
  ];
}

function eventLabel(e: FindingEvent): string {
  const t = String(e.event_type ?? e.kind ?? "");
  if (t === "created") return "Raised by the procedure";
  if (t === "comment") return "Comment";
  if (t === "assigned" || t === "assign") return "Assigned";
  if (e.to_status)
    return `${enumLabel("findingStatus", e.from_status ?? "")} to ${enumLabel("findingStatus", e.to_status)}`;
  return humanize(t);
}

function ActionForm({
  findingId,
  status,
  engagementId,
  onDone,
}: {
  findingId: string;
  status: string;
  engagementId: string;
  onDone: () => void;
}) {
  const { transition } = useFindingMutations(engagementId);
  const options = TRANSITIONS[status] ?? [];
  const [to, setTo] = React.useState<string | null>(null);
  const [note, setNote] = React.useState("");
  const [conclusion, setConclusion] = React.useState("");
  const [error, setError] = React.useState<string | null>(null);
  const opt = options.find((o) => o.to === to);
  React.useEffect(() => {
    setTo(null);
    setNote("");
    setConclusion("");
    setError(null);
  }, [findingId, status]);
  if (!options.length) return null;
  const valid = !!opt && (!opt.note || note.trim()) && (!opt.conclusion || conclusion);
  return (
    <div className="flex flex-col gap-3 rounded-panel border border-rule bg-sunk/40 p-3">
      <div className="flex flex-wrap gap-2">
        {options.map((o) => (
          <Button key={o.to} size="sm" variant={to === o.to ? "primary" : "secondary"} onClick={() => setTo(o.to)}>
            {o.label}
          </Button>
        ))}
      </div>
      {opt && (
        <form
          className="flex flex-col gap-3"
          onSubmit={(e) => {
            e.preventDefault();
            if (!valid) return;
            setError(null);
            transition.mutate(
              {
                findingId,
                body: {
                  to_status: opt.to,
                  note: note.trim() || undefined,
                  conclusion: opt.conclusion ? conclusion : undefined,
                },
              },
              {
                onSuccess: () => {
                  toast.success(TRANSITION_TOAST[opt.to] ?? "Finding updated");
                  onDone();
                },
                onError: (err) =>
                  setError(
                    err instanceof ApiError
                      ? [err.detail, ...err.fieldErrors.map((f) => f.message)].join(" ")
                      : String(err),
                  ),
              },
            );
          }}
        >
          {opt.conclusion && (
            <Field label="Conclusion" required htmlFor="f-conclusion">
              <NativeSelect id="f-conclusion" value={conclusion} onChange={(e) => setConclusion(e.target.value)}>
                <option value="">Choose a conclusion</option>
                {enumOptions("conclusion").map((c) => (
                  <option key={c.value} value={c.value}>
                    {c.label}
                  </option>
                ))}
              </NativeSelect>
            </Field>
          )}
          <Field
            label="Note"
            required={opt.note}
            htmlFor="f-note"
            help={opt.note ? "Record what you checked and why." : undefined}
          >
            <Textarea id="f-note" value={note} onChange={(e) => setNote(e.target.value)} rows={3} />
          </Field>
          {error && (
            <p className="text-body text-danger" role="alert">
              {error}
            </p>
          )}
          <div>
            <Button type="submit" variant="primary" size="sm" disabled={!valid} loading={transition.isPending}>
              {opt.label}
            </Button>
          </div>
        </form>
      )}
    </div>
  );
}

export function FindingDrawer({ engagementId, locked }: { engagementId: string; locked?: boolean }) {
  const [findingId, , close] = useOverlayParam("finding");
  const [, openVoucher] = useOverlayParam("voucher");
  const [evOffset, setEvOffset] = React.useState(0);
  const q = useFinding(findingId, { evidence_offset: evOffset, evidence_limit: EVIDENCE_PAGE });
  const users = useFirmUsers();
  const { comment, assign } = useFindingMutations(engagementId);
  const [commentText, setCommentText] = React.useState("");
  React.useEffect(() => {
    setEvOffset(0);
    setCommentText("");
  }, [findingId]);

  const d = q.data;
  const f = d?.finding;
  const extra = (f?.extra ?? {}) as JsonObject;
  const assignee =
    (f as unknown as { assigned_to?: string | null; assignee_id?: string | null } | undefined)?.assigned_to ??
    f?.assignee_id ??
    null;
  const evCols = React.useMemo(() => evidenceColumns(), []);
  const [noteOpen, setNoteOpen] = React.useState(false);

  return (
    <Drawer
      open={!!findingId}
      onOpenChange={(o) => !o && close()}
      title={f?.title ?? "Finding"}
      subtitle={f ? `${f.rule_id} v${f.rule_version}` : undefined}
      width="w-[min(820px,100vw)]"
      actions={
        f && !locked ? (
          <Button size="sm" variant="subtle" onClick={() => setNoteOpen(true)}>
            Comment for review
          </Button>
        ) : null
      }
    >
      {f && <NewNoteDialog open={noteOpen} onOpenChange={setNoteOpen} objectType="finding" objectId={f.id} />}
      {q.error ? (
        <ErrorPanel error={q.error} onRetry={() => void q.refetch()} />
      ) : !f || !d ? (
        <div className="flex flex-col gap-3">
          <Skeleton className="h-5 w-1/2" />
          <Skeleton className="h-24 w-full" />
        </div>
      ) : (
        <div className="flex flex-col gap-6">
          <div className="flex flex-wrap items-center gap-2">
            <SeverityBadge value={f.severity} />
            <EnumChip table="findingStatus" value={f.status} />
            {f.conclusion && <EnumChip table="conclusion" value={f.conclusion} />}
            {f.rule_review_status === "draft" && <Chip tone="warn">Rule not yet CA-reviewed</Chip>}
            <ReadOnlyNote>Exception for review</ReadOnlyNote>
          </div>
          {f.needs_reconfirmation && (
            <Banner tone="warn" title="Amount changed since your earlier conclusion — reconfirm" icon={AlertTriangle}>
              Review the evidence again and close the finding with a fresh conclusion.
            </Banner>
          )}
          {f.detail && <p className="max-w-prose text-body leading-6 text-ink">{f.detail}</p>}

          <dl className="grid grid-cols-2 gap-4 rounded-panel border border-rule p-3 sm:grid-cols-4">
            <div>
              <dt className="text-meta text-muted">Amount</dt>
              <dd className="text-lead text-ink">{f.amount ? <Money value={f.amount} symbol /> : "–"}</dd>
            </div>
            <div>
              <dt className="text-meta text-muted">Population</dt>
              <dd className="tabular text-lead text-ink">
                {f.population?.count !== undefined ? formatCount(f.population.count) : "–"}
              </dd>
            </div>
            <div>
              <dt className="text-meta text-muted">Population amount</dt>
              <dd className="text-lead text-ink">
                {f.population?.amount ? <Money value={f.population.amount} symbol /> : "–"}
              </dd>
            </div>
            <div>
              <dt className="text-meta text-muted">Stage</dt>
              <dd className="text-body text-ink">{f.stage_key}</dd>
            </div>
            {f.population?.description && (
              <p className="col-span-full text-meta text-muted">{f.population.description}</p>
            )}
          </dl>

          {Object.keys(extra).length > 0 && (
            <div className="flex flex-wrap gap-1.5">
              {extra.clause_candidate !== undefined && (
                <Chip tone="accent" icon={false}>
                  Clause {String(extra.clause_candidate)} candidate
                </Chip>
              )}
              {extra.rule_6dd_possible === true && <Chip tone="info">Rule 6DD may apply</Chip>}
              {extra.payee_identified === false && (
                <Chip tone="warn">Payee not identified: aggregated by expense ledger</Chip>
              )}
              {extra.mode !== undefined && <Chip icon={false}>Mode: {humanize(String(extra.mode))}</Chip>}
              {extra.limit !== undefined && <Chip icon={false}>Limit {formatMoney(String(extra.limit))}</Chip>}
            </div>
          )}

          {!locked && (
            <section className="flex flex-col gap-2">
              <h3 className="text-body font-medium text-ink">Action</h3>
              <ActionForm
                findingId={f.id}
                status={f.status}
                engagementId={engagementId}
                onDone={() => void q.refetch()}
              />
              <div className="flex flex-wrap items-end gap-2">
                <Field label="Assigned to" htmlFor="f-assign">
                  <NativeSelect
                    id="f-assign"
                    className="w-64"
                    value={assignee ?? ""}
                    onChange={(e) =>
                      assign.mutate(
                        { findingId: f.id, userId: e.target.value || null },
                        {
                          onSuccess: () => toast.success("Assignment saved"),
                          onError: (err) => toast.error(err instanceof ApiError ? err.detail : "Could not assign"),
                        },
                      )
                    }
                  >
                    <option value="">Nobody</option>
                    {users.data?.map((u) => (
                      <option key={u.id} value={u.id}>
                        {u.email}
                      </option>
                    ))}
                  </NativeSelect>
                </Field>
              </div>
            </section>
          )}

          {f.parameters && Object.keys(f.parameters).length > 0 && (
            <section className="flex flex-col gap-2">
              <h3 className="text-body font-medium text-ink">Parameters the rule used</h3>
              <KeyValue data={f.parameters} />
            </section>
          )}
          {Object.keys(extra).length > 0 && (
            <details className="rounded-panel border border-rule">
              <summary className="cursor-pointer px-3 py-2 text-body text-ink">More detail</summary>
              <div className="border-t border-rule p-3">
                <KeyValue data={extra as Json} />
              </div>
            </details>
          )}

          <section className="flex flex-col gap-2">
            <h3 className="text-body font-medium text-ink">
              Evidence{" "}
              <span className="tabular text-meta font-normal text-muted">
                {formatCount(d.evidence_total ?? f.evidence_count)}
              </span>
            </h3>
            {(d.evidence_truncated ?? 0) > 0 && (
              <p className="text-meta text-muted">
                {formatCount(d.evidence_truncated!)} more rows exist than were stored.
              </p>
            )}
            <DataTable
              caption="Evidence"
              columns={evCols}
              data={d.evidence}
              rowId={(r, i) => `${r.ref_id ?? ""}-${i}`}
              onRowClick={(r) => r.ref_id && r.evidence_type === "voucher" && openVoucher(r.ref_id)}
              emptyTitle="No evidence rows"
              emptyBody="This finding is about the whole population or a missing input."
              hideToolbar
              maxHeight="40vh"
              paging={
                f.evidence_count > EVIDENCE_PAGE
                  ? { total: f.evidence_count, limit: EVIDENCE_PAGE, offset: evOffset, onChange: setEvOffset }
                  : undefined
              }
            />
          </section>

          {d.citations.length > 0 && (
            <section className="flex flex-col gap-2">
              <h3 className="text-body font-medium text-ink">Law and standards</h3>
              <ul className="flex flex-col gap-2">
                {d.citations.map((c) => (
                  <Citation key={c.ref_id} c={c} />
                ))}
              </ul>
            </section>
          )}

          <section className="flex flex-col gap-2">
            <h3 className="text-body font-medium text-ink">Timeline</h3>
            <ol className="flex flex-col gap-0 border-l border-rule pl-4">
              {d.events.map((e, i) => (
                <li key={i} className="relative pb-3">
                  <span
                    className="absolute -left-[21px] top-1.5 h-2 w-2 rounded-full border border-muted bg-surface"
                    aria-hidden
                  />
                  <p className="text-body text-ink">{eventLabel(e)}</p>
                  {e.conclusion ? (
                    <p className="text-meta text-muted">Conclusion: {enumLabel("conclusion", String(e.conclusion))}</p>
                  ) : null}
                  {e.note && <p className="max-w-prose whitespace-pre-wrap text-body text-muted">{e.note}</p>}
                  <p className="text-meta text-muted">
                    <DateText value={String(e.at ?? e.created_at ?? "")} time />
                    {e.actor_id && users.data
                      ? ` by ${users.data.find((u) => u.id === e.actor_id)?.email ?? "a user"}`
                      : ""}
                  </p>
                </li>
              ))}
            </ol>
            {!locked && (
              <form
                className="flex flex-col gap-2"
                onSubmit={(e) => {
                  e.preventDefault();
                  if (!commentText.trim()) return;
                  comment.mutate(
                    { findingId: f.id, note: commentText.trim() },
                    {
                      onSuccess: () => {
                        setCommentText("");
                        toast.success("Comment added");
                        void q.refetch();
                      },
                    },
                  );
                }}
              >
                <Textarea
                  value={commentText}
                  onChange={(e) => setCommentText(e.target.value)}
                  placeholder="Add a comment"
                  rows={2}
                  aria-label="Comment"
                />
                <div>
                  <Button size="sm" type="submit" disabled={!commentText.trim()} loading={comment.isPending}>
                    Add comment
                  </Button>
                </div>
              </form>
            )}
          </section>
        </div>
      )}
    </Drawer>
  );
}

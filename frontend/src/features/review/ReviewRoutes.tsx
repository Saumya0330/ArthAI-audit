/** Review and sign-off (FRONTEND_PLAN §8.16) and review notes. */
import * as React from "react";
import { Link, Route, Routes } from "react-router-dom";
import type { ColumnDef } from "@tanstack/react-table";
import { MessageSquarePlus } from "lucide-react";
import { toast } from "sonner";
import { ApiError } from "@/api/errors";
import type { ReviewNote, ReviewStage } from "@/api/types";
import { Button } from "@/components/ui/button";
import { Field, Input, NativeSelect, Textarea } from "@/components/ui/form-controls";
import { Dialog, DialogContent, DialogFooter } from "@/components/ui/overlay";
import { LinkTabs } from "@/components/ui/tabs";
import { Panel, Skeleton } from "@/components/ui/misc";
import { DataTable } from "@/components/data/DataTable";
import { AuditTick, Chip, DateText, EnumChip } from "@/components/data/display";
import { FilterSelect } from "@/components/data/filters";
import { Banner, ErrorPanel } from "@/components/feedback/feedback";
import { ConfirmDialog } from "@/components/overlays/ConfirmDialog";
import { enumLabel, enumOptions } from "@/lib/enums";
import { formatCount, humanize } from "@/lib/format";
import { stagePage } from "@/lib/stages";
import { EPage } from "@/features/engagement/EPage";
import { useEngagementCtx } from "@/features/engagement/context";
import { useFirmUsers } from "@/features/home/api";
import { useReview, useReviewMutations, useReviewNoteMutations, useReviewNotes } from "./api";

function errText(e: unknown) {
  return e instanceof ApiError
    ? [e.detail, ...e.fieldErrors.map((f) => f.message)].filter(Boolean).join(" ")
    : String(e);
}

function Dashboard() {
  const { id, engagement, openRun } = useEngagementCtx();
  const q = useReview(id);
  const m = useReviewMutations(id);
  const users = useFirmUsers();
  const email = (uid: string | null | undefined) =>
    uid ? (users.data?.find((u) => u.id === uid)?.email ?? "a user") : "–";
  const [carry, setCarry] = React.useState<ReviewStage | null>(null);
  const [carryNote, setCarryNote] = React.useState("");
  const [signOpen, setSignOpen] = React.useState(false);
  const [reopenOpen, setReopenOpen] = React.useState(false);
  const [transErr, setTransErr] = React.useState<string[] | null>(null);
  const status = engagement.status;

  const prepare = (s: ReviewStage) =>
    m.prepare.mutate(
      { stage: s.stage_key },
      { onSuccess: () => toast.success(`${s.title} prepared`), onError: (e) => toast.error(errText(e)) },
    );
  const review = (s: ReviewStage, note?: string) =>
    m.review.mutate(
      { stage: s.stage_key, carry_open_note: note },
      {
        onSuccess: () => {
          toast.success(`${s.title} reviewed`);
          setCarry(null);
        },
        onError: (e) => {
          if (e instanceof ApiError && e.status === 409 && !note && s.open_findings > 0) {
            setCarry(s);
            setCarryNote("");
          } else toast.error(errText(e));
        },
      },
    );
  const transition = (to: string, note?: string, done?: () => void) =>
    m.transition.mutate(
      { to, note },
      {
        onSuccess: () => {
          toast.success(
            to === "under_review"
              ? "Sent for review"
              : to === "signed_off"
                ? "Engagement signed off"
                : "Engagement reopened",
          );
          setTransErr(null);
          done?.();
        },
        onError: (e) => {
          if (e instanceof ApiError && e.fieldErrors.length) setTransErr(e.fieldErrors.map((f) => f.message));
          else toast.error(errText(e));
        },
      },
    );

  const columns = React.useMemo<ColumnDef<ReviewStage, unknown>[]>(
    () => [
      {
        header: "Procedure",
        id: "t",
        meta: { fixed: true },
        cell: ({ row }) => (
          <div className="py-1">
            <Link to={stagePage(id, row.original.stage_key)} className="font-medium text-ink hover:underline">
              {row.original.title}
            </Link>
            {!row.original.required && <span className="ml-2 text-meta text-muted">optional</span>}
          </div>
        ),
      },
      {
        header: "Result",
        id: "h",
        cell: ({ row }) =>
          !row.original.has_head ? (
            <Chip>Not run</Chip>
          ) : row.original.stale ? (
            <Chip tone="warn" title={row.original.stale_reasons.map((r) => enumLabel("staleReason", r)).join(", ")}>
              Stale
            </Chip>
          ) : (
            <Chip tone="ok">Current</Chip>
          ),
      },
      {
        header: "Open findings",
        id: "f",
        meta: { align: "right" },
        cell: ({ row }) => (
          <Link
            to={`/e/${id}/findings?stage=${encodeURIComponent(row.original.stage_key)}`}
            className={row.original.open_findings ? "text-danger hover:underline" : "text-muted"}
          >
            {formatCount(row.original.open_findings)}
          </Link>
        ),
      },
      {
        header: "To reconfirm",
        id: "r",
        meta: { align: "right" },
        cell: ({ row }) =>
          row.original.needs_reconfirmation ? (
            <span className="text-warn">{row.original.needs_reconfirmation}</span>
          ) : (
            "–"
          ),
      },
      {
        header: "Sign-off",
        id: "s",
        cell: ({ row }) => {
          const so = row.original.signoff;
          if (!so) return <span className="text-muted">–</span>;
          return (
            <div className="py-1 text-meta">
              <EnumChip table="signoffStatus" value={so.status} />
              <div className="mt-0.5 text-muted">
                {so.prepared_by && <>Prepared by {email(so.prepared_by)}. </>}
                {so.reviewed_by && <>Reviewed by {email(so.reviewed_by)}. </>}
                {so.invalidated_reason && <>{so.invalidated_reason}</>}
              </div>
            </div>
          );
        },
      },
      {
        header: "",
        id: "a",
        meta: { fixed: true, align: "right" },
        cell: ({ row }) => {
          const s = row.original;
          if (["signed_off", "archived"].includes(status)) return null;
          if (!s.has_head || s.stale)
            return (
              <Button size="sm" variant="subtle" onClick={() => openRun([s.stage_key])}>
                {s.has_head ? "Re-run" : "Run"}
              </Button>
            );
          const so = s.signoff?.status;
          return (
            <span className="inline-flex gap-1">
              {so !== "prepared" && so !== "reviewed" && (
                <Button
                  size="sm"
                  onClick={() => prepare(s)}
                  loading={m.prepare.isPending && m.prepare.variables?.stage === s.stage_key}
                >
                  Prepare
                </Button>
              )}
              {so === "prepared" && (
                <Button
                  size="sm"
                  onClick={() => review(s)}
                  loading={m.review.isPending && m.review.variables?.stage === s.stage_key}
                >
                  Review
                </Button>
              )}
              {so === "reviewed" && <AuditTick label="Reviewed" />}
            </span>
          );
        },
      },
    ],
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [id, status, users.data, m.prepare.isPending, m.review.isPending],
  );

  if (q.error) return <ErrorPanel error={q.error} />;
  const d = q.data;
  const r = d?.readiness ?? {};
  return (
    <div className="flex flex-col gap-5">
      <p className="max-w-prose text-body text-muted">
        Preparers, reviewers and the partner come from the engagement team. A reviewer cannot review a stage they
        prepared.
      </p>
      {d && (
        <Panel
          title="Engagement status"
          description={`Currently ${enumLabel("engagementStatus", status).toLowerCase()}.`}
        >
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            {(["under_review", "signed_off"] as const).map((to) => {
              const x = r[to];
              const label = to === "under_review" ? "Ready to send for review" : "Ready for sign-off";
              return (
                <div key={to} className="flex flex-col gap-2 rounded-panel border border-rule p-3">
                  <div className="flex items-center gap-2">
                    {x?.ready ? <AuditTick /> : <span className="h-2 w-2 rounded-full bg-warn" aria-hidden />}
                    <span className="font-medium text-ink">{label}</span>
                  </div>
                  {x && !x.ready && (
                    <ul className="list-disc pl-5 text-body text-muted">
                      {x.errors.map((e, i) => (
                        <li key={i}>{e}</li>
                      ))}
                    </ul>
                  )}
                </div>
              );
            })}
          </div>
          {transErr && (
            <Banner tone="danger" title="Not yet" className="mt-3">
              <ul className="list-disc pl-5">
                {transErr.map((e, i) => (
                  <li key={i}>{e}</li>
                ))}
              </ul>
            </Banner>
          )}
          <div className="mt-4 flex flex-wrap gap-2">
            {(status === "active" || status === "in_audit") && (
              <Button variant="primary" loading={m.transition.isPending} onClick={() => transition("under_review")}>
                Send for review
              </Button>
            )}
            {status === "under_review" && (
              <Button variant="primary" onClick={() => setSignOpen(true)}>
                Sign off
              </Button>
            )}
            {(status === "under_review" || status === "signed_off") && (
              <Button onClick={() => setReopenOpen(true)}>Reopen</Button>
            )}
          </div>
        </Panel>
      )}
      <DataTable
        caption="Stages for review"
        columns={columns}
        data={d?.stages}
        loading={q.isLoading}
        rowId={(r) => r.stage_key}
        emptyTitle="No stages"
        hideToolbar
        maxHeight="none"
      />
      {d && (
        <Panel
          title="Review notes"
          actions={
            <Link to={`/e/${id}/review/notes`} className="text-body text-ink-blue hover:underline">
              Open notes
            </Link>
          }
        >
          <dl className="flex gap-8">
            {(["open", "answered", "cleared"] as const).map((k) => (
              <div key={k}>
                <dt className="text-meta text-muted">{enumLabel("noteStatus", k)}</dt>
                <dd className="tabular text-section font-medium text-ink">{d.notes[k]}</dd>
              </div>
            ))}
          </dl>
        </Panel>
      )}
      {!d && <Skeleton className="h-64 w-full" />}

      <Dialog open={!!carry} onOpenChange={(o) => !o && setCarry(null)}>
        <DialogContent
          title={`Review ${carry?.title ?? ""} with open findings?`}
          description="Findings are still open, investigating or escalated. You can review the stage and carry them forward with a note."
          size="sm"
        >
          <Field label="Why the open findings can be carried" required>
            <Textarea rows={3} value={carryNote} onChange={(e) => setCarryNote(e.target.value)} />
          </Field>
          <DialogFooter>
            <Button variant="ghost" onClick={() => setCarry(null)}>
              Cancel
            </Button>
            <Button
              variant="primary"
              disabled={!carryNote.trim()}
              loading={m.review.isPending}
              onClick={() => carry && review(carry, carryNote.trim())}
            >
              Review with note
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
      <ConfirmDialog
        open={signOpen}
        onOpenChange={setSignOpen}
        title="Sign off this engagement?"
        description="Only the partner can sign off. The engagement becomes read only; every result stays pinned to its run."
        confirmLabel="Sign off"
        typed="sign off"
        loading={m.transition.isPending}
        onConfirm={() => transition("signed_off", undefined, () => setSignOpen(false))}
      >
        {d && (
          <ul className="max-h-40 overflow-y-auto rounded-panel border border-rule text-meta">
            {d.stages
              .filter((s) => s.audit_run_id)
              .map((s) => (
                <li
                  key={s.stage_key}
                  className="flex justify-between gap-2 border-b border-rule px-3 py-1 last:border-0"
                >
                  <span className="text-ink">{s.title}</span>
                  <span className="text-muted">run {s.audit_run_id!.slice(0, 8)}</span>
                </li>
              ))}
          </ul>
        )}
      </ConfirmDialog>
      <ConfirmDialog
        open={reopenOpen}
        onOpenChange={setReopenOpen}
        title="Reopen the engagement?"
        description="Only the partner can reopen. Say why; the note is kept in the audit trail."
        confirmLabel="Reopen"
        note
        noteRequired
        noteLabel="Reason"
        loading={m.transition.isPending}
        onConfirm={(note) => transition("in_audit", note, () => setReopenOpen(false))}
      />
    </div>
  );
}

// ------------------------------------------------------------------ notes
import { NewNoteDialog, OBJECT_TYPES } from "./NewNoteDialog";

function Thread({ n }: { n: ReviewNote }) {
  const { id, locked } = useEngagementCtx();
  const users = useFirmUsers();
  const { create, patch } = useReviewNoteMutations(id);
  const [reply, setReply] = React.useState("");
  const email = (uid: string | null) => (uid ? (users.data?.find((u) => u.id === uid)?.email ?? "a user") : "Someone");
  const all = [n, ...(n.replies ?? [])];
  return (
    <li className="flex flex-col gap-3 rounded-panel border border-rule bg-surface p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="text-meta text-muted">
          {humanize(n.object_type)} {n.object_type !== "engagement" ? n.object_id.slice(0, 12) : ""}
        </span>
        <div className="flex items-center gap-2">
          <EnumChip table="noteStatus" value={n.status} />
          {!locked && (
            <NativeSelect
              className="h-7 w-auto text-table"
              aria-label="Change status"
              value={n.status}
              onChange={(e) =>
                patch.mutate(
                  { noteId: n.id, body: { status: e.target.value } },
                  { onSuccess: () => toast.success("Status updated"), onError: (er) => toast.error(errText(er)) },
                )
              }
            >
              {enumOptions("noteStatus").map((o) => (
                <option key={o.value} value={o.value}>
                  {o.label}
                </option>
              ))}
            </NativeSelect>
          )}
        </div>
      </div>
      <ol className="flex flex-col gap-2">
        {all.map((x) => (
          <li key={x.id} className="border-l-2 border-rule pl-3">
            <p className="whitespace-pre-wrap text-body text-ink">{x.text}</p>
            <p className="text-meta text-muted">
              {email(x.author_id)}, <DateText value={x.created_at} time />
              {x.assignee_id && x === n ? `. Assigned to ${email(x.assignee_id)}` : ""}
            </p>
          </li>
        ))}
      </ol>
      {!locked && n.status !== "cleared" && (
        <form
          className="flex gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            if (!reply.trim()) return;
            create.mutate(
              { thread_id: n.thread_id, text: reply.trim() },
              { onSuccess: () => setReply(""), onError: (er) => toast.error(errText(er)) },
            );
          }}
        >
          <Input value={reply} onChange={(e) => setReply(e.target.value)} placeholder="Reply" aria-label="Reply" />
          <Button type="submit" size="md" disabled={!reply.trim()} loading={create.isPending}>
            Reply
          </Button>
        </form>
      )}
    </li>
  );
}

function Notes() {
  const { id, locked } = useEngagementCtx();
  const [status, setStatus] = React.useState("");
  const [type, setType] = React.useState("");
  const q = useReviewNotes(id, { status: status || undefined, object_type: type || undefined });
  const [open, setOpen] = React.useState(false);
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex gap-2">
          <FilterSelect label="Status" value={status} onChange={setStatus} options={enumOptions("noteStatus")} />
          <FilterSelect
            label="About"
            value={type}
            onChange={setType}
            options={OBJECT_TYPES.map((t) => ({ value: t, label: humanize(t) }))}
          />
        </div>
        {!locked && (
          <Button variant="primary" onClick={() => setOpen(true)}>
            <MessageSquarePlus /> Add note
          </Button>
        )}
      </div>
      {q.error ? (
        <ErrorPanel error={q.error} />
      ) : !q.data ? (
        <Skeleton className="h-40 w-full" />
      ) : q.data.length === 0 ? (
        <p className="text-body text-muted">No review notes.</p>
      ) : (
        <ul className="flex flex-col gap-3">
          {q.data.map((n) => (
            <Thread key={n.id} n={n} />
          ))}
        </ul>
      )}
      <NewNoteDialog open={open} onOpenChange={setOpen} />
    </div>
  );
}

export default function ReviewRoutes() {
  const { id } = useEngagementCtx();
  return (
    <EPage
      title="Review and sign-off"
      subtitle="Prepare and review each procedure, clear the review notes, then send for review and sign off."
      wide
    >
      <LinkTabs
        tabs={[
          { to: `/e/${id}/review`, label: "Sign-off", end: true },
          { to: `/e/${id}/review/notes`, label: "Review notes" },
        ]}
      />
      <Routes>
        <Route index element={<Dashboard />} />
        <Route path="notes" element={<Notes />} />
      </Routes>
    </EPage>
  );
}

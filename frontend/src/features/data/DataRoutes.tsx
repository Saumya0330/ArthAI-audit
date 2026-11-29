import * as React from "react";
import { Link, Route, Routes, useNavigate, useParams } from "react-router-dom";
import type { ColumnDef } from "@tanstack/react-table";
import { toast } from "sonner";
import { ApiError } from "@/api/errors";
import type { IngestionJob, Issue, Json, Snapshot, UploadListItem } from "@/api/types";
import { Button } from "@/components/ui/button";
import { LinkTabs } from "@/components/ui/tabs";
import { Panel, Skeleton } from "@/components/ui/misc";
import { Field, NativeSelect, Textarea } from "@/components/ui/form-controls";
import { Dialog, DialogContent, DialogFooter } from "@/components/ui/overlay";
import { DataTable } from "@/components/data/DataTable";
import { AuditTick, Chip, DateText, EnumChip } from "@/components/data/display";
import { KeyValue } from "@/components/data/KeyValue";
import { FilterSelect } from "@/components/data/filters";
import { Banner, ErrorPanel, PageError } from "@/components/feedback/feedback";
import { ConfirmDialog } from "@/components/overlays/ConfirmDialog";
import { enumOptions, ISSUE_TITLES } from "@/lib/enums";
import { formatBytes, formatCount, formatDate, formatMoney, humanize } from "@/lib/format";

import { EPage } from "@/features/engagement/EPage";
import { useEngagementCtx } from "@/features/engagement/context";
import { TallyInstructions, TallyUploader, JobProgress } from "./components";
import {
  TERMINAL_JOB,
  useActivateSnapshot,
  useDisposition,
  useIngest,
  useIssues,
  useJob,
  useJobReport,
  useJobs,
  useSnapshotDiff,
  useSnapshots,
  useUploads,
} from "./api";

function DataTabs() {
  const { id } = useEngagementCtx();
  return (
    <LinkTabs
      tabs={[
        { to: `/e/${id}/data`, label: "Uploads", end: true },
        { to: `/e/${id}/data/snapshots`, label: "Snapshots" },
      ]}
    />
  );
}

// ------------------------------------------------------------------ uploads + jobs
function UploadsPage() {
  const { id, locked } = useEngagementCtx();
  const navigate = useNavigate();
  const [offset, setOffset] = React.useState(0);
  const uploads = useUploads(id, { limit: 20, offset });
  const jobs = useJobs(id, { limit: 20 });
  const ingest = useIngest(id);
  const [force, setForce] = React.useState<UploadListItem | null>(null);

  const startIngest = (u: UploadListItem, f = false) =>
    ingest.mutate(
      { fileId: u.file_id, force: f },
      {
        onSuccess: (r) => {
          toast.success("Ingestion started");
          navigate(`/e/${id}/data/jobs/${r.job_id}`);
        },
        onError: (e) => {
          if (e instanceof ApiError && e.status === 409 && /already (been )?ingested/i.test(e.detail)) setForce(u);
          else if (e instanceof ApiError && e.status === 409 && /in progress/i.test(e.detail) && u.latest_job)
            navigate(`/e/${id}/data/jobs/${u.latest_job.id}`);
          else toast.error(e instanceof ApiError ? e.detail : "Could not start ingestion");
        },
      },
    );

  const columns = React.useMemo<ColumnDef<UploadListItem, unknown>[]>(
    () => [
      {
        header: "File",
        id: "file",
        meta: { fixed: true },
        cell: ({ row }) => <span className="font-medium">{row.original.filename}</span>,
      },
      { header: "Size", id: "size", meta: { align: "right" }, cell: ({ row }) => formatBytes(row.original.size_bytes) },
      { header: "Uploaded", id: "at", cell: ({ row }) => <DateText value={row.original.uploaded_at} time /> },
      {
        header: "Status",
        id: "status",
        cell: ({ row }) => <EnumChip table="sourceFileStatus" value={row.original.status} />,
      },
      {
        header: "Latest check",
        id: "job",
        cell: ({ row }) =>
          row.original.latest_job ? (
            <span className="flex items-center gap-1.5">
              <EnumChip table="ingestionJobStatus" value={row.original.latest_job.status} />
              {row.original.latest_job.gate_result && (
                <EnumChip table="gateResult" value={row.original.latest_job.gate_result} />
              )}
            </span>
          ) : (
            <span className="text-meta text-muted">Not ingested</span>
          ),
      },
      {
        header: "",
        id: "actions",
        meta: { fixed: true, align: "right" },
        cell: ({ row }) => {
          const u = row.original;
          return (
            <span className="inline-flex gap-1">
              {u.latest_job && (
                <Button size="sm" variant="subtle" onClick={() => navigate(`/e/${id}/data/jobs/${u.latest_job!.id}`)}>
                  View report
                </Button>
              )}
              {!locked && u.status !== "ingesting" && (
                <Button size="sm" variant="subtle" onClick={() => (u.latest_job ? setForce(u) : startIngest(u))}>
                  {u.latest_job ? "Re-ingest" : "Ingest"}
                </Button>
              )}
            </span>
          );
        },
      },
    ],
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [locked, id],
  );

  const jobColumns = React.useMemo<ColumnDef<IngestionJob, unknown>[]>(
    () => [
      { header: "Started", id: "started", cell: ({ row }) => <DateText value={row.original.started_at} time /> },
      {
        header: "Status",
        id: "status",
        cell: ({ row }) => <EnumChip table="ingestionJobStatus" value={row.original.status} />,
      },
      {
        header: "Result",
        id: "gate",
        cell: ({ row }) =>
          row.original.gate_result ? (
            <EnumChip table="gateResult" value={row.original.gate_result} />
          ) : (
            <span className="text-muted">–</span>
          ),
      },
      {
        header: "Vouchers",
        id: "vouchers",
        meta: { align: "right" },
        cell: ({ row }) => formatCount(row.original.counts?.voucher ?? null),
      },
      {
        header: "Parser",
        id: "parser",
        cell: ({ row }) => <span className="text-meta text-muted">{row.original.adapter_profile}</span>,
      },
    ],
    [],
  );

  return (
    <div className="flex flex-col gap-6">
      <TallyInstructions />
      {!locked && (
        <Panel
          title="Upload a Tally export"
          description="XML or JSON, up to 500 MB. Each upload is checked and becomes a snapshot you can activate."
        >
          <TallyUploader engagementId={id} />
        </Panel>
      )}
      <section className="flex flex-col gap-2">
        <h2 className="text-section font-medium text-ink">Uploads</h2>
        <DataTable
          caption="Uploaded files"
          columns={columns}
          data={uploads.data?.items}
          loading={uploads.isLoading}
          error={uploads.error}
          rowId={(r) => r.file_id}
          paging={uploads.data ? { total: uploads.data.total, limit: 20, offset, onChange: setOffset } : undefined}
          emptyTitle="Nothing uploaded yet"
          emptyBody="Upload the Tally export above."
          hideToolbar
          maxHeight="none"
        />
      </section>
      <section className="flex flex-col gap-2">
        <h2 className="text-section font-medium text-ink">Ingestion jobs</h2>
        <DataTable
          caption="Ingestion jobs"
          columns={jobColumns}
          data={jobs.data?.items}
          loading={jobs.isLoading}
          rowId={(r) => r.id}
          onRowClick={(r) => navigate(`/e/${id}/data/jobs/${r.id}`)}
          emptyTitle="No jobs yet"
          hideToolbar
          maxHeight="none"
        />
      </section>
      <ConfirmDialog
        open={!!force}
        onOpenChange={(o) => !o && setForce(null)}
        title={`Re-ingest ${force?.filename ?? "file"}?`}
        description="It was ingested before. Re-ingesting builds a new snapshot; the active one stays until you activate the new one."
        confirmLabel="Re-ingest"
        typed="re-ingest"
        loading={ingest.isPending}
        onConfirm={() => {
          if (force) startIngest(force, true);
          setForce(null);
        }}
      />
    </div>
  );
}

// ------------------------------------------------------------------ job report + issues
function Kpi({ label, value, extra }: { label: string; value: React.ReactNode; extra?: React.ReactNode }) {
  return (
    <div className="flex flex-col gap-1 px-4 py-3">
      <dt className="text-meta text-muted">{label}</dt>
      <dd className="tabular flex items-center gap-2 text-section font-medium text-ink">
        {value}
        {extra}
      </dd>
    </div>
  );
}

function DispositionDialog({
  open,
  onOpenChange,
  count,
  blocking,
  onSubmit,
  loading,
  error,
}: {
  open: boolean;
  onOpenChange: (o: boolean) => void;
  count: number;
  blocking: boolean;
  onSubmit: (d: string, note: string) => void;
  loading?: boolean;
  error?: string | null;
}) {
  const [d, setD] = React.useState("acknowledged");
  const [note, setNote] = React.useState("");
  React.useEffect(() => {
    if (open) {
      setD("acknowledged");
      setNote("");
    }
  }, [open]);
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent title={`Disposition ${count} issue${count === 1 ? "" : "s"}`} size="sm">
        <div className="flex flex-col gap-4">
          <Field label="Disposition" htmlFor="disp">
            <NativeSelect id="disp" value={d} onChange={(e) => setD(e.target.value)}>
              <option value="acknowledged">Acknowledge</option>
              {!blocking && <option value="waived">Waive</option>}
              <option value="needs_fix">Needs fix</option>
            </NativeSelect>
          </Field>
          {blocking && (
            <p className="text-meta text-muted">Blocking issues cannot be waived; fix the source data and re-ingest.</p>
          )}
          <Field label="Note" htmlFor="disp-note">
            <Textarea id="disp-note" value={note} onChange={(e) => setNote(e.target.value)} rows={3} />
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
          <Button variant="primary" loading={loading} onClick={() => onSubmit(d, note)}>
            Save disposition
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function JobPage() {
  const { jobId = "" } = useParams();
  const { id, locked } = useEngagementCtx();
  const job = useJob(jobId);
  const done = !!job.data && TERMINAL_JOB.has(job.data.status);
  const report = useJobReport(jobId, done);
  const [sev, setSev] = React.useState<string>("");
  const [code, setCode] = React.useState<string>("");
  const issues = useIssues(jobId, { severity: sev || undefined, code: code || undefined });
  const { one, bulk } = useDisposition(id, jobId);
  const snaps = useSnapshots(id);
  const activate = useActivateSnapshot(id);
  const [selected, setSelected] = React.useState<Set<string>>(new Set());
  const [dispFor, setDispFor] = React.useState<Issue[] | null>(null);
  const [dispErr, setDispErr] = React.useState<string | null>(null);
  const [activateOpen, setActivateOpen] = React.useState(false);

  const snap = snaps.data?.find((s) => s.job_id === jobId);
  const current = snaps.data?.find((s) => s.is_active);
  const canActivate = snap && !snap.is_active && (snap.status === "ready" || snap.status === "ready_with_warnings");

  const columns = React.useMemo<ColumnDef<Issue, unknown>[]>(
    () => [
      {
        header: "Severity",
        id: "sev",
        cell: ({ row }) => <EnumChip table="issueSeverity" value={row.original.severity} />,
      },
      {
        header: "Check",
        id: "code",
        cell: ({ row }) => (
          <div className="py-1">
            <div className="font-medium">{row.original.code}</div>
            <div className="text-meta text-muted">{ISSUE_TITLES[row.original.code] ?? ""}</div>
          </div>
        ),
      },
      {
        header: "Message",
        id: "msg",
        cell: ({ row }) => <span className="block max-w-md whitespace-normal py-1">{row.original.message}</span>,
      },
      {
        header: "Context",
        id: "ctx",
        cell: ({ row }) =>
          row.original.context && Object.keys(row.original.context).length ? (
            <KeyValue data={row.original.context} className="py-1" />
          ) : (
            <span className="text-muted">–</span>
          ),
      },
      {
        header: "Disposition",
        id: "disp",
        cell: ({ row }) =>
          row.original.disposition ? (
            <div className="py-1">
              <EnumChip table="issueDisposition" value={row.original.disposition} />
              {row.original.disposition_note && (
                <p className="mt-0.5 max-w-[14rem] text-meta text-muted">{row.original.disposition_note}</p>
              )}
            </div>
          ) : !locked ? (
            <Button size="sm" variant="subtle" onClick={() => setDispFor([row.original])}>
              Disposition
            </Button>
          ) : (
            <span className="text-muted">–</span>
          ),
      },
    ],
    [locked],
  );

  if (job.error) return <PageError error={job.error} onRetry={() => void job.refetch()} />;
  const j = job.data;
  const ct = (report.data?.control_totals ?? {}) as Record<string, Json>;
  const pvs = (ct.parsed_vs_stored ?? {}) as Record<string, [number, number]>;
  const byType = (ct.voucher_by_type ?? {}) as Record<string, number>;
  const drByType = (ct.debit_by_type ?? {}) as Record<string, string>;
  const crByType = (ct.credit_by_type ?? {}) as Record<string, string>;
  const knownKeys = new Set([
    "voucher_by_type",
    "debit_by_type",
    "credit_by_type",
    "parsed_vs_stored",
    "total_debit",
    "total_credit",
    "tb_net",
    "tb_debit",
    "tb_credit",
    "voucher_normal",
    "voucher_cancelled",
    "voucher_optional",
    "voucher_post_dated",
    "voucher_out_of_period",
    "record_counts",
  ]);
  const otherTotals = Object.fromEntries(Object.entries(ct).filter(([k]) => !knownKeys.has(k))) as Record<string, Json>;
  const allSelected = (issues.data ?? []).filter((i) => selected.has(i.id));

  const submitDisposition = (d: string, note: string) => {
    if (!dispFor) return;
    setDispErr(null);
    if (dispFor.length === 1)
      one.mutate(
        { issueId: dispFor[0].id, disposition: d, note: note || undefined },
        {
          onSuccess: () => {
            toast.success("Disposition saved");
            setDispFor(null);
          },
          onError: (e) => setDispErr(e instanceof ApiError ? e.detail : String(e)),
        },
      );
    else
      bulk.mutate(
        { issue_ids: dispFor.map((i) => i.id), disposition: d, note: note || undefined },
        {
          onSuccess: (r) => {
            const failed = r.results.filter((x) => !x.ok);
            if (failed.length)
              toast.warning(`${r.results.length - failed.length} saved, ${failed.length} not saved`, {
                description: failed[0]?.detail ?? undefined,
              });
            else toast.success(`${r.results.length} issues dispositioned`);
            setSelected(new Set());
            setDispFor(null);
          },
          onError: (e) => setDispErr(e instanceof ApiError ? e.detail : String(e)),
        },
      );
  };

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <Link to={`/e/${id}/data`} className="text-body text-ink-blue hover:underline">
            Tally data
          </Link>
          <span className="text-muted">/</span>
          <span className="text-body text-ink">Ingestion report</span>
        </div>
        {j && (
          <div className="flex items-center gap-2">
            {j.gate_result && <EnumChip table="gateResult" value={j.gate_result} />}
            <EnumChip table="ingestionJobStatus" value={j.status} />
          </div>
        )}
      </div>
      {!j ? (
        <Skeleton className="h-24 w-full" />
      ) : !done ? (
        <Panel title="Checking the file">
          <JobProgress job={j} />
        </Panel>
      ) : null}

      {done && snap && (
        <Banner
          tone={snap.is_active ? "ok" : j?.gate_result === "fail" ? "danger" : "info"}
          title={
            snap.is_active
              ? `Snapshot #${snap.snapshot_no} is the data used for the audit`
              : j?.gate_result === "fail"
                ? "This file failed the checks"
                : `Snapshot #${snap.snapshot_no} is ready`
          }
          action={
            canActivate && !locked ? (
              <Button variant="primary" size="sm" onClick={() => setActivateOpen(true)}>
                Activate snapshot
              </Button>
            ) : undefined
          }
        >
          {snap.is_active
            ? "Procedures read this snapshot."
            : j?.gate_result === "fail"
              ? "Fix the blocking issues in Tally and upload a new export."
              : `Activate it to use this file for the audit${current ? ` instead of snapshot #${current.snapshot_no}` : ""}.`}
        </Banner>
      )}

      {report.data && (
        <>
          <dl className="grid grid-cols-2 divide-x divide-y divide-rule rounded-panel border border-rule bg-surface md:grid-cols-4 md:divide-y-0">
            <Kpi label="Vouchers" value={formatCount(report.data.counts.voucher ?? 0)} />
            <Kpi label="Total debit" value={`₹${formatMoney(String(ct.total_debit ?? "0"))}`} />
            <Kpi label="Total credit" value={`₹${formatMoney(String(ct.total_credit ?? "0"))}`} />
            <Kpi
              label="Trial balance net"
              value={formatMoney(String(ct.tb_net ?? "–"))}
              extra={
                String(ct.tb_net) === "0.00" ? (
                  <AuditTick label="Balanced" />
                ) : (
                  <Chip tone="danger">Out of balance</Chip>
                )
              }
            />
          </dl>
          <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
            <Panel title="Vouchers by type" bodyClassName="p-0">
              <table className="w-full text-table">
                <caption className="sr-only">Vouchers by type</caption>
                <thead className="bg-sunk text-meta text-muted">
                  <tr>
                    <th className="h-8 px-4 text-left font-medium">Type</th>
                    <th className="px-4 text-right font-medium">Count</th>
                    <th className="px-4 text-right font-medium">Dr</th>
                    <th className="px-4 text-right font-medium">Cr</th>
                  </tr>
                </thead>
                <tbody>
                  {Object.entries(byType).map(([t, n]) => (
                    <tr key={t} className="h-row border-t border-rule">
                      <td className="px-4 text-ink">{t}</td>
                      <td className="num px-4">{formatCount(n)}</td>
                      <td className="num px-4">{formatMoney(drByType[t], { zero: "–" })}</td>
                      <td className="num px-4">{formatMoney(crByType[t], { zero: "–" })}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Panel>
            <Panel title="Voucher status">
              <dl className="grid grid-cols-2 gap-y-1.5 text-body">
                {[
                  "voucher_normal",
                  "voucher_cancelled",
                  "voucher_optional",
                  "voucher_post_dated",
                  "voucher_out_of_period",
                ].map((k) => (
                  <React.Fragment key={k}>
                    <dt className="text-muted">{humanize(k.replace("voucher_", ""))}</dt>
                    <dd className="tabular text-right text-ink">{formatCount(Number(ct[k] ?? 0))}</dd>
                  </React.Fragment>
                ))}
              </dl>
              <h3 className="mb-1 mt-5 text-meta font-medium text-muted">Parsed against stored</h3>
              <ul className="flex flex-wrap gap-1.5">
                {Object.entries(pvs).map(([k, [a, b]]) => (
                  <li key={k}>
                    <Chip tone={a === b ? "neutral" : "danger"} icon={a !== b}>
                      {humanize(k)} {a}/{b}
                    </Chip>
                  </li>
                ))}
              </ul>
            </Panel>
          </div>
          <Panel title="Other control totals">
            <KeyValue data={otherTotals} />
            {report.data.duration_seconds !== null && (
              <p className="mt-3 text-meta text-muted">Checked in {report.data.duration_seconds.toFixed(1)} s.</p>
            )}
          </Panel>
        </>
      )}
      {report.error && <ErrorPanel error={report.error} />}

      {done && (
        <section className="flex flex-col gap-2">
          <div className="flex flex-wrap items-center gap-3">
            <h2 className="text-section font-medium text-ink">Issues</h2>
            {report.data && (
              <span className="flex gap-1.5">
                {(["blocking", "warning", "info"] as const).map((s) => (
                  <button key={s} onClick={() => setSev(s)}>
                    <EnumChip table="issueSeverity" value={s} className="cursor-pointer" />
                    <span className="tabular ml-1 text-meta text-muted">{report.data!.issue_summary[s]}</span>
                  </button>
                ))}
              </span>
            )}
          </div>
          <DataTable
            caption="Ingestion issues"
            columns={columns}
            data={issues.data}
            loading={issues.isLoading}
            error={issues.error}
            rowId={(r) => r.id}
            selection={locked ? undefined : { selected, onChange: setSelected, isSelectable: (r) => !r.disposition }}
            emptyTitle={sev || code ? "No issues match these filters" : "No issues"}
            toolbar={
              <>
                <FilterSelect label="Severity" value={sev} onChange={setSev} options={enumOptions("issueSeverity")} />
                <FilterSelect
                  label="Check"
                  value={code}
                  onChange={setCode}
                  options={Object.entries(ISSUE_TITLES).map(([c, t]) => ({ value: c, label: `${c} ${t}` }))}
                />
                {allSelected.length > 0 && (
                  <Button size="sm" variant="primary" onClick={() => setDispFor(allSelected)}>
                    Disposition {allSelected.length} selected
                  </Button>
                )}
              </>
            }
            maxHeight="70vh"
          />
        </section>
      )}

      <DispositionDialog
        open={!!dispFor}
        onOpenChange={(o) => !o && setDispFor(null)}
        count={dispFor?.length ?? 0}
        blocking={!!dispFor?.some((i) => i.severity === "blocking")}
        onSubmit={submitDisposition}
        loading={one.isPending || bulk.isPending}
        error={dispErr}
      />
      {snap && (
        <ConfirmDialog
          open={activateOpen}
          onOpenChange={setActivateOpen}
          title={`Activate snapshot #${snap.snapshot_no}?`}
          description={
            current
              ? `This replaces snapshot #${current.snapshot_no} as the data used for the audit.`
              : "This becomes the data used for the audit."
          }
          confirmLabel="Activate snapshot"
          loading={activate.isPending}
          error={activate.error instanceof ApiError ? activate.error.detail : null}
          onConfirm={() =>
            activate.mutate(snap.id, {
              onSuccess: () => {
                toast.success(`Snapshot #${snap.snapshot_no} activated`);
                setActivateOpen(false);
              },
            })
          }
        />
      )}
    </div>
  );
}

// ------------------------------------------------------------------ snapshots
function SnapshotsPage() {
  const { id, locked } = useEngagementCtx();
  const snaps = useSnapshots(id);
  const activate = useActivateSnapshot(id);
  const [confirm, setConfirm] = React.useState<Snapshot | null>(null);
  const [a, setA] = React.useState<string>("");
  const [b, setB] = React.useState<string>("");
  const diff = useSnapshotDiff(a || null, b || null);
  const current = snaps.data?.find((s) => s.is_active);

  const columns = React.useMemo<ColumnDef<Snapshot, unknown>[]>(
    () => [
      {
        header: "Snapshot",
        id: "no",
        cell: ({ row }) => <span className="tabular font-medium">#{row.original.snapshot_no}</span>,
      },
      {
        header: "Status",
        id: "status",
        cell: ({ row }) => <EnumChip table="snapshotStatus" value={row.original.status} />,
      },
      {
        header: "In use",
        id: "active",
        cell: ({ row }) =>
          row.original.is_active ? <AuditTick label="Active" /> : <span className="text-muted">–</span>,
      },
      { header: "Created", id: "created", cell: ({ row }) => <DateText value={row.original.created_at} time /> },
      {
        header: "Report",
        id: "job",
        cell: ({ row }) => (
          <Link to={`/e/${id}/data/jobs/${row.original.job_id}`} className="text-ink-blue hover:underline">
            Open
          </Link>
        ),
      },
      {
        header: "",
        id: "act",
        meta: { fixed: true, align: "right" },
        cell: ({ row }) =>
          !locked &&
          !row.original.is_active &&
          (row.original.status === "ready" || row.original.status === "ready_with_warnings") ? (
            <Button size="sm" onClick={() => setConfirm(row.original)}>
              Activate
            </Button>
          ) : null,
      },
    ],
    [id, locked],
  );

  const options = (snaps.data ?? []).map((s) => ({
    value: s.id,
    label: `#${s.snapshot_no} (${formatDate(s.created_at)})`,
  }));
  return (
    <div className="flex flex-col gap-6">
      <DataTable
        caption="Snapshots"
        columns={columns}
        data={snaps.data}
        loading={snaps.isLoading}
        error={snaps.error}
        rowId={(r) => r.id}
        emptyTitle="No snapshots yet"
        emptyBody="Each successful ingestion creates one."
        hideToolbar
        maxHeight="none"
      />
      <Panel
        title="Compare two snapshots"
        description="Vouchers are compared by Tally GUID and alter ID; the second is compared against the first."
      >
        <div className="flex flex-wrap items-end gap-3">
          <Field label="From" htmlFor="snap-a">
            <NativeSelect id="snap-a" value={a} onChange={(e) => setA(e.target.value)} className="w-56">
              <option value="">Choose</option>
              {options.map((o) => (
                <option key={o.value} value={o.value}>
                  {o.label}
                </option>
              ))}
            </NativeSelect>
          </Field>
          <Field label="To" htmlFor="snap-b">
            <NativeSelect id="snap-b" value={b} onChange={(e) => setB(e.target.value)} className="w-56">
              <option value="">Choose</option>
              {options.map((o) => (
                <option key={o.value} value={o.value}>
                  {o.label}
                </option>
              ))}
            </NativeSelect>
          </Field>
        </div>
        {diff.error && <ErrorPanel error={diff.error} className="mt-4" />}
        {diff.data && (
          <div className="mt-5 flex flex-col gap-4">
            <dl className="grid grid-cols-3 divide-x divide-rule rounded-panel border border-rule">
              <Kpi label="Added" value={formatCount(diff.data.added_count)} />
              <Kpi label="Removed" value={formatCount(diff.data.removed_count)} />
              <Kpi label="Changed" value={formatCount(diff.data.changed_count)} />
            </dl>
            {(["added", "removed", "changed"] as const).map((k) =>
              diff.data![k].length ? (
                <details key={k} className="rounded-panel border border-rule">
                  <summary className="cursor-pointer px-3 py-2 text-body text-ink">
                    {humanize(k)} vouchers
                    {diff.data![`${k}_count`] > diff.data!.list_limit ? ` (first ${diff.data!.list_limit} shown)` : ""}
                  </summary>
                  <ul className="max-h-64 overflow-y-auto border-t border-rule px-3 py-2 text-meta">
                    {diff.data![k].map((x) => (
                      <li key={x.tally_guid} className="flex justify-between gap-3 py-0.5">
                        <span className="break-all text-ink">{x.tally_guid}</span>
                        <span className="tabular shrink-0 text-muted">
                          alter {x.alter_id_a ?? "–"} to {x.alter_id_b ?? "–"}
                        </span>
                      </li>
                    ))}
                  </ul>
                </details>
              ) : null,
            )}
          </div>
        )}
      </Panel>
      {confirm && (
        <ConfirmDialog
          open={!!confirm}
          onOpenChange={(o) => !o && setConfirm(null)}
          title={`Activate snapshot #${confirm.snapshot_no}?`}
          description={
            current
              ? `This replaces snapshot #${current.snapshot_no} as the data used for the audit.`
              : "This becomes the data used for the audit."
          }
          confirmLabel="Activate snapshot"
          loading={activate.isPending}
          error={activate.error instanceof ApiError ? activate.error.detail : null}
          onConfirm={() =>
            activate.mutate(confirm.id, {
              onSuccess: () => {
                toast.success(`Snapshot #${confirm.snapshot_no} activated`);
                setConfirm(null);
              },
            })
          }
        />
      )}
    </div>
  );
}

export default function DataRoutes() {
  return (
    <EPage
      title="Tally data"
      subtitle="Upload the Tally export, review the checks and choose which snapshot the audit uses."
      wide
    >
      <Routes>
        <Route
          index
          element={
            <>
              <DataTabs />
              <UploadsPage />
            </>
          }
        />
        <Route
          path="snapshots"
          element={
            <>
              <DataTabs />
              <SnapshotsPage />
            </>
          }
        />
        <Route path="jobs/:jobId" element={<JobPage />} />
      </Routes>
    </EPage>
  );
}

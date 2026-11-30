/** Exports (FRONTEND_PLAN §8.17): types with options, jobs, artefacts and the e-filing validation report. */
import * as React from "react";
import { Link } from "react-router-dom";
import { Download, ExternalLink } from "lucide-react";
import { toast } from "sonner";
import { ApiError } from "@/api/errors";
import { downloadFile, openFile } from "@/api/download";
import type { ExportJob, ValidationReport } from "@/api/types";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/form-controls";
import { Drawer } from "@/components/ui/overlay";
import { Panel, Skeleton } from "@/components/ui/misc";
import { Chip, DateText, EnumChip } from "@/components/data/display";
import { Banner, ErrorPanel, FixList } from "@/components/feedback/feedback";
import { EXPORT_TYPES } from "@/lib/enums";
import { encodeClause, formatBytes } from "@/lib/format";
import { EPage } from "@/features/engagement/EPage";
import { useEngagementCtx } from "@/features/engagement/context";
import type { GateFix } from "@/lib/gateFix";
import { TERMINAL_EXPORT, useExportJob, useExports, useStartExport } from "./api";

function ExportCard({ type }: { type: string }) {
  const { id, openRun } = useEngagementCtx();
  const start = useStartExport(id);
  const [allowStale, setAllowStale] = React.useState(false);
  const [htmlOnly, setHtmlOnly] = React.useState(false);
  const [incomplete, setIncomplete] = React.useState(false);
  const [err, setErr] = React.useState<ApiError | null>(null);
  const meta = EXPORT_TYPES[type];
  const run = () => {
    setErr(null);
    const options: Record<string, unknown> = {};
    if (allowStale) options.allow_stale = true;
    if (type.endsWith("_pdf") && htmlOnly) options.html_only = true;
    if (type === "form3cd_json" && incomplete) options.allow_incomplete = true;
    start.mutate(
      { type, options: Object.keys(options).length ? options : undefined },
      {
        onSuccess: (r) =>
          toast.success("Export started", {
            description: r.draft ? "Marked as a draft: some results are stale." : undefined,
          }),
        onError: (e) => (e instanceof ApiError ? setErr(e) : toast.error("Export failed")),
      },
    );
  };
  return (
    <div className="flex flex-col gap-3 rounded-panel border border-rule bg-surface p-4">
      <div>
        <h3 className="font-medium text-ink">{meta?.title ?? type}</h3>
        <p className="text-meta text-muted">{meta?.description}</p>
      </div>
      <div className="flex flex-col gap-1.5 text-body">
        <label className="flex items-center gap-2 text-ink">
          <Switch checked={allowStale} onCheckedChange={setAllowStale} /> Allow stale results
        </label>
        {allowStale && <p className="pl-11 text-meta text-muted">The file is watermarked “Draft — stale data”.</p>}
        {type.endsWith("_pdf") && (
          <>
            <label className="flex items-center gap-2 text-ink">
              <Switch checked={htmlOnly} onCheckedChange={setHtmlOnly} /> HTML only
            </label>
            <p className="pl-11 text-meta text-muted">Off gives a PDF file. On gives an HTML page instead.</p>
          </>
        )}
        {type === "form3cd_json" && (
          <label className="flex items-center gap-2 text-ink">
            <Switch checked={incomplete} onCheckedChange={setIncomplete} /> Allow an incomplete draft
          </label>
        )}
      </div>
      {type === "form3cd_json" && (
        <Banner tone="info" title="The e-filing file is not fully mapped yet">
          Several clause sections are not mapped to the utility's schema. The validation report lists them; open the
          file in the official utility to complete it.
        </Banner>
      )}
      {err && (
        <FixList
          error={err}
          engagementId={id}
          onAction={(f: GateFix) => openRun(f.stageKey ? [f.stageKey] : undefined)}
        />
      )}
      <div className="mt-auto">
        <Button variant="primary" loading={start.isPending} onClick={run}>
          Export
        </Button>
      </div>
    </div>
  );
}

function ReportView({ report }: { report: ValidationReport }) {
  const { id } = useEngagementCtx();
  const sections: [string, React.ReactNode][] = [];
  if (report.schema_errors?.length)
    sections.push([
      "Schema errors",
      report.schema_errors.map((e, i) => (
        <li key={i}>
          <span className="text-ink">{e.message}</span> <span className="text-meta text-muted">{e.path}</span>
        </li>
      )),
    ]);
  if (report.row_problems?.length)
    sections.push([
      "Row problems",
      report.row_problems.map((p, i) => (
        <li key={i}>
          <Link to={`/e/${id}/tax/form3cd/clauses/${encodeClause(p.clause)}`} className="text-ink-blue hover:underline">
            Clause {p.clause}
          </Link>{" "}
          row {p.row}, {p.field}: {p.message}
        </li>
      )),
    ]);
  if (report.unresolved_clauses?.length)
    sections.push([
      "Unresolved clauses",
      report.unresolved_clauses.map((c) => (
        <li key={c.clause}>
          <Link to={`/e/${id}/tax/form3cd/clauses/${encodeClause(c.clause)}`} className="text-ink-blue hover:underline">
            {c.clause}
          </Link>{" "}
          {c.title}
        </li>
      )),
    ]);
  if (report.unmapped_clauses?.length)
    sections.push([
      "Clauses with data but no utility mapping yet",
      report.unmapped_clauses.map((c) => (
        <li key={c.clause}>
          {c.clause} {c.title}
        </li>
      )),
    ]);
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap gap-2">
        <Chip tone={report.valid ? "ok" : "danger"}>{report.valid ? "Schema valid" : "Schema invalid"}</Chip>
        <Chip tone={report.complete ? "ok" : "warn"}>{report.complete ? "Complete" : "Incomplete"}</Chip>
        {report.incomplete_draft && <Chip tone="warn">Incomplete draft</Chip>}
        {report.form && <Chip icon={false}>Form {report.form}</Chip>}
      </div>
      {report.note && <p className="text-body text-muted">{report.note}</p>}
      {sections.map(([t, items]) => (
        <section key={t}>
          <h3 className="mb-1 font-medium text-ink">{t}</h3>
          <ul className="flex flex-col gap-1 text-body text-muted">{items}</ul>
        </section>
      ))}
    </div>
  );
}

function JobRow({ job, onReport }: { job: ExportJob; onReport: (j: ExportJob) => void }) {
  const live = useExportJob(TERMINAL_EXPORT.has(job.status) ? undefined : job.id);
  const j = live.data ?? job;
  return (
    <li className="flex flex-col gap-2 px-4 py-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <span className="font-medium text-ink">{EXPORT_TYPES[j.type ?? ""]?.title ?? j.type ?? "Export"}</span>
          <EnumChip table="exportStatus" value={j.status} />
          {j.draft && <Chip tone="warn">Draft — stale data</Chip>}
        </div>
        <span className="text-meta text-muted">
          <DateText value={j.queued_at} time />
        </span>
      </div>
      {j.error && <p className="text-body text-danger">{j.error}</p>}
      {j.validation_report && (
        <div>
          <Button size="sm" variant="subtle" onClick={() => onReport(j)}>
            Validation report
          </Button>
        </div>
      )}
      {j.artifacts.length > 0 && (
        <ul className="flex flex-col gap-1">
          {j.artifacts.map((a) => (
            <li
              key={a.id}
              className="flex flex-wrap items-center justify-between gap-2 rounded-input bg-sunk/50 px-3 py-1.5"
            >
              <span className="min-w-0">
                <span className="block truncate text-body text-ink">{a.filename}</span>
                <span className="block text-meta text-muted">
                  {formatBytes(a.size_bytes)}, checksum {a.content_checksum.slice(0, 12)}
                  {a.superseded ? ", superseded" : ""}
                </span>
              </span>
              <span className="flex gap-2">
                {/.(html|pdf)$/i.test(a.filename) && (
                  <Button
                    size="sm"
                    variant="subtle"
                    onClick={() =>
                      openFile(`/api/v1/export-artifacts/${a.id}/download`, a.filename).catch(() =>
                        toast.error("The file could not be opened"),
                      )
                    }
                  >
                    <ExternalLink /> Open
                  </Button>
                )}
                <Button
                  size="sm"
                  onClick={() =>
                    downloadFile(`/api/v1/export-artifacts/${a.id}/download`, a.filename).catch(() =>
                      toast.error("The file could not be downloaded"),
                    )
                  }
                >
                  <Download /> Download
                </Button>
              </span>
            </li>
          ))}
        </ul>
      )}
    </li>
  );
}

export default function ExportsPage() {
  const { id } = useEngagementCtx();
  const q = useExports(id);
  const [report, setReport] = React.useState<ExportJob | null>(null);
  return (
    <EPage
      title="Exports"
      subtitle="Workpapers, statements, Form 3CD and the e-filing file, produced from the pinned results. Downloads stay available after sign-off."
      wide
    >
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-4">
        {Object.keys(EXPORT_TYPES).map((t) => (
          <ExportCard key={t} type={t} />
        ))}
      </div>
      <Panel title="Export jobs" bodyClassName="p-0">
        {q.error ? (
          <ErrorPanel error={q.error} className="m-4" />
        ) : !q.data ? (
          <Skeleton className="m-4 h-24" />
        ) : q.data.length === 0 ? (
          <p className="px-4 py-5 text-body text-muted">No exports yet.</p>
        ) : (
          <ul className="divide-y divide-rule">
            {q.data.map((j) => (
              <JobRow key={j.id} job={j} onReport={setReport} />
            ))}
          </ul>
        )}
      </Panel>
      <Drawer open={!!report} onOpenChange={(o) => !o && setReport(null)} title="E-filing validation report">
        {report?.validation_report && <ReportView report={report.validation_report} />}
      </Drawer>
    </EPage>
  );
}

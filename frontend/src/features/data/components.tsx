import * as React from "react";
import { Link } from "react-router-dom";
import { ChevronDown, FileUp, UploadCloud, X } from "lucide-react";
import { toast } from "sonner";
import { ApiError } from "@/api/errors";
import type { IngestionJob } from "@/api/types";
import { Button } from "@/components/ui/button";
import { Progress } from "@/components/ui/misc";
import { AuditTick, EnumChip, StatusGlyph } from "@/components/data/display";
import { ConfirmDialog } from "@/components/overlays/ConfirmDialog";
import { enumLabel } from "@/lib/enums";
import { formatBytes } from "@/lib/format";
import { cn } from "@/lib/utils";
import { JOB_STEPS, TERMINAL_JOB, uploadTally, useIngest, useInvalidateData, useJob } from "./api";

const MAX_BYTES = 500 * 1024 * 1024;

/** Drag-and-drop file picker with size display (FRONTEND_PLAN §4.5). */
export function FilePicker({
  onFile,
  accept = ".xml,.json",
  hint = "Tally XML or JSON export, up to 500 MB",
  disabled,
  file,
  onClear,
}: {
  onFile: (f: File) => void;
  accept?: string;
  hint?: string;
  disabled?: boolean;
  file?: File | null;
  onClear?: () => void;
}) {
  const [over, setOver] = React.useState(false);
  const input = React.useRef<HTMLInputElement>(null);
  const pick = (f: File | undefined) => {
    if (!f) return;
    if (f.size > MAX_BYTES) {
      toast.error(`${f.name} is ${formatBytes(f.size)}; the limit is 500 MB.`);
      return;
    }
    onFile(f);
  };
  if (file)
    return (
      <div className="flex items-center justify-between gap-3 rounded-panel border border-rule bg-surface px-4 py-3">
        <div className="flex min-w-0 items-center gap-3">
          <FileUp className="h-5 w-5 shrink-0 text-muted" />
          <div className="min-w-0">
            <p className="truncate font-medium text-ink">{file.name}</p>
            <p className="text-meta text-muted">{formatBytes(file.size)}</p>
          </div>
        </div>
        {onClear && !disabled && (
          <Button size="icon-sm" variant="subtle" aria-label="Remove file" onClick={onClear}>
            <X />
          </Button>
        )}
      </div>
    );
  return (
    <div
      role="button"
      tabIndex={0}
      aria-disabled={disabled}
      onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && input.current?.click()}
      onClick={() => !disabled && input.current?.click()}
      onDragOver={(e) => {
        e.preventDefault();
        setOver(true);
      }}
      onDragLeave={() => setOver(false)}
      onDrop={(e) => {
        e.preventDefault();
        setOver(false);
        if (!disabled) pick(e.dataTransfer.files?.[0]);
      }}
      className={cn(
        "flex cursor-pointer flex-col items-center justify-center gap-2 rounded-panel border border-dashed px-6 py-8 text-center transition-colors",
        over ? "border-ink-blue bg-ink-blue/5" : "border-muted/40 bg-surface hover:bg-sunk/50",
        disabled && "cursor-not-allowed opacity-60",
      )}
    >
      <UploadCloud className="h-6 w-6 text-muted" />
      <p className="text-body text-ink">
        <span className="font-medium text-ink-blue">Choose a file</span> or drop it here
      </p>
      <p className="text-meta text-muted">{hint}</p>
      <input
        ref={input}
        type="file"
        accept={accept}
        className="sr-only"
        onChange={(e) => {
          pick(e.target.files?.[0]);
          e.target.value = "";
        }}
      />
    </div>
  );
}

/** Ingestion status stepper. */
export function JobProgress({ job }: { job: IngestionJob }) {
  const failed = job.status === "failed";
  const idx = JOB_STEPS.indexOf(job.status as (typeof JOB_STEPS)[number]);
  return (
    <ol className="flex flex-wrap items-center gap-x-1 gap-y-2" aria-label="Ingestion progress">
      {JOB_STEPS.slice(1).map((s, i) => {
        const step = i + 1;
        const state = failed
          ? step <= Math.max(idx, 1)
            ? "attention"
            : "todo"
          : idx > step || job.status === "completed"
            ? "done"
            : idx === step
              ? "running"
              : "todo";
        return (
          <li key={s} className="flex items-center gap-1.5">
            <StatusGlyph
              state={state === "attention" && step < Math.max(idx, 1) ? "done" : state}
              className="h-3.5 w-3.5"
            />
            <span className={cn("text-meta", state === "todo" ? "text-muted" : "text-ink")}>
              {enumLabel("ingestionJobStatus", s)}
            </span>
            {step < JOB_STEPS.length - 1 && <span className="mx-1 h-px w-4 bg-rule" aria-hidden />}
          </li>
        );
      })}
    </ol>
  );
}

/** Tally export instructions (contract §8). */
export function TallyInstructions({ defaultOpen = false }: { defaultOpen?: boolean }) {
  const [open, setOpen] = React.useState(defaultOpen);
  return (
    <section className="rounded-panel border border-rule bg-surface">
      <button
        type="button"
        className="flex w-full items-center justify-between gap-2 px-4 py-2.5 text-left"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
      >
        <span className="font-medium text-ink">How to export from TallyPrime</span>
        <ChevronDown className={cn("h-4 w-4 text-muted transition-transform", open && "rotate-180")} />
      </button>
      {open && (
        <div className="border-t border-rule px-4 py-3">
          <ol className="flex max-w-prose list-decimal flex-col gap-1.5 pl-5 text-body text-ink">
            <li>Open the company in TallyPrime.</li>
            <li>
              Choose <em>Export</em> (Alt+E), then <em>Masters</em> and <em>Transactions</em> — or <em>All Masters</em>{" "}
              and <em>Day Book</em>.
            </li>
            <li>
              Set the format to <strong>XML (Data Interchange)</strong> or <strong>JSON</strong>.
            </li>
            <li>Set the period to the engagement's financial year.</li>
            <li>Export to a folder, then upload that file here.</li>
          </ol>
          <p className="mt-2 text-meta text-muted">
            One file per company per year. Exporting masters and vouchers together is preferred. Menu paths may differ
            slightly between TallyPrime releases.
          </p>
        </div>
      )}
    </section>
  );
}

/**
 * Upload → ingest → progress, inline. Handles the 409 cases of contract §4.3: an identical file
 * (offer re-ingest), already ingested (typed confirm to force), already in progress (poll).
 */
export function TallyUploader({
  engagementId,
  onJob,
  compact,
}: {
  engagementId: string;
  onJob?: (jobId: string) => void;
  compact?: boolean;
}) {
  const [file, setFile] = React.useState<File | null>(null);
  const [progress, setProgress] = React.useState<number | null>(null);
  const [error, setError] = React.useState<string | null>(null);
  const [jobId, setJobId] = React.useState<string | null>(null);
  const [forceFor, setForceFor] = React.useState<string | null>(null);
  const ingest = useIngest(engagementId);
  const inv = useInvalidateData();
  const job = useJob(jobId ?? undefined);
  const done = job.data && TERMINAL_JOB.has(job.data.status);

  React.useEffect(() => {
    if (done) inv(engagementId);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [done]);

  const startIngest = (fileId: string, force = false) => {
    ingest.mutate(
      { fileId, force },
      {
        onSuccess: (r) => {
          setJobId(r.job_id);
          onJob?.(r.job_id);
          toast.success("Ingestion started");
        },
        onError: (e) => {
          if (e instanceof ApiError && e.status === 409 && /already (been )?ingested/i.test(e.detail))
            setForceFor(fileId);
          else setError(e instanceof ApiError ? e.detail : String(e));
        },
      },
    );
  };

  const go = async () => {
    if (!file) return;
    setError(null);
    try {
      setProgress(0);
      const r = await uploadTally(engagementId, file, setProgress);
      setProgress(null);
      startIngest(r.file_id);
    } catch (e) {
      setProgress(null);
      if (e instanceof ApiError && e.status === 409) {
        setError(
          "This exact file was already uploaded for this engagement. Use Re-ingest on it in the uploads list, or export a fresh file.",
        );
      } else setError(e instanceof ApiError ? e.detail : String(e));
    }
  };

  if (jobId && job.data)
    return (
      <div className="flex flex-col gap-3 rounded-panel border border-rule bg-surface p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p className="font-medium text-ink">{file?.name ?? "Ingestion"}</p>
          <div className="flex items-center gap-2">
            {job.data.gate_result && <EnumChip table="gateResult" value={job.data.gate_result} />}
            <EnumChip table="ingestionJobStatus" value={job.data.status} />
          </div>
        </div>
        <JobProgress job={job.data} />
        {done && (
          <div className="flex flex-wrap items-center gap-3">
            {job.data.status === "completed" && job.data.gate_result === "pass" && (
              <span className="inline-flex items-center gap-1.5 text-body text-ink">
                <AuditTick /> All checks passed.
              </span>
            )}
            <Link to={`/e/${engagementId}/data/jobs/${jobId}`} className="text-body text-ink-blue hover:underline">
              {job.data.gate_result === "pass" ? "Open the report" : "Review issues"}
            </Link>
            {!compact && (
              <Button
                size="sm"
                variant="subtle"
                onClick={() => {
                  setJobId(null);
                  setFile(null);
                }}
              >
                Upload another file
              </Button>
            )}
          </div>
        )}
      </div>
    );

  return (
    <div className="flex flex-col gap-3">
      <FilePicker file={file} onFile={setFile} onClear={() => setFile(null)} disabled={progress !== null} />
      {progress !== null && (
        <div className="flex items-center gap-3">
          <Progress value={progress * 100} label="Upload progress" />
          <span className="tabular w-12 text-right text-meta text-muted">{Math.round(progress * 100)}%</span>
        </div>
      )}
      {error && (
        <p className="text-body text-danger" role="alert">
          {error}
        </p>
      )}
      {file && progress === null && (
        <div>
          <Button variant="primary" onClick={go} loading={ingest.isPending}>
            Upload and check
          </Button>
        </div>
      )}
      <ConfirmDialog
        open={!!forceFor}
        onOpenChange={(o) => !o && setForceFor(null)}
        title="Re-ingest this file?"
        description="It was ingested before. Re-ingesting builds a new snapshot; the current one stays until you activate the new one."
        confirmLabel="Re-ingest"
        typed="re-ingest"
        loading={ingest.isPending}
        onConfirm={() => {
          if (forceFor) startIngest(forceFor, true);
          setForceFor(null);
        }}
      />
    </div>
  );
}

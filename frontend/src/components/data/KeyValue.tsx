import * as React from "react";
import { ChevronRight } from "lucide-react";
import type { Json } from "@/api/types";
import { formatMoney, humanize } from "@/lib/format";
import { cn } from "@/lib/utils";

const MONEYISH = /^-?\d+\.\d{2}$/;

function Scalar({ value }: { value: Json }) {
  if (value === null || value === undefined) return <span className="text-muted">–</span>;
  if (typeof value === "boolean") return <span>{value ? "Yes" : "No"}</span>;
  if (typeof value === "string" && MONEYISH.test(value)) {
    // decimal strings: Indian grouping by string manipulation, never as numbers
    return <span className="tabular">{formatMoney(value)}</span>;
  }
  return <span className="break-words">{String(value)}</span>;
}

/** Renders unknown JSON objects as label/value pairs; nested values are collapsible. */
export function KeyValue({
  data,
  className,
  depth = 0,
}: {
  data: Json | undefined;
  className?: string;
  depth?: number;
}) {
  if (data === null || data === undefined) return <span className="text-muted">–</span>;
  if (typeof data !== "object") return <Scalar value={data} />;
  if (Array.isArray(data)) {
    if (data.length === 0) return <span className="text-muted">None</span>;
    if (data.every((d) => typeof d !== "object" || d === null))
      return <span className="break-words">{data.map((d) => String(d)).join(", ")}</span>;
    return (
      <ol className="flex flex-col gap-1">
        {data.map((d, i) => (
          <li key={i} className="rounded-input border border-rule px-2 py-1">
            <KeyValue data={d} depth={depth + 1} />
          </li>
        ))}
      </ol>
    );
  }
  const entries = Object.entries(data);
  if (entries.length === 0) return <span className="text-muted">None</span>;
  return (
    <dl className={cn("grid grid-cols-[minmax(8rem,max-content)_1fr] gap-x-4 gap-y-1 text-table", className)}>
      {entries.map(([k, v]) => (
        <React.Fragment key={k}>
          <dt className="text-muted">{humanize(k)}</dt>
          <dd className="min-w-0 text-ink">
            {v !== null && typeof v === "object" ? <Nested value={v} depth={depth} /> : <Scalar value={v} />}
          </dd>
        </React.Fragment>
      ))}
    </dl>
  );
}

function Nested({ value, depth }: { value: Json; depth: number }) {
  const [open, setOpen] = React.useState(depth < 1);
  const size = Array.isArray(value) ? value.length : Object.keys(value as object).length;
  return (
    <div>
      <button
        type="button"
        className="inline-flex items-center gap-1 text-muted hover:text-ink"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
      >
        <ChevronRight className={cn("h-3 w-3 transition-transform", open && "rotate-90")} />
        {Array.isArray(value) ? `${size} item${size === 1 ? "" : "s"}` : `${size} field${size === 1 ? "" : "s"}`}
      </button>
      {open && (
        <div className="mt-1 border-l border-rule pl-3">
          <KeyValue data={value} depth={depth + 1} />
        </div>
      )}
    </div>
  );
}

export function JsonViewer({ data, className }: { data: unknown; className?: string }) {
  return (
    <pre
      className={cn(
        "max-h-[60vh] overflow-auto rounded-panel border border-rule bg-sunk p-3 text-meta leading-5 text-ink",
        className,
      )}
    >
      {JSON.stringify(data, null, 2)}
    </pre>
  );
}

/**
 * Engagement input editor generated from the input definition `type` (FRONTEND_PLAN §4.5):
 * text, enum, boolean, money, integer, percent, date, table (typed grid, no empty cells) and
 * file. Shows the value source, help, citations and a history drawer. Saves per field.
 */
import * as React from "react";
import { History, Plus, Trash2, Upload } from "lucide-react";
import { toast } from "sonner";
import { ApiError } from "@/api/errors";
import type { InputDefinition, InputValue, Json, JsonObject } from "@/api/types";
import { Button } from "@/components/ui/button";
import { Input, NativeSelect, Segmented, Switch, Textarea } from "@/components/ui/form-controls";
import { Drawer, Tooltip } from "@/components/ui/overlay";
import { Chip, DateText } from "@/components/data/display";
import { KeyValue } from "@/components/data/KeyValue";
import { formatBytes, formatMoney, humanize } from "@/lib/format";
import { cn } from "@/lib/utils";
import { uploadInputFile, useInputHistory, useSaveInput } from "@/features/engagement/api";

export interface ColumnSpec {
  name: string;
  type: string;
  options?: string[];
  label?: string;
}
type Row = Record<string, Json>;

const MONEY_RE = /^-?\d+(\.\d{1,2})?$/;
const PCT_RE = /^-?\d+(\.\d{1,4})?$/;

function optionList(def: InputDefinition): { value: string; label: string }[] {
  return (def.options ?? []).map((o) =>
    typeof o === "string"
      ? { value: o, label: o.length <= 4 ? o : humanize(o) }
      : { value: String(o.code ?? o.value), label: String(o.label ?? o.code ?? o.value) },
  );
}

export function columnsOf(def: InputDefinition, value?: Json): ColumnSpec[] {
  if (def.table_columns?.length)
    return def.table_columns.map((c) => ({
      name: String(c.name ?? c.key),
      type: c.type ?? "text",
      options: c.options,
      label: c.label,
    }));
  const v = value as JsonObject | null;
  if (v && Array.isArray(v.columns))
    return (v.columns as JsonObject[]).map((c) => ({
      name: String(c.name),
      type: String(c.type ?? "text"),
      options: c.options as string[] | undefined,
    }));
  return [{ name: "value", type: "text" }];
}

export function rowsOf(value: Json): Row[] {
  if (Array.isArray(value)) return value as Row[];
  if (value && typeof value === "object" && Array.isArray((value as JsonObject).rows))
    return (value as JsonObject).rows as Row[];
  return [];
}

/** Cell-level validation; tables cannot contain empty cells (contract §6I). */
export function validateCell(col: ColumnSpec, v: Json | undefined): string | null {
  const s = v === null || v === undefined ? "" : String(v).trim();
  if (s === "") return "Required";
  if (col.type === "money" && !MONEY_RE.test(s.replace(/,/g, ""))) return "Amount like 1250.00";
  if (col.type === "percent" && !PCT_RE.test(s)) return "Number like 12.5";
  if (col.type === "integer" && !/^-?\d+$/.test(s)) return "Whole number";
  if (col.type === "date" && !/^\d{4}-\d{2}-\d{2}$/.test(s)) return "Date";
  return null;
}

function coerceCell(col: ColumnSpec, v: Json | undefined): Json {
  const s = v === null || v === undefined ? "" : String(v).trim();
  if (col.type === "integer") return Number.parseInt(s, 10);
  if (col.type === "money") return s.replace(/,/g, "");
  return s;
}

function CellEditor({
  col,
  value,
  onChange,
  invalid,
  disabled,
  users,
}: {
  col: ColumnSpec;
  value: Json | undefined;
  onChange: (v: Json) => void;
  invalid: boolean;
  disabled?: boolean;
  users?: { id: string; email: string }[];
}) {
  const s = value === null || value === undefined ? "" : String(value);
  const cls = cn("h-7 min-w-[6rem] text-table", invalid && "border-danger");
  if (users && col.name === "user_id")
    return (
      <NativeSelect
        value={s}
        onChange={(e) => onChange(e.target.value)}
        className={cls}
        disabled={disabled}
        aria-invalid={invalid}
      >
        <option value="">Choose a person</option>
        {users.map((u) => (
          <option key={u.id} value={u.id}>
            {u.email}
          </option>
        ))}
      </NativeSelect>
    );
  if (col.type === "enum")
    return (
      <NativeSelect
        value={s}
        onChange={(e) => onChange(e.target.value)}
        className={cls}
        disabled={disabled}
        aria-invalid={invalid}
      >
        <option value="">Choose</option>
        {(col.options ?? []).map((o) => (
          <option key={o} value={o}>
            {o.length <= 4 ? o : humanize(o)}
          </option>
        ))}
      </NativeSelect>
    );
  return (
    <Input
      value={s}
      type={col.type === "date" ? "date" : "text"}
      inputMode={["money", "percent", "integer"].includes(col.type) ? "decimal" : undefined}
      onChange={(e) => onChange(e.target.value)}
      className={cn(cls, ["money", "percent", "integer"].includes(col.type) && "text-right tabular")}
      disabled={disabled}
      aria-invalid={invalid}
    />
  );
}

/** Editable grid for `table` inputs. Calls onSave with `{rows}`; empty cells block saving. */
export function TableEditor({
  columns,
  initialRows,
  onSave,
  saving,
  disabled,
  users,
  saveLabel = "Save table",
}: {
  columns: ColumnSpec[];
  initialRows: Row[];
  onSave: (rows: Row[]) => void;
  saving?: boolean;
  disabled?: boolean;
  users?: { id: string; email: string }[];
  saveLabel?: string;
}) {
  const [rows, setRows] = React.useState<Row[]>(initialRows);
  const [touched, setTouched] = React.useState(false);
  React.useEffect(() => {
    setRows(initialRows);
    setTouched(false);
  }, [initialRows]);
  const errors = rows.map((r) => columns.map((c) => validateCell(c, r[c.name])));
  const hasErrors = errors.some((r) => r.some(Boolean));
  const dirty = JSON.stringify(rows) !== JSON.stringify(initialRows);
  return (
    <div className="flex flex-col gap-2">
      <div className="overflow-x-auto rounded-panel border border-rule">
        <table className="w-full text-table">
          <thead className="bg-sunk">
            <tr>
              {columns.map((c) => (
                <th key={c.name} className="h-8 whitespace-nowrap px-2 text-left text-meta font-medium text-muted">
                  {users && c.name === "user_id" ? "Person" : (c.label ?? humanize(c.name))}
                </th>
              ))}
              <th className="w-8" aria-label="Actions" />
            </tr>
          </thead>
          <tbody>
            {rows.length === 0 && (
              <tr>
                <td colSpan={columns.length + 1} className="px-3 py-3 text-body text-muted">
                  No rows. {disabled ? "" : "Add one below."}
                </td>
              </tr>
            )}
            {rows.map((r, i) => (
              <tr key={i} className="border-t border-rule">
                {columns.map((c, j) => (
                  <td key={c.name} className="px-1.5 py-1 align-top">
                    <CellEditor
                      col={c}
                      value={r[c.name]}
                      users={users}
                      disabled={disabled}
                      invalid={touched && !!errors[i][j]}
                      onChange={(v) => setRows((prev) => prev.map((x, k) => (k === i ? { ...x, [c.name]: v } : x)))}
                    />
                    {touched && errors[i][j] && <p className="mt-0.5 text-meta text-danger">{errors[i][j]}</p>}
                  </td>
                ))}
                <td className="px-1 align-top">
                  {!disabled && (
                    <Button
                      size="icon-sm"
                      variant="subtle"
                      aria-label={`Remove row ${i + 1}`}
                      onClick={() => setRows((p) => p.filter((_, k) => k !== i))}
                    >
                      <Trash2 />
                    </Button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {!disabled && (
        <div className="flex items-center justify-between gap-2">
          <Button
            size="sm"
            variant="subtle"
            onClick={() => setRows((p) => [...p, Object.fromEntries(columns.map((c) => [c.name, ""]))])}
          >
            <Plus /> Add row
          </Button>
          <div className="flex items-center gap-2">
            {touched && hasErrors && <span className="text-meta text-danger">Fill every cell before saving.</span>}
            {dirty && (
              <Button size="sm" variant="ghost" onClick={() => setRows(initialRows)}>
                Discard
              </Button>
            )}
            <Button
              size="sm"
              variant="primary"
              disabled={!dirty}
              loading={saving}
              onClick={() => {
                setTouched(true);
                if (hasErrors) return;
                onSave(rows.map((r) => Object.fromEntries(columns.map((c) => [c.name, coerceCell(c, r[c.name])]))));
              }}
            >
              {saveLabel}
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}

function HistoryDrawer({
  engagementId,
  def,
  open,
  onOpenChange,
}: {
  engagementId: string;
  def: InputDefinition;
  open: boolean;
  onOpenChange: (o: boolean) => void;
}) {
  const q = useInputHistory(engagementId, def.key, open);
  return (
    <Drawer open={open} onOpenChange={onOpenChange} title={`History: ${def.label}`} subtitle={def.key}>
      {q.isLoading ? (
        <p className="text-muted">Loading…</p>
      ) : !q.data?.length ? (
        <p className="text-body text-muted">Never entered. The value shown is the default.</p>
      ) : (
        <ol className="flex flex-col gap-3">
          {q.data.map((h, i) => (
            <li key={i} className="rounded-panel border border-rule p-3">
              <div className="mb-2 flex items-center justify-between text-meta text-muted">
                <span>Version {h.version ?? i + 1}</span>
                <DateText value={h.entered_at} time />
              </div>
              <KeyValue data={{ value: h.value, note: h.note ?? null } as JsonObject} />
            </li>
          ))}
        </ol>
      )}
    </Drawer>
  );
}

function SourceChip({ source, required }: { source: string; required: boolean }) {
  if (source === "entered")
    return (
      <Chip tone="accent" icon={false}>
        Entered
      </Chip>
    );
  if (source === "missing")
    return required ? <Chip tone="danger">Missing</Chip> : <Chip icon={false}>Not entered</Chip>;
  if (source === "derived") return <Chip icon={false}>Derived</Chip>;
  return <Chip icon={false}>Default</Chip>;
}

/** One input: label, source, editor, save. */
export function InputField({
  engagementId,
  def,
  current,
  locked,
  highlight,
  users,
  compact,
  requiredFor,
}: {
  engagementId: string;
  def: InputDefinition;
  current: InputValue | undefined;
  locked?: boolean;
  highlight?: boolean;
  users?: { id: string; email: string }[];
  compact?: boolean;
  requiredFor?: string[];
}) {
  const save = useSaveInput(engagementId);
  const [historyOpen, setHistoryOpen] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const value = current?.value ?? null;
  const source = current?.source ?? "missing";
  const ref = React.useRef<HTMLDivElement>(null);

  React.useEffect(() => {
    if (highlight) ref.current?.scrollIntoView({ block: "center", behavior: "smooth" });
  }, [highlight]);

  const submit = (v: { value?: Json; file_id?: string }) => {
    setError(null);
    save.mutate(
      { key: def.key, ...v },
      {
        onSuccess: () => toast.success(`${def.label} saved`),
        onError: (e) =>
          setError(
            e instanceof ApiError
              ? [e.detail, ...e.fieldErrors.map((f) => f.message)]
                  .filter((x, i, a) => x && a.indexOf(x) === i)
                  .join(" ")
              : String(e),
          ),
      },
    );
  };

  return (
    <div
      ref={ref}
      id={`input-${def.key}`}
      className={cn(
        "flex flex-col gap-2 rounded-panel border border-rule bg-surface p-4 transition-shadow",
        highlight && "ring-2 ring-ink-blue",
      )}
    >
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="font-medium text-ink">{def.label}</h3>
            <SourceChip source={source} required={(def.required_for_stages?.length ?? 0) > 0} />
            {requiredFor?.length ? <Chip tone="warn">Needed to run {requiredFor.join(", ")}</Chip> : null}
          </div>
          <p className="text-meta text-muted">{def.key}</p>
        </div>
        <Tooltip content="Change history">
          <Button
            size="icon-sm"
            variant="subtle"
            aria-label={`History of ${def.label}`}
            onClick={() => setHistoryOpen(true)}
          >
            <History />
          </Button>
        </Tooltip>
      </div>
      {def.help && !compact && <p className="max-w-prose text-body text-muted">{def.help}</p>}
      <InputEditor
        def={def}
        value={value}
        source={source}
        disabled={locked}
        saving={save.isPending}
        onSubmit={submit}
        users={users}
        engagementId={engagementId}
      />
      {error && (
        <p className="text-body text-danger" role="alert">
          {error}
        </p>
      )}
      {current?.entered_at && (
        <p className="text-meta text-muted">
          Last saved <DateText value={current.entered_at} time />
          {current.note ? ` — ${current.note}` : ""}
        </p>
      )}
      {def.citations && def.citations.length > 0 && !compact && (
        <p className="text-meta text-muted">Reference: {def.citations.join(", ")}</p>
      )}
      <HistoryDrawer engagementId={engagementId} def={def} open={historyOpen} onOpenChange={setHistoryOpen} />
    </div>
  );
}

function scalarString(v: Json): string {
  if (v === null || v === undefined) return "";
  if (typeof v === "object") return JSON.stringify(v);
  return String(v);
}

export function InputEditor({
  def,
  value,
  source,
  disabled,
  saving,
  onSubmit,
  users,
  engagementId,
}: {
  def: InputDefinition;
  value: Json;
  source: string;
  disabled?: boolean;
  saving?: boolean;
  onSubmit: (v: { value?: Json; file_id?: string }) => void;
  users?: { id: string; email: string }[];
  engagementId: string;
}) {
  const [text, setText] = React.useState(scalarString(value));
  const [progress, setProgress] = React.useState<number | null>(null);
  React.useEffect(() => setText(scalarString(value)), [value]);
  const dirty = text !== scalarString(value) || source !== "entered";
  const initialRows = React.useMemo(() => rowsOf(value), [value]);

  switch (def.type) {
    case "table": {
      const columns = columnsOf(def, value);
      return (
        <TableEditor
          columns={columns}
          initialRows={initialRows}
          disabled={disabled}
          saving={saving}
          users={users}
          onSave={(rows) => onSubmit({ value: { rows } as Json })}
        />
      );
    }
    case "boolean":
      return (
        <label className="flex items-center gap-2 text-body text-ink">
          <Switch
            checked={value === true}
            disabled={disabled || saving}
            onCheckedChange={(v) => onSubmit({ value: v })}
          />
          {value === true ? "Yes" : "No"}
        </label>
      );
    case "enum": {
      const opts = optionList(def);
      if (opts.length <= 4 && opts.every((o) => o.label.length <= 16))
        return (
          <Segmented
            value={typeof value === "string" ? value : null}
            options={opts}
            disabled={disabled || saving}
            onChange={(v) => onSubmit({ value: v })}
            ariaLabel={def.label}
          />
        );
      return (
        <NativeSelect
          className="max-w-sm"
          value={typeof value === "string" ? value : ""}
          disabled={disabled || saving}
          onChange={(e) => e.target.value && onSubmit({ value: e.target.value })}
        >
          <option value="">Choose</option>
          {opts.map((o) => (
            <option key={o.value} value={o.value}>
              {o.label}
            </option>
          ))}
        </NativeSelect>
      );
    }
    case "file":
      return (
        <div className="flex flex-wrap items-center gap-3">
          <span className="text-body text-muted">
            {value ? `File on record (${scalarString(value).slice(0, 12)}…)` : "No file uploaded."}
          </span>
          {!disabled && (
            <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-input border border-rule bg-surface px-3 py-1.5 text-body text-ink hover:bg-sunk">
              <Upload className="h-4 w-4" />
              {progress !== null ? `Uploading ${Math.round(progress * 100)}%` : "Upload file"}
              <input
                type="file"
                className="sr-only"
                onChange={async (e) => {
                  const f = e.target.files?.[0];
                  e.target.value = "";
                  if (!f) return;
                  try {
                    setProgress(0);
                    const r = await uploadInputFile(engagementId, f, setProgress);
                    toast.success(`Uploaded ${f.name} (${formatBytes(r.size_bytes)})`);
                    onSubmit({ file_id: r.file_id });
                  } catch (err) {
                    toast.error(err instanceof ApiError ? err.detail : "Upload failed");
                  } finally {
                    setProgress(null);
                  }
                }}
              />
            </label>
          )}
        </div>
      );
    default: {
      const numeric = ["money", "integer", "percent"].includes(def.type);
      const invalid =
        text.trim() !== "" &&
        ((def.type === "money" && !MONEY_RE.test(text.replace(/,/g, "").trim())) ||
          (def.type === "integer" && !/^-?\d+$/.test(text.trim())) ||
          (def.type === "percent" && !PCT_RE.test(text.trim())));
      const send = () => {
        const t = text.trim();
        if (def.type === "integer") onSubmit({ value: Number.parseInt(t, 10) });
        else if (def.type === "money") onSubmit({ value: t.replace(/,/g, "") });
        else onSubmit({ value: t });
      };
      return (
        <form
          className="flex flex-wrap items-start gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            if (!invalid && text.trim()) send();
          }}
        >
          {def.type === "text" && text.length > 60 ? (
            <Textarea value={text} onChange={(e) => setText(e.target.value)} disabled={disabled} className="max-w-xl" />
          ) : (
            <div className="relative">
              {def.type === "money" && (
                <span className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-muted">₹</span>
              )}
              <Input
                value={text}
                onChange={(e) => setText(e.target.value)}
                type={def.type === "date" ? "date" : "text"}
                inputMode={numeric ? "decimal" : undefined}
                disabled={disabled}
                aria-invalid={invalid}
                aria-label={def.label}
                className={cn(
                  "w-64",
                  numeric && "text-right tabular",
                  def.type === "money" && "pl-6",
                  def.type === "percent" && "pr-7",
                )}
              />
              {def.type === "percent" && (
                <span className="pointer-events-none absolute right-2.5 top-1/2 -translate-y-1/2 text-muted">%</span>
              )}
            </div>
          )}
          {!disabled && (
            <Button
              type="submit"
              size="md"
              variant="primary"
              disabled={!dirty || invalid || !text.trim()}
              loading={saving}
            >
              Save
            </Button>
          )}
          {def.type === "money" && text && !invalid && (
            <span className="self-center text-meta text-muted tabular">₹{formatMoney(text.replace(/,/g, ""))}</span>
          )}
          {invalid && (
            <span className="self-center text-meta text-danger">
              {def.type === "integer" ? "Enter a whole number" : "Enter a number like 1250.00"}
            </span>
          )}
        </form>
      );
    }
  }
}

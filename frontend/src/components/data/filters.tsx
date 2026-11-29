import * as React from "react";
import { Search, X } from "lucide-react";
import { Input, NativeSelect } from "@/components/ui/form-controls";
import { cn } from "@/lib/utils";
import { useDebounced } from "@/lib/hooks";

/** Search box that reports a debounced value (300 ms). */
export function SearchBox({
  value,
  onChange,
  placeholder = "Search",
  className,
  delay = 300,
}: {
  value: string | undefined;
  onChange: (v: string) => void;
  placeholder?: string;
  className?: string;
  delay?: number;
}) {
  const [text, setText] = React.useState(value ?? "");
  const debounced = useDebounced(text, delay);
  const first = React.useRef(true);
  React.useEffect(() => {
    if (first.current) {
      first.current = false;
      return;
    }
    if (debounced !== (value ?? "")) onChange(debounced);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [debounced]);
  React.useEffect(() => {
    setText(value ?? "");
  }, [value]);
  return (
    <div className={cn("relative w-64", className)}>
      <Search className="pointer-events-none absolute left-2 top-1/2 h-4 w-4 -translate-y-1/2 text-muted" />
      <Input
        value={text}
        onChange={(e) => setText(e.target.value)}
        placeholder={placeholder}
        aria-label={placeholder}
        className="pl-7 pr-7"
      />
      {text && (
        <button
          type="button"
          aria-label="Clear search"
          className="absolute right-1.5 top-1/2 -translate-y-1/2 rounded-input p-0.5 text-muted hover:text-ink"
          onClick={() => setText("")}
        >
          <X className="h-3.5 w-3.5" />
        </button>
      )}
    </div>
  );
}

/** Compact labelled select for filter bars. "" = all. */
export function FilterSelect({
  label,
  value,
  onChange,
  options,
  allLabel = "All",
  className,
}: {
  label: string;
  value: string | undefined;
  onChange: (v: string) => void;
  options: { value: string; label: string }[];
  allLabel?: string;
  className?: string;
}) {
  return (
    <label className={cn("flex items-center gap-1.5 text-meta text-muted", className)}>
      <span>{label}</span>
      <NativeSelect
        value={value ?? ""}
        onChange={(e) => onChange(e.target.value)}
        className="h-7 w-auto min-w-[7rem] text-table"
      >
        <option value="">{allLabel}</option>
        {options.map((o) => (
          <option key={o.value} value={o.value}>
            {o.label}
          </option>
        ))}
      </NativeSelect>
    </label>
  );
}

/** Toggle chips with counts (e.g. Unmapped / Needs review / Mapped / All). */
export function FilterChips<T extends string>({
  value,
  onChange,
  options,
  className,
}: {
  value: T | undefined;
  onChange: (v: T) => void;
  options: { value: T; label: string; count?: number | null }[];
  className?: string;
}) {
  return (
    <div className={cn("flex flex-wrap gap-1.5", className)} role="radiogroup">
      {options.map((o) => {
        const on = o.value === value;
        return (
          <button
            key={o.value}
            type="button"
            role="radio"
            aria-checked={on}
            onClick={() => onChange(o.value)}
            className={cn(
              "inline-flex h-7 items-center gap-1.5 rounded-input border px-2.5 text-table transition-colors",
              on ? "border-ink bg-ink text-paper" : "border-rule bg-surface text-ink hover:bg-sunk",
            )}
          >
            {o.label}
            {o.count !== undefined && o.count !== null && (
              <span className={cn("tabular text-meta", on ? "text-paper/70" : "text-muted")}>{o.count}</span>
            )}
          </button>
        );
      })}
    </div>
  );
}

/** Ask your books pieces shared by the Assistant page and the floating Ask widget (kept small: the widget loads with every engagement). */
import { ApiError } from "@/api/errors";
import type { AskResult } from "@/api/types";
import { Banner } from "@/components/feedback/feedback";
import { formatCount, humanize } from "@/lib/format";
import { cn } from "@/lib/utils";

export function aiError(e: unknown): string {
  if (!(e instanceof ApiError)) return "Something went wrong.";
  if (e.code === "LLMDisabled" || e.status === 403) return "AI is switched off for this firm.";
  if (e.code === "LLMBudgetExceeded" || e.status === 429) return "The monthly AI budget is used up.";
  if (e.code === "LLMRefusal") return "The model declined this request.";
  if (e.status === 504) return "The AI model took too long to answer. Try again, or ask a narrower question.";
  if (e.status === 502) return "The AI answer could not be read. Try again.";
  if (e.status === 503 && /high demand|overloaded|UNAVAILABLE/i.test(e.detail))
    return "The AI model is busy right now (high demand at the provider). Try again in a minute.";
  if (e.status === 503) return `The AI service is unavailable: ${e.detail.slice(0, 200)}`;
  return e.detail;
}

export function ResultTable({ r }: { r: AskResult }) {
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

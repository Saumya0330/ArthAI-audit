/**
 * Floating "Ask your books" widget, bottom right of every engagement page. Uses the same endpoint
 * as the Assistant page (POST /engagements/{id}/ask); frontend only. Hidden when AI is off and on
 * the Ask your books page itself. Sits left of the run tray when that tray is showing.
 */
import * as React from "react";
import { Link, useLocation } from "react-router-dom";
import { useMutation } from "@tanstack/react-query";
import { MessageSquareText, X } from "lucide-react";
import { api, unwrap } from "@/api/client";
import type { AskResult } from "@/api/types";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/form-controls";
import { AiLabel, Banner } from "@/components/feedback/feedback";
import { cn } from "@/lib/utils";
import { useEngagementCtx } from "@/features/engagement/context";
import { useTrackedRuns } from "@/features/runs/runStore";
import { ResultTable, aiError } from "./askShared";

export function AskWidget() {
  const { id, aiEnabled } = useEngagementCtx();
  const { pathname } = useLocation();
  const trayShowing = useTrackedRuns().length > 0;
  const [open, setOpen] = React.useState(false);
  const [question, setQuestion] = React.useState("");
  const [result, setResult] = React.useState<AskResult | null>(null);
  const inputRef = React.useRef<HTMLTextAreaElement>(null);

  const ask = useMutation({
    mutationFn: (qn: string) =>
      unwrap<AskResult>(
        api.POST("/api/v1/engagements/{engagement_id}/ask", {
          params: { path: { engagement_id: id } },
          body: { question: qn } as never,
        }),
      ),
    onSuccess: setResult,
  });

  // a different engagement starts empty
  React.useEffect(() => {
    setResult(null);
    setQuestion("");
    ask.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id]);

  React.useEffect(() => {
    if (open) inputRef.current?.focus();
  }, [open]);

  if (!aiEnabled || pathname.includes("/assistant/ask")) return null;

  const submit = () => {
    const q = question.trim();
    if (q && !ask.isPending) ask.mutate(q);
  };
  const position = trayShowing ? "right-[22rem]" : "right-4";

  if (!open)
    return (
      <Button
        variant="primary"
        className={cn("fixed bottom-4 z-30 shadow-overlay", position)}
        onClick={() => setOpen(true)}
        aria-label="Ask your books"
      >
        <MessageSquareText /> Ask your books
      </Button>
    );

  return (
    <section
      role="dialog"
      aria-label="Ask your books"
      onKeyDown={(e) => {
        if (e.key === "Escape") setOpen(false);
      }}
      className={cn(
        "fixed bottom-4 z-30 flex max-h-[75vh] w-[34rem] max-w-[calc(100vw-2rem)] flex-col overflow-hidden rounded-panel border border-rule bg-surface shadow-overlay",
        position,
      )}
    >
      <header className="flex items-center justify-between gap-2 border-b border-rule px-4 py-2">
        <span className="font-medium text-ink">Ask your books</span>
        <span className="flex items-center gap-1">
          <Link to={`/e/${id}/assistant/ask`} className="text-meta text-ink-blue hover:underline">
            Open full page
          </Link>
          <Button size="icon-sm" variant="subtle" aria-label="Close" onClick={() => setOpen(false)}>
            <X />
          </Button>
        </span>
      </header>

      <form
        className="flex flex-col gap-2 border-b border-rule px-4 py-3"
        onSubmit={(e) => {
          e.preventDefault();
          submit();
        }}
      >
        <Textarea
          ref={inputRef}
          rows={2}
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) {
              e.preventDefault();
              submit();
            }
          }}
          placeholder="For example: payments above 50,000 by ledger"
          aria-label="Question"
        />
        <div className="flex items-center justify-between gap-2">
          <span className="text-meta text-muted">Ctrl+Enter to ask</span>
          <Button type="submit" size="sm" variant="primary" loading={ask.isPending} disabled={!question.trim()}>
            Ask
          </Button>
        </div>
      </form>

      <div className="min-h-0 flex-1 overflow-y-auto px-4 py-3">
        {ask.isError ? (
          <Banner tone="danger" title={aiError(ask.error)} />
        ) : result ? (
          <div className="flex flex-col gap-3">
            <AiLabel className="self-start" />
            {result.explanation && <p className="text-body text-ink">{result.explanation}</p>}
            <ResultTable r={result} />
          </div>
        ) : (
          <p className="text-body text-muted">
            Ask a question about this engagement's books. The answer is a table from the active snapshot; save it as a
            report from the full page.
          </p>
        )}
      </div>
    </section>
  );
}

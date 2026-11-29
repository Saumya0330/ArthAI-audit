/** All engagement inputs (FRONTEND_PLAN §8.19), grouped by key prefix; `?focus=<key>` highlights one. */
import * as React from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Skeleton } from "@/components/ui/misc";
import { Banner, ErrorPanel } from "@/components/feedback/feedback";
import { SearchBox } from "@/components/data/filters";
import type { InputDefinition } from "@/api/types";
import { cn } from "@/lib/utils";
import { EPage } from "@/features/engagement/EPage";
import { useEngagementCtx } from "@/features/engagement/context";
import { useInputDefinitions, useInputs } from "@/features/engagement/api";
import { useFirmUsers } from "@/features/home/api";
import { useStages } from "@/features/runs/api";
import { InputField } from "./InputField";

const GROUPS: { label: string; test: (key: string) => boolean }[] = [
  { label: "Engagement", test: (k) => /^(engagement|materiality)\./.test(k) },
  { label: "Opening balances and stock", test: (k) => /^(prior_year|m4|inventory)\./.test(k) },
  { label: "Scrutiny", test: (k) => k.startsWith("m6.") },
  { label: "Journal entries", test: (k) => k.startsWith("m7.") },
  { label: "Statements", test: (k) => k.startsWith("fs.") },
  { label: "GST", test: (k) => k.startsWith("m9.") },
  { label: "TDS", test: (k) => k.startsWith("tds.") },
  { label: "Form 3CD computations", test: (k) => /^(c\d+[a-z]?|sec[^.]*|dep)\./.test(k) },
];

export function groupInputs(defs: InputDefinition[]) {
  const out = GROUPS.map((g) => ({ label: g.label, defs: [] as InputDefinition[] }));
  const other: InputDefinition[] = [];
  defs.forEach((d) => {
    const i = GROUPS.findIndex((g) => g.test(d.key));
    if (i >= 0) out[i].defs.push(d);
    else other.push(d);
  });
  if (other.length) out.push({ label: "Other", defs: other });
  return out.filter((g) => g.defs.length);
}

/** Inputs whose key starts with one of `prefixes` — used by the "settings" tabs of procedure pages. */
export function InputsSection({
  prefixes,
  title,
  description,
}: {
  prefixes: string[];
  title?: string;
  description?: string;
}) {
  const { id, locked } = useEngagementCtx();
  const defs = useInputDefinitions(id);
  const inputs = useInputs(id);
  const users = useFirmUsers();
  if (defs.error) return <ErrorPanel error={defs.error} />;
  if (!defs.data || !inputs.data) return <Skeleton className="h-48 w-full" />;
  const list = defs.data.filter((d) => prefixes.some((p) => d.key.startsWith(p)));
  return (
    <div className="flex flex-col gap-3">
      {title && <h2 className="text-section font-medium text-ink">{title}</h2>}
      {description && <p className="max-w-prose text-body text-muted">{description}</p>}
      {list.map((d) => (
        <InputField
          key={d.key}
          engagementId={id}
          def={d}
          current={inputs.data.items.find((i) => i.key === d.key)}
          locked={locked}
          users={d.key === "engagement.team" ? users.data?.map((u) => ({ id: u.id, email: u.email })) : undefined}
        />
      ))}
    </div>
  );
}

export default function InputsPage() {
  const { id, locked } = useEngagementCtx();
  const [params] = useSearchParams();
  const focus = params.get("focus");
  const defs = useInputDefinitions(id);
  const inputs = useInputs(id);
  const users = useFirmUsers();
  const stages = useStages();
  const [search, setSearch] = React.useState("");

  const groups = React.useMemo(() => {
    const list = (defs.data ?? []).filter(
      (d) => !search || `${d.key} ${d.label}`.toLowerCase().includes(search.toLowerCase()),
    );
    return groupInputs(list);
  }, [defs.data, search]);
  const missing = Object.entries(inputs.data?.missing_required ?? {}).filter(([, keys]) => keys.length);
  const stageTitle = (k: string) => stages.data?.find((s) => s.key === k)?.title ?? k;
  const requiredFor = (key: string) => missing.filter(([, keys]) => keys.includes(key)).map(([s]) => stageTitle(s));

  if (defs.error) return <ErrorPanel error={defs.error} onRetry={() => void defs.refetch()} className="m-6" />;

  return (
    <EPage
      title="Inputs"
      subtitle="Facts and judgements the procedures read: materiality, thresholds, keyword lists, deposits and the other values the books do not hold."
      actions={<SearchBox value={search} onChange={setSearch} placeholder="Search inputs" />}
    >
      {missing.length > 0 && (
        <Banner tone="warn" title="Some procedures cannot run until these are entered">
          <ul className="mt-1 flex flex-col gap-0.5">
            {missing.map(([stage, keys]) => (
              <li key={stage}>
                {stageTitle(stage)}:{" "}
                {keys.map((k, i) => (
                  <React.Fragment key={k}>
                    {i > 0 && ", "}
                    <Link
                      to={`/e/${id}/inputs?focus=${encodeURIComponent(k)}`}
                      className="text-ink-blue hover:underline"
                    >
                      {defs.data?.find((d) => d.key === k)?.label ?? k}
                    </Link>
                  </React.Fragment>
                ))}
              </li>
            ))}
          </ul>
        </Banner>
      )}
      {!defs.data || !inputs.data ? (
        <Skeleton className="h-96 w-full" />
      ) : (
        <div className="grid grid-cols-1 gap-8 lg:grid-cols-[12rem_minmax(0,1fr)]">
          <nav className="hidden lg:block" aria-label="Input groups">
            <ul className="sticky top-4 flex flex-col gap-0.5">
              {groups.map((g) => (
                <li key={g.label}>
                  <a
                    href={`#group-${g.label}`}
                    className={cn(
                      "flex justify-between rounded-input px-2 py-1 text-body text-muted hover:bg-sunk hover:text-ink",
                    )}
                  >
                    {g.label}
                    <span className="tabular text-meta">{g.defs.length}</span>
                  </a>
                </li>
              ))}
            </ul>
          </nav>
          <div className="flex min-w-0 flex-col gap-8">
            {groups.map((g) => (
              <section key={g.label} id={`group-${g.label}`} className="flex scroll-mt-4 flex-col gap-3">
                <h2 className="text-section font-medium text-ink">{g.label}</h2>
                {g.defs.map((d) => (
                  <InputField
                    key={d.key}
                    engagementId={id}
                    def={d}
                    current={inputs.data!.items.find((i) => i.key === d.key)}
                    locked={locked}
                    highlight={focus === d.key}
                    requiredFor={requiredFor(d.key)}
                    users={
                      d.key === "engagement.team" ? users.data?.map((u) => ({ id: u.id, email: u.email })) : undefined
                    }
                  />
                ))}
              </section>
            ))}
          </div>
        </div>
      )}
    </EPage>
  );
}

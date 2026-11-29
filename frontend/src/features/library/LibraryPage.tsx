/** Rules and law library (FRONTEND_PLAN §8.21). */
import * as React from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import type { ColumnDef } from "@tanstack/react-table";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { api, unwrap } from "@/api/client";
import { REFERENCE_STALE } from "@/api/queryKeys";
import type { Json, LawRef, PackParam, Page, Rule, RuleMetrics, RulePack } from "@/api/types";
import { Page as PageFrame, PageHeader } from "@/app/AppShell";
import { NativeSelect } from "@/components/ui/form-controls";
import { Drawer } from "@/components/ui/overlay";
import { LinkTabs } from "@/components/ui/tabs";
import { Skeleton } from "@/components/ui/misc";
import { DataTable } from "@/components/data/DataTable";
import { Chip, DateText, EnumChip } from "@/components/data/display";
import { KeyValue } from "@/components/data/KeyValue";
import { FilterSelect, SearchBox } from "@/components/data/filters";
import { ErrorPanel } from "@/components/feedback/feedback";
import { formatPct, humanize } from "@/lib/format";
import { useStages } from "@/features/runs/api";

function RulesView() {
  const stages = useStages();
  const [stage, setStage] = React.useState("");
  const [module, setModule] = React.useState("");
  const [open, setOpen] = React.useState<Rule | null>(null);
  const q = useQuery({
    queryKey: ["library", "rules", stage, module],
    queryFn: () =>
      unwrap<Rule[]>(
        api.GET("/api/v1/rules", { params: { query: { stage: stage || undefined, module: module || undefined } } }),
      ),
    staleTime: REFERENCE_STALE,
  });
  const metrics = useQuery({
    queryKey: ["library", "rule-metrics", open?.rule_id],
    queryFn: () =>
      unwrap<RuleMetrics>(api.GET("/api/v1/rules/{rule_id}/metrics", { params: { path: { rule_id: open!.rule_id } } })),
    enabled: !!open,
  });
  const columns = React.useMemo<ColumnDef<Rule, unknown>[]>(
    () => [
      {
        header: "Rule",
        id: "id",
        cell: ({ row }) => (
          <div className="py-1">
            <div className="font-medium">{row.original.title}</div>
            <div className="text-meta text-muted">
              {row.original.rule_id} v{row.original.version}
            </div>
          </div>
        ),
      },
      {
        header: "Stage",
        id: "stage",
        cell: ({ row }) => <span className="text-muted">{row.original.stage_key ?? row.original.stage ?? "–"}</span>,
      },
      {
        header: "Citations",
        id: "c",
        cell: ({ row }) => (
          <span className="block max-w-[16rem] truncate text-muted">{row.original.citations.join(", ")}</span>
        ),
      },
      {
        header: "Review",
        id: "r",
        cell: ({ row }) => <EnumChip table="ruleReviewStatus" value={row.original.review_status} icon={false} />,
      },
    ],
    [],
  );
  return (
    <>
      <DataTable
        caption="Rules"
        columns={columns}
        data={q.data}
        loading={q.isLoading}
        error={q.error}
        rowId={(r) => r.rule_id}
        onRowClick={setOpen}
        emptyTitle="No rules"
        toolbar={
          <>
            <FilterSelect
              label="Stage"
              value={stage}
              onChange={setStage}
              options={(stages.data ?? []).map((s) => ({ value: s.key, label: s.title }))}
            />
            <FilterSelect
              label="Module"
              value={module}
              onChange={setModule}
              options={[...new Set((stages.data ?? []).map((s) => s.module))].map((m) => ({ value: m, label: m }))}
            />
          </>
        }
      />
      <Drawer
        open={!!open}
        onOpenChange={(o) => !o && setOpen(null)}
        title={open?.title ?? "Rule"}
        subtitle={open ? `${open.rule_id} v${open.version}` : undefined}
      >
        {open && (
          <div className="flex flex-col gap-5">
            {open.description && <p className="max-w-prose text-body text-ink">{open.description}</p>}
            <section>
              <h3 className="mb-1 font-medium text-ink">Parameters</h3>
              <KeyValue data={open.params as Json} />
            </section>
            <section>
              <h3 className="mb-1 font-medium text-ink">How it has performed in this firm</h3>
              {metrics.error ? (
                <ErrorPanel error={metrics.error} />
              ) : !metrics.data ? (
                <Skeleton className="h-24 w-full" />
              ) : (
                <dl className="grid grid-cols-2 gap-3 text-body">
                  <dt className="text-muted">Findings raised</dt>
                  <dd className="tabular text-ink">{metrics.data.findings}</dd>
                  <dt className="text-muted">Precision</dt>
                  <dd className="tabular text-ink">
                    {metrics.data.precision
                      ? formatPct((Number(metrics.data.precision) * 100).toFixed(1))
                      : "Nothing closed yet"}
                  </dd>
                  <dt className="text-muted">False positive rate</dt>
                  <dd className="tabular text-ink">
                    {metrics.data.false_positive_rate
                      ? formatPct((Number(metrics.data.false_positive_rate) * 100).toFixed(1))
                      : "–"}
                  </dd>
                  <dt className="text-muted">Median time to close</dt>
                  <dd className="tabular text-ink">
                    {metrics.data.median_seconds_to_close
                      ? `${Math.round(metrics.data.median_seconds_to_close / 3600)} h`
                      : "–"}
                  </dd>
                  <dt className="text-muted">By status</dt>
                  <dd>
                    <KeyValue data={metrics.data.by_status} />
                  </dd>
                </dl>
              )}
            </section>
          </div>
        )}
      </Drawer>
    </>
  );
}

function PacksView() {
  const packs = useQuery({
    queryKey: ["library", "packs"],
    queryFn: () => unwrap<RulePack[]>(api.GET("/api/v1/rule-packs")),
    staleTime: REFERENCE_STALE,
  });
  const [pick, setPick] = React.useState("");
  const [prefix, setPrefix] = React.useState("");
  const chosen = pick || (packs.data?.[0] ? `${packs.data[0].pack_id}|${packs.data[0].version}` : "");
  const [packId, version] = chosen.split("|");
  const params = useQuery({
    queryKey: ["library", "params", chosen, prefix],
    queryFn: () =>
      unwrap<PackParam[]>(
        api.GET("/api/v1/rule-packs/{pack_id}/{version}/params", {
          params: { path: { pack_id: packId, version }, query: { prefix: prefix || undefined } },
        }),
      ),
    enabled: !!packId,
    placeholderData: keepPreviousData,
  });
  const columns = React.useMemo<ColumnDef<PackParam, unknown>[]>(
    () => [
      {
        header: "Parameter",
        id: "k",
        cell: ({ row }) => (
          <div className="py-1">
            <div className="font-medium">{row.original.key}</div>
            {row.original.description && (
              <div className="max-w-[28rem] text-meta text-muted">{row.original.description}</div>
            )}
          </div>
        ),
      },
      { header: "Type", id: "t", cell: ({ row }) => humanize(row.original.type) },
      {
        header: "Value",
        id: "v",
        cell: ({ row }) => (
          <div className="flex max-w-[22rem] flex-col gap-0.5 py-1 text-table">
            {row.original.windows.map((w, i) => (
              <span key={i}>
                <span className="text-ink">
                  {typeof w.value === "object" ? JSON.stringify(w.value).slice(0, 80) : String(w.value)}
                </span>
                {(w.effective_from || w.effective_to) && (
                  <span className="text-meta text-muted">
                    {" "}
                    from <DateText value={w.effective_from} />
                    {w.effective_to ? (
                      <>
                        {" "}
                        to <DateText value={w.effective_to} />
                      </>
                    ) : null}
                  </span>
                )}
              </span>
            ))}
          </div>
        ),
      },
      {
        header: "Verified",
        id: "vs",
        cell: ({ row }) =>
          row.original.verify_status === "verified" ? (
            <Chip tone="ok">Verified</Chip>
          ) : (
            <Chip tone="warn">Not yet verified [VERIFY]</Chip>
          ),
      },
    ],
    [],
  );
  return (
    <DataTable
      caption="Rule pack parameters"
      columns={columns}
      data={params.data}
      loading={params.isLoading || packs.isLoading}
      error={params.error ?? packs.error}
      rowId={(r) => r.key}
      emptyTitle="No parameters"
      toolbar={
        <>
          <label className="flex items-center gap-1.5 text-meta text-muted">
            Pack
            <NativeSelect className="h-7 w-auto text-table" value={chosen} onChange={(e) => setPick(e.target.value)}>
              {packs.data?.map((p) => (
                <option key={`${p.pack_id}|${p.version}`} value={`${p.pack_id}|${p.version}`}>
                  {p.pack_id} {p.version}
                </option>
              ))}
            </NativeSelect>
          </label>
          <SearchBox value={prefix} onChange={setPrefix} placeholder="Key starts with" />
        </>
      }
    />
  );
}

function LawView() {
  const [search, setSearch] = React.useState("");
  const [type, setType] = React.useState("");
  const [offset, setOffset] = React.useState(0);
  const [open, setOpen] = React.useState<LawRef | null>(null);
  const q = useQuery({
    queryKey: ["library", "law", search, type, offset],
    queryFn: () =>
      unwrap<Page<LawRef>>(
        api.GET("/api/v1/law-references", {
          params: { query: { search: search || undefined, source_type: type || undefined, limit: 50, offset } },
        }),
      ),
    placeholderData: keepPreviousData,
  });
  const types = [...new Set((q.data?.items ?? []).map((r) => String(r.source_type ?? "")).filter(Boolean))];
  return (
    <>
      <DataTable
        caption="Law references"
        columns={[
          {
            header: "Reference",
            id: "r",
            cell: ({ row }) => (
              <div className="py-1">
                <div className="font-medium">{String(row.original.title ?? row.original.ref_id)}</div>
                <div className="text-meta text-muted">{String(row.original.citation_text ?? row.original.ref_id)}</div>
              </div>
            ),
          },
          { header: "Source", id: "s", cell: ({ row }) => humanize(String(row.original.source_type ?? "")) },
        ]}
        data={q.data?.items}
        loading={q.isLoading}
        error={q.error}
        rowId={(r) => r.ref_id}
        onRowClick={setOpen}
        paging={q.data ? { total: q.data.total, limit: 50, offset, onChange: setOffset } : undefined}
        emptyTitle="No references match"
        toolbar={
          <>
            <SearchBox
              value={search}
              onChange={(v) => {
                setSearch(v);
                setOffset(0);
              }}
              placeholder="Search the law pack"
            />
            <FilterSelect
              label="Source"
              value={type}
              onChange={(v) => {
                setType(v);
                setOffset(0);
              }}
              options={types.map((t) => ({ value: t, label: humanize(t) }))}
            />
          </>
        }
      />
      <Drawer
        open={!!open}
        onOpenChange={(o) => !o && setOpen(null)}
        title={String(open?.title ?? open?.ref_id ?? "")}
        subtitle={String(open?.citation_text ?? "")}
      >
        {open && (
          <div className="flex flex-col gap-3">
            <p className="max-w-prose whitespace-pre-wrap font-doc text-[15px] leading-7 text-ink">
              {String(open.summary ?? open.text ?? "")}
            </p>
            <KeyValue
              data={
                Object.fromEntries(
                  Object.entries(open).filter(([k]) => !["summary", "text", "title", "citation_text"].includes(k)),
                ) as Json
              }
            />
          </div>
        )}
      </Drawer>
    </>
  );
}

export default function LibraryPage() {
  return (
    <PageFrame wide>
      <PageHeader
        title="Library"
        subtitle="The rules the procedures apply, the rule-pack parameters and the law references they cite."
      />
      <LinkTabs
        tabs={[
          { to: "/library/rules", label: "Rules" },
          { to: "/library/packs", label: "Rule packs and parameters" },
          { to: "/library/law", label: "Law references" },
        ]}
      />
      <Routes>
        <Route index element={<Navigate to="/library/rules" replace />} />
        <Route path="rules" element={<RulesView />} />
        <Route path="packs" element={<PacksView />} />
        <Route path="law" element={<LawView />} />
      </Routes>
    </PageFrame>
  );
}

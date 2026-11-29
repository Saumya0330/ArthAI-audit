import * as React from "react";
import { Outlet, useNavigate } from "react-router-dom";
import type { ColumnDef } from "@tanstack/react-table";
import { Plus } from "lucide-react";
import { Page, PageHeader } from "@/app/AppShell";
import { Button } from "@/components/ui/button";
import { DataTable } from "@/components/data/DataTable";
import { DateText, EnumChip } from "@/components/data/display";
import { FilterSelect, SearchBox } from "@/components/data/filters";
import type { EngagementListItem } from "@/api/types";
import { enumLabel, enumOptions } from "@/lib/enums";
import { formatAy, formatFy } from "@/lib/format";
import { useUrlState } from "@/lib/hooks";
import { useEngagementList } from "@/features/home/api";
import { fyOptions } from "@/features/wizard/fy";

const LIMIT = 50;

export default function EngagementsPage() {
  const navigate = useNavigate();
  const [f, setF] = useUrlState(["search", "status", "fy_label", "offset"] as const);
  const offset = Number(f.offset ?? 0);
  const q = useEngagementList({ search: f.search, status: f.status, fy_label: f.fy_label, limit: LIMIT, offset });

  const columns = React.useMemo<ColumnDef<EngagementListItem, unknown>[]>(
    () => [
      {
        header: "Client",
        id: "client",
        meta: { fixed: true },
        cell: ({ row }) => (
          <div className="min-w-0 py-1">
            <div className="truncate font-medium">{row.original.client_name}</div>
            <div className="ids text-meta text-muted">{row.original.client_pan ?? "No PAN"}</div>
          </div>
        ),
      },
      {
        header: "Constitution",
        id: "constitution",
        cell: ({ row }) => enumLabel("constitution", row.original.constitution),
      },
      {
        header: "Year",
        id: "fy",
        cell: ({ row }) => <span className="tabular whitespace-nowrap">{formatFy(row.original.fy_label)}</span>,
      },
      {
        header: "Assessment year",
        id: "ay",
        cell: ({ row }) => <span className="tabular whitespace-nowrap">{formatAy(row.original.assessment_year)}</span>,
      },
      {
        header: "Status",
        id: "status",
        cell: ({ row }) => <EnumChip table="engagementStatus" value={row.original.status} />,
      },
      {
        header: "Tally data",
        id: "data",
        cell: ({ row }) =>
          row.original.active_snapshot ? (
            <EnumChip table="snapshotStatus" value={row.original.active_snapshot.status} />
          ) : (
            <span className="text-meta text-muted">Not loaded</span>
          ),
      },
      {
        header: "Updated",
        id: "updated",
        meta: { align: "right" },
        cell: ({ row }) => <DateText value={row.original.updated_at} />,
      },
    ],
    [],
  );

  return (
    <Page wide>
      <PageHeader
        title="Engagements"
        subtitle="Every tax audit in the firm, newest activity first."
        actions={
          <Button variant="primary" onClick={() => navigate("/engagements/new")}>
            <Plus /> New engagement
          </Button>
        }
      />
      <DataTable
        caption="Engagements"
        columns={columns}
        data={q.data?.items}
        loading={q.isLoading}
        error={q.error}
        onRetry={() => void q.refetch()}
        rowId={(r) => r.id}
        onRowClick={(r) => navigate(`/e/${r.id}`)}
        paging={
          q.data ? { total: q.data.total, limit: LIMIT, offset, onChange: (o) => setF({ offset: o }) } : undefined
        }
        emptyTitle={f.search || f.status || f.fy_label ? "No engagements match these filters" : "No engagements yet"}
        emptyBody={
          f.search || f.status || f.fy_label
            ? "Clear a filter to see more."
            : "Create the first one from a client's PAN."
        }
        emptyAction={
          !(f.search || f.status || f.fy_label) && (
            <Button variant="primary" onClick={() => navigate("/engagements/new")}>
              <Plus /> New engagement
            </Button>
          )
        }
        toolbar={
          <>
            <SearchBox value={f.search} onChange={(v) => setF({ search: v })} placeholder="Search client name or PAN" />
            <FilterSelect
              label="Status"
              value={f.status}
              onChange={(v) => setF({ status: v })}
              options={enumOptions("engagementStatus")}
            />
            <FilterSelect
              label="Year"
              value={f.fy_label}
              onChange={(v) => setF({ fy_label: v })}
              options={fyOptions().map((o) => ({ value: o.label, label: `FY ${o.label}` }))}
            />
          </>
        }
      />
      <Outlet />
    </Page>
  );
}

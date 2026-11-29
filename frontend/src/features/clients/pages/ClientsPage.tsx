import * as React from "react";
import { useNavigate } from "react-router-dom";
import type { ColumnDef } from "@tanstack/react-table";
import { Plus } from "lucide-react";
import { Page, PageHeader } from "@/app/AppShell";
import { Button } from "@/components/ui/button";
import { DataTable } from "@/components/data/DataTable";
import { Chip, EnumChip } from "@/components/data/display";
import { FilterSelect, SearchBox } from "@/components/data/filters";
import type { Client } from "@/api/types";
import { enumLabel, enumOptions } from "@/lib/enums";
import { useUrlState } from "@/lib/hooks";
import { useClients } from "../api";

const LIMIT = 50;

export default function ClientsPage() {
  const navigate = useNavigate();
  const [f, setF] = useUrlState(["search", "status", "offset"] as const);
  const offset = Number(f.offset ?? 0);
  const q = useClients({ search: f.search, status: f.status, limit: LIMIT, offset });

  const columns = React.useMemo<ColumnDef<Client, unknown>[]>(
    () => [
      {
        header: "Name",
        id: "name",
        meta: { fixed: true },
        cell: ({ row }) => (
          <div className="py-1">
            <div className="font-medium">{row.original.name}</div>
            {row.original.trade_name && <div className="text-meta text-muted">{row.original.trade_name}</div>}
          </div>
        ),
      },
      { header: "PAN", id: "pan", cell: ({ row }) => <span className="ids tabular">{row.original.pan ?? "–"}</span> },
      {
        header: "Constitution",
        id: "constitution",
        cell: ({ row }) => enumLabel("constitution", row.original.constitution),
      },
      {
        header: "GST",
        id: "gst",
        cell: ({ row }) => (
          <EnumChip table="gstRegistrationStatus" value={row.original.gst_registration_status} icon={false} />
        ),
      },
      {
        header: "Onboarding",
        id: "status",
        cell: ({ row }) => (
          <span className="flex items-center gap-1.5">
            <EnumChip table="onboardingStatus" value={row.original.onboarding_status} />
            {row.original.needs_revalidation && row.original.onboarding_status !== "legacy" && (
              <Chip tone="warn">Needs re-validation</Chip>
            )}
          </span>
        ),
      },
    ],
    [],
  );

  return (
    <Page wide>
      <PageHeader
        title="Clients"
        subtitle="Non-corporate assessees of the firm."
        actions={
          <Button variant="primary" onClick={() => navigate("/engagements/new")}>
            <Plus /> New engagement
          </Button>
        }
      />
      <DataTable
        caption="Clients"
        columns={columns}
        data={q.data?.items}
        loading={q.isLoading}
        error={q.error}
        onRetry={() => void q.refetch()}
        rowId={(r) => r.id}
        onRowClick={(r) => navigate(`/clients/${r.id}`)}
        paging={
          q.data ? { total: q.data.total, limit: LIMIT, offset, onChange: (o) => setF({ offset: o }) } : undefined
        }
        emptyTitle={f.search || f.status ? "No clients match these filters" : "No clients yet"}
        emptyBody={
          f.search || f.status ? "Clear a filter to see more." : "Clients are added when you start a new engagement."
        }
        toolbar={
          <>
            <SearchBox value={f.search} onChange={(v) => setF({ search: v })} placeholder="Search name or PAN" />
            <FilterSelect
              label="Onboarding"
              value={f.status}
              onChange={(v) => setF({ status: v })}
              options={enumOptions("onboardingStatus")}
            />
          </>
        }
      />
    </Page>
  );
}

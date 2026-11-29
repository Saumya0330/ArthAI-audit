import * as React from "react";
import { Navigate, Route, Routes, useNavigate, useParams } from "react-router-dom";
import type { ColumnDef } from "@tanstack/react-table";
import { Pencil, Plus } from "lucide-react";
import { toast } from "sonner";
import { Page } from "@/app/AppShell";
import { Button } from "@/components/ui/button";
import { LinkTabs } from "@/components/ui/tabs";
import { Panel, Skeleton } from "@/components/ui/misc";
import { DataTable } from "@/components/data/DataTable";
import { Chip, DateText, EnumChip, Identifier } from "@/components/data/display";
import { Banner, PageError } from "@/components/feedback/feedback";
import { ConfirmDialog } from "@/components/overlays/ConfirmDialog";
import type { ClientDetail, GstRegistration } from "@/api/types";
import { enumLabel } from "@/lib/enums";
import { formatAy, formatFy } from "@/lib/format";
import { useArchiveClient, useClient, useGstStates, usePatchClient } from "../api";
import {
  applyFieldErrors,
  ClientDetailsFields,
  detailsDefaults,
  detailsToBody,
  GstRegistrationDialog,
  useDetailsForm,
} from "../components";

function EngagementsTab({ client }: { client: ClientDetail }) {
  const navigate = useNavigate();
  const columns = React.useMemo<ColumnDef<ClientDetail["engagements"][number], unknown>[]>(
    () => [
      {
        header: "Year",
        id: "fy",
        cell: ({ row }) => <span className="tabular font-medium">{formatFy(row.original.fy_label)}</span>,
      },
      {
        header: "Assessment year",
        id: "ay",
        cell: ({ row }) => <span className="tabular">{formatAy(row.original.assessment_year)}</span>,
      },
      {
        header: "Status",
        id: "status",
        cell: ({ row }) => <EnumChip table="engagementStatus" value={row.original.status} />,
      },
    ],
    [],
  );
  return (
    <DataTable
      caption="Engagements of this client"
      columns={columns}
      data={client.engagements}
      rowId={(r) => r.id}
      onRowClick={(r) => navigate(`/e/${r.id}`)}
      emptyTitle="No engagements yet"
      emptyAction={
        client.onboarding_status !== "archived" && (
          <Button variant="primary" onClick={() => navigate(`/engagements/new?client=${client.id}`)}>
            <Plus /> New engagement
          </Button>
        )
      }
      actions={
        client.onboarding_status !== "archived" && (
          <Button variant="primary" size="sm" onClick={() => navigate(`/engagements/new?client=${client.id}`)}>
            <Plus /> New engagement
          </Button>
        )
      }
      maxHeight="none"
    />
  );
}

function GstTab({ client }: { client: ClientDetail }) {
  const states = useGstStates();
  const [editing, setEditing] = React.useState<GstRegistration | null>(null);
  const [adding, setAdding] = React.useState(false);
  const archived = client.onboarding_status === "archived";
  const stateName = (code: string) => states.data?.find((s) => s.code === code)?.name ?? code;
  const columns = React.useMemo<ColumnDef<GstRegistration, unknown>[]>(
    () => [
      {
        header: "GSTIN",
        id: "gstin",
        cell: ({ row }) => (
          <span className="flex items-center gap-2">
            <Identifier value={row.original.gstin} label="GSTIN" />
            {row.original.is_primary && (
              <Chip tone="accent" icon={false}>
                Primary
              </Chip>
            )}
          </span>
        ),
      },
      { header: "State", id: "state", cell: ({ row }) => stateName(row.original.state_code) },
      { header: "Type", id: "type", cell: ({ row }) => enumLabel("gstRegType", row.original.registration_type) },
      {
        header: "Status",
        id: "status",
        cell: ({ row }) => <EnumChip table="gstRegStatus" value={row.original.status} />,
      },
      { header: "Effective from", id: "from", cell: ({ row }) => <DateText value={row.original.effective_from} /> },
      {
        header: "Cancelled from",
        id: "cancelled",
        cell: ({ row }) => <DateText value={row.original.cancelled_from} />,
      },
      {
        header: "",
        id: "edit",
        meta: { fixed: true, align: "right" },
        cell: ({ row }) =>
          !archived && (
            <Button
              size="icon-sm"
              variant="subtle"
              aria-label={`Edit ${row.original.gstin}`}
              onClick={(e) => {
                e.stopPropagation();
                setEditing(row.original);
              }}
            >
              <Pencil />
            </Button>
          ),
      },
    ],
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [states.data, archived],
  );
  return (
    <>
      <DataTable
        caption="GST registrations"
        columns={columns}
        data={client.gst_registrations}
        rowId={(r) => r.id}
        emptyTitle={
          client.gst_registration_status === "registered" ? "No GSTIN added yet" : "Client is not GST registered"
        }
        emptyBody={
          client.gst_registration_status === "unknown"
            ? "Registration status is not known. Add a GSTIN if the client has one."
            : undefined
        }
        actions={
          !archived && (
            <Button size="sm" variant="primary" onClick={() => setAdding(true)}>
              <Plus /> Add GSTIN
            </Button>
          )
        }
        maxHeight="none"
      />
      <GstRegistrationDialog open={adding} onOpenChange={setAdding} clientId={client.id} pan={client.pan} />
      <GstRegistrationDialog
        open={!!editing}
        onOpenChange={(o) => !o && setEditing(null)}
        clientId={client.id}
        pan={client.pan}
        existing={editing}
      />
    </>
  );
}

function DetailsTab({ client }: { client: ClientDetail }) {
  const form = useDetailsForm(client);
  const patch = usePatchClient();
  const [other, setOther] = React.useState<string[]>([]);
  const archived = client.onboarding_status === "archived";
  React.useEffect(() => form.reset(detailsDefaults(client)), [client, form]);
  return (
    <Panel
      title="Client details"
      description={client.engagements.length ? "The PAN cannot change once an engagement exists." : undefined}
    >
      <form
        className="flex flex-col gap-5"
        onSubmit={form.handleSubmit((v) => {
          setOther([]);
          patch.mutate(
            { id: client.id, body: detailsToBody(v, client.constitution) },
            {
              onSuccess: () => toast.success("Client details saved"),
              onError: (e) => setOther(applyFieldErrors(form, e)),
            },
          );
        })}
      >
        <div className="flex flex-wrap gap-6 text-body">
          <div>
            <div className="text-meta text-muted">PAN</div>
            <Identifier value={client.pan} label="PAN" />
          </div>
          <div>
            <div className="text-meta text-muted">Constitution</div>
            <div className="text-ink">{enumLabel("constitution", client.constitution)}</div>
          </div>
        </div>
        <ClientDetailsFields form={form} constitution={client.constitution} disabled={archived} />
        {other.length > 0 && (
          <p className="text-body text-danger" role="alert">
            {other.join(" ")}
          </p>
        )}
        {!archived && (
          <div className="flex justify-end gap-2">
            <Button
              type="button"
              variant="ghost"
              onClick={() => form.reset(detailsDefaults(client))}
              disabled={!form.formState.isDirty}
            >
              Discard changes
            </Button>
            <Button type="submit" variant="primary" loading={patch.isPending} disabled={!form.formState.isDirty}>
              Save details
            </Button>
          </div>
        )}
      </form>
    </Panel>
  );
}

function ArchiveTab({ client }: { client: ClientDetail }) {
  const [open, setOpen] = React.useState(false);
  const archive = useArchiveClient();
  if (client.onboarding_status === "archived")
    return (
      <Banner tone="locked" title="This client is archived">
        It cannot receive new engagements. Past engagements stay readable.
      </Banner>
    );
  return (
    <Panel title="Archive client">
      <p className="max-w-prose text-body text-muted">
        Archiving hides the client from new engagements. Existing engagements and their records are kept. This cannot be
        undone from the app.
      </p>
      <Button className="mt-4" variant="danger" onClick={() => setOpen(true)}>
        Archive client
      </Button>
      <ConfirmDialog
        open={open}
        onOpenChange={setOpen}
        title={`Archive ${client.name}?`}
        description="The client will no longer accept new engagements."
        confirmLabel="Archive client"
        tone="danger"
        typed="archive"
        loading={archive.isPending}
        error={archive.error instanceof Error ? archive.error.message : null}
        onConfirm={() =>
          archive.mutate(client.id, {
            onSuccess: () => {
              toast.success("Client archived");
              setOpen(false);
            },
          })
        }
      />
    </Panel>
  );
}

export default function ClientDetailPage() {
  const { clientId } = useParams();
  const q = useClient(clientId);
  const states = useGstStates();
  if (q.error) return <PageError error={q.error} onRetry={() => void q.refetch()} />;
  const c = q.data;
  const base = `/clients/${clientId}`;
  const addr = c?.address;
  return (
    <Page>
      {!c ? (
        <div className="flex flex-col gap-3">
          <Skeleton className="h-8 w-80" />
          <Skeleton className="h-4 w-96" />
        </div>
      ) : (
        <header className="flex flex-col gap-2">
          <h1 className="font-doc text-[30px] font-semibold leading-tight tracking-tight text-ink">{c.name}</h1>
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-body text-muted">
            <Identifier value={c.pan} label="PAN" />
            <span>{enumLabel("constitution", c.constitution)}</span>
            {c.trade_name && <span>Trading as {c.trade_name}</span>}
            <EnumChip table="onboardingStatus" value={c.onboarding_status} />
          </div>
          {addr && (
            <p className="text-body text-muted">
              {[
                addr.line1,
                addr.line2,
                addr.city,
                addr.district,
                states.data?.find((s) => s.code === addr.state_code)?.name,
                addr.pincode,
              ]
                .filter(Boolean)
                .join(", ")}
            </p>
          )}
          {c.needs_revalidation && (
            <Banner tone="warn" title="This client needs re-validation">
              It was created before PAN and constitution checks existed. Review the details tab and save them.
            </Banner>
          )}
        </header>
      )}
      <LinkTabs
        tabs={[
          { to: `${base}/engagements`, label: "Engagements", count: c?.engagements.length },
          { to: `${base}/gst`, label: "GST registrations", count: c?.gst_registrations.length },
          { to: `${base}/details`, label: "Details" },
          { to: `${base}/archive`, label: "Archive" },
        ]}
      />
      {c && (
        <Routes>
          <Route index element={<Navigate to={`${base}/engagements`} replace />} />
          <Route path="engagements" element={<EngagementsTab client={c} />} />
          <Route path="gst" element={<GstTab client={c} />} />
          <Route path="details" element={<DetailsTab client={c} />} />
          <Route path="archive" element={<ArchiveTab client={c} />} />
        </Routes>
      )}
    </Page>
  );
}

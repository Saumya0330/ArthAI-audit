/**
 * New engagement wizard (FRONTEND_PLAN §7.2): Client → Details → GST → Year → Team & profile →
 * Tally data. Each step validates before Continue; state lives in a reducer mirrored to
 * sessionStorage so a reload resumes where the user was. Back never loses data.
 */
import * as React from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import * as DialogPrimitive from "@radix-ui/react-dialog";
import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, CheckCircle2, Loader2, Plus, X } from "lucide-react";
import { toast } from "sonner";
import { ApiError } from "@/api/errors";
import { api, unwrap } from "@/api/client";
import type { Client, ClientDetail, Page, PanValidation } from "@/api/types";
import { Button } from "@/components/ui/button";
import { Field, Input, RadioGroup, RadioItem, Segmented } from "@/components/ui/form-controls";
import { Logo } from "@/app/AppShell";
import { Stepper } from "@/components/overlays/Stepper";
import { Banner } from "@/components/feedback/feedback";
import { Chip, EnumChip, Identifier } from "@/components/data/display";
import { SearchBox } from "@/components/data/filters";
import { enumLabel } from "@/lib/enums";
import { useDebounced } from "@/lib/hooks";
import { queryClient } from "@/app/providers";
import { qk } from "@/api/queryKeys";
import {
  lookupPan,
  useAddGstRegistration,
  useClient,
  useConstitutions,
  useCreateClient,
  useCreateEngagement,
  usePatchClient,
  validatePan,
} from "@/features/clients/api";
import {
  applyFieldErrors,
  ClientDetailsFields,
  detailsDefaults,
  detailsToBody,
  GstinInput,
  useDetailsForm,
  useGstinValidation,
} from "@/features/clients/components";
import { constitutionHasMembers, MembersPanel, ProfileForm, TeamAndMateriality } from "@/features/setup/components";
import { TallyInstructions, TallyUploader } from "@/features/data/components";
import { useActivateSnapshot, useJob, useSnapshots } from "@/features/data/api";
import { DEFAULT_FY, fyOptions, isUnsupportedFy } from "./fy";

// ------------------------------------------------------------------ state
interface WizardState {
  step: number;
  maxReached: number;
  pan: string;
  constitution: string | null;
  clientId: string | null;
  existingClient: boolean;
  fyLabel: string;
  engagementId: string | null;
  jobId: string | null;
}
type Action =
  | { type: "patch"; patch: Partial<WizardState> }
  | { type: "go"; step: number }
  | { type: "reset"; state: WizardState };

const STORE_KEY = "arthai.wizard";
const initial: WizardState = {
  step: 0,
  maxReached: 0,
  pan: "",
  constitution: null,
  clientId: null,
  existingClient: false,
  fyLabel: DEFAULT_FY,
  engagementId: null,
  jobId: null,
};

function reducer(s: WizardState, a: Action): WizardState {
  switch (a.type) {
    case "patch":
      return { ...s, ...a.patch };
    case "go":
      return { ...s, step: a.step, maxReached: Math.max(s.maxReached, a.step) };
    case "reset":
      return a.state;
  }
}

function loadState(clientParam: string | null): WizardState {
  if (clientParam) return { ...initial, clientId: clientParam, existingClient: true, step: 2, maxReached: 2 };
  try {
    const raw = sessionStorage.getItem(STORE_KEY);
    return raw ? { ...initial, ...(JSON.parse(raw) as Partial<WizardState>) } : initial;
  } catch {
    return initial;
  }
}

const STEPS = [
  { title: "Client", hint: "PAN or existing client" },
  { title: "Details", hint: "Name and address" },
  { title: "GST", hint: "Registrations" },
  { title: "Year", hint: "Financial year" },
  { title: "Team and profile", hint: "People and declarations" },
  { title: "Tally data", hint: "Upload the export" },
];

// ------------------------------------------------------------------ step 1: client
function ClientStep({ state, dispatch }: { state: WizardState; dispatch: React.Dispatch<Action> }) {
  const [pan, setPan] = React.useState(state.pan);
  const [result, setResult] = React.useState<PanValidation | null>(null);
  const [checking, setChecking] = React.useState(false);
  const [constitution, setConstitution] = React.useState<string | null>(state.constitution);
  const [search, setSearch] = React.useState("");
  const debounced = useDebounced(pan.trim().toUpperCase(), 400);
  const constitutions = useConstitutions();

  React.useEffect(() => {
    let cancel = false;
    if (debounced.length !== 10) {
      setResult(null);
      return;
    }
    setChecking(true);
    validatePan(debounced)
      .then((r) => {
        if (cancel) return;
        setResult(r);
        if (r.valid && r.allowed_constitutions.length === 1) setConstitution(r.allowed_constitutions[0]);
        else if (r.valid && constitution && !r.allowed_constitutions.includes(constitution)) setConstitution(null);
        if (r.valid) void lookupPan(debounced).catch(() => undefined);
      })
      .catch(() => !cancel && setResult(null))
      .finally(() => !cancel && setChecking(false));
    return () => {
      cancel = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [debounced]);

  const existing = useQuery({
    queryKey: ["clients", "wizard-search", search || debounced],
    queryFn: () =>
      unwrap<Page<Client>>(
        api.GET("/api/v1/clients", { params: { query: { search: search || debounced, limit: 8 } } }),
      ),
    enabled: (search || debounced).length >= 2,
  });
  const samePan = existing.data?.items.find((c) => c.pan === debounced);

  const label = (code: string) =>
    constitutions.data?.find((c) => c.code === code)?.label ?? enumLabel("constitution", code);
  const canContinue = !!result?.valid && !!constitution && !samePan;

  return (
    <div className="flex flex-col gap-8">
      <section className="flex flex-col gap-4">
        <h2 className="text-section font-medium text-ink">New client</h2>
        <Field
          label="PAN"
          htmlFor="wz-pan"
          error={result && !result.valid ? result.errors.map((e) => e.message).join(" ") : undefined}
          help={
            result?.valid ? (
              <span className="inline-flex items-center gap-1 text-ok">
                <CheckCircle2 className="h-3.5 w-3.5" /> Valid PAN — holder type {result.holder_type}
              </span>
            ) : (
              "10 characters, e.g. AABFX1234Q. The 4th letter tells the holder type."
            )
          }
          aside={checking ? <Loader2 className="h-3.5 w-3.5 animate-spin text-muted" /> : null}
        >
          <Input
            id="wz-pan"
            autoFocus
            value={pan}
            maxLength={10}
            onChange={(e) => setPan(e.target.value.toUpperCase().replace(/\s/g, ""))}
            className="ids h-10 max-w-xs text-lead"
            aria-invalid={!!result && !result.valid}
            autoComplete="off"
          />
        </Field>
        {result?.warnings.length ? (
          <Banner tone="warn" title="Check before continuing">
            {result.warnings.map((w) => w.message).join(" ")}
          </Banner>
        ) : null}
        {result?.valid && result.allowed_constitutions.length > 1 && (
          <Field label="Constitution" required>
            <RadioGroup value={constitution ?? ""} onValueChange={setConstitution} className="flex flex-wrap gap-6">
              {result.allowed_constitutions.map((c) => (
                <RadioItem key={c} value={c} label={label(c)} />
              ))}
            </RadioGroup>
          </Field>
        )}
        {result?.valid && result.allowed_constitutions.length === 1 && (
          <p className="text-body text-ink">
            Constitution: <span className="font-medium">{label(result.allowed_constitutions[0])}</span>
          </p>
        )}
        {samePan && (
          <Banner
            tone="info"
            title="This PAN is already a client"
            action={
              <Button
                size="sm"
                variant="primary"
                onClick={() => {
                  dispatch({
                    type: "patch",
                    patch: {
                      clientId: samePan.id,
                      existingClient: true,
                      pan: samePan.pan ?? "",
                      constitution: samePan.constitution,
                    },
                  });
                  dispatch({ type: "go", step: 2 });
                }}
              >
                Use {samePan.name}
              </Button>
            }
          >
            Start the engagement for the existing client instead.
          </Banner>
        )}
        <div>
          <Button
            variant="primary"
            disabled={!canContinue}
            onClick={() => {
              dispatch({
                type: "patch",
                patch: {
                  pan: debounced,
                  constitution,
                  existingClient: false,
                  clientId: state.pan === debounced && !state.existingClient ? state.clientId : null,
                  engagementId: null,
                  jobId: null,
                },
              });
              dispatch({ type: "go", step: 1 });
            }}
            data-continue
          >
            Continue
          </Button>
        </div>
      </section>

      <section className="flex flex-col gap-3 border-t border-rule pt-6">
        <h2 className="text-section font-medium text-ink">Or pick an existing client</h2>
        <SearchBox value={search} onChange={setSearch} placeholder="Search name or PAN" className="w-80" />
        {existing.data && existing.data.items.length > 0 && (
          <ul className="flex flex-col divide-y divide-rule rounded-panel border border-rule bg-surface">
            {existing.data.items.map((c) => (
              <li key={c.id}>
                <button
                  type="button"
                  className="flex w-full items-center justify-between gap-3 px-3 py-2 text-left hover:bg-sunk"
                  onClick={() => {
                    dispatch({
                      type: "patch",
                      patch: { clientId: c.id, existingClient: true, pan: c.pan ?? "", constitution: c.constitution },
                    });
                    dispatch({ type: "go", step: 2 });
                  }}
                >
                  <span className="min-w-0">
                    <span className="block truncate font-medium text-ink">{c.name}</span>
                    <span className="ids block text-meta text-muted">{c.pan}</span>
                  </span>
                  <span className="text-meta text-muted">{enumLabel("constitution", c.constitution)}</span>
                </button>
              </li>
            ))}
          </ul>
        )}
        {existing.data && existing.data.items.length === 0 && (search || debounced).length >= 2 && (
          <p className="text-body text-muted">No matching clients.</p>
        )}
      </section>
    </div>
  );
}

// ------------------------------------------------------------------ step 2: details
function DetailsStep({ state, onDone }: { state: WizardState; onDone: (clientId: string) => void }) {
  const client = useClient(state.clientId ?? undefined);
  const form = useDetailsForm(null);
  const create = useCreateClient();
  const patch = usePatchClient();
  const [other, setOther] = React.useState<string[]>([]);
  React.useEffect(() => {
    if (client.data) form.reset(detailsDefaults(client.data));
  }, [client.data, form]);
  return (
    <form
      className="flex flex-col gap-6"
      onSubmit={form.handleSubmit((v) => {
        setOther([]);
        const body = detailsToBody(v, state.constitution);
        const onError = (e: unknown) => setOther(applyFieldErrors(form, e));
        if (state.clientId) patch.mutate({ id: state.clientId, body }, { onSuccess: (c) => onDone(c.id), onError });
        else
          create.mutate(
            { ...body, pan: state.pan, constitution: state.constitution },
            { onSuccess: (c) => onDone(c.id), onError },
          );
      })}
    >
      <div className="flex flex-wrap gap-6 text-body">
        <div>
          <div className="text-meta text-muted">PAN</div>
          <Identifier value={state.pan} label="PAN" />
        </div>
        <div>
          <div className="text-meta text-muted">Constitution</div>
          <div className="text-ink">{enumLabel("constitution", state.constitution)}</div>
        </div>
      </div>
      <ClientDetailsFields form={form} constitution={state.constitution} />
      {other.length > 0 && (
        <p className="text-body text-danger" role="alert">
          {other.join(" ")}
        </p>
      )}
      <div>
        <Button type="submit" variant="primary" loading={create.isPending || patch.isPending} data-continue>
          {state.clientId ? "Save and continue" : "Create client and continue"}
        </Button>
      </div>
    </form>
  );
}

// ------------------------------------------------------------------ step 3: GST
function GstStep({ client, onDone }: { client: ClientDetail; onDone: () => void }) {
  const patch = usePatchClient();
  const add = useAddGstRegistration();
  const [status, setStatus] = React.useState(client.gst_registration_status || "unknown");
  const [gstin, setGstin] = React.useState("");
  const [primary, setPrimary] = React.useState(client.gst_registrations.length === 0);
  const { result } = useGstinValidation(gstin, client.pan);
  const [error, setError] = React.useState<string | null>(null);

  const addOne = () => {
    setError(null);
    add.mutate(
      { clientId: client.id, body: { gstin, registration_type: "regular", status: "active", is_primary: primary } },
      {
        onSuccess: () => {
          toast.success(`${gstin} added`);
          setGstin("");
          setPrimary(false);
        },
        onError: (e) =>
          setError(e instanceof ApiError ? [e.detail, ...e.fieldErrors.map((f) => f.message)].join(" ") : String(e)),
      },
    );
  };
  const needsGstin = status === "registered" && client.gst_registrations.length === 0;

  return (
    <div className="flex flex-col gap-6">
      <Field label="GST registration status" help="Registered clients need at least one GSTIN.">
        <Segmented
          value={status}
          onChange={setStatus}
          options={[
            { value: "registered", label: "Registered" },
            { value: "unregistered", label: "Unregistered" },
            { value: "unknown", label: "Not known" },
          ]}
          ariaLabel="GST registration status"
        />
      </Field>
      {status === "registered" && (
        <div className="flex flex-col gap-4">
          {client.gst_registrations.length > 0 && (
            <ul className="flex flex-col divide-y divide-rule rounded-panel border border-rule bg-surface">
              {client.gst_registrations.map((r) => (
                <li key={r.id} className="flex items-center justify-between gap-3 px-3 py-2">
                  <Identifier value={r.gstin} label="GSTIN" />
                  <span className="flex items-center gap-2">
                    {r.is_primary && (
                      <Chip tone="accent" icon={false}>
                        Primary
                      </Chip>
                    )}
                    <EnumChip table="gstRegStatus" value={r.status} />
                  </span>
                </li>
              ))}
            </ul>
          )}
          <div className="flex flex-col gap-3 rounded-panel border border-rule bg-surface p-4">
            <GstinInput value={gstin} onChange={setGstin} pan={client.pan} id="wz-gstin" />
            <label className="flex items-center gap-2 text-body text-ink">
              <input
                type="checkbox"
                checked={primary}
                onChange={(e) => setPrimary(e.target.checked)}
                className="h-4 w-4 accent-[rgb(var(--ink-blue))]"
              />{" "}
              Primary registration
            </label>
            <div>
              <Button size="sm" onClick={addOne} disabled={!result?.valid} loading={add.isPending}>
                <Plus /> Add GSTIN
              </Button>
            </div>
            {error && (
              <p className="text-body text-danger" role="alert">
                {error}
              </p>
            )}
          </div>
        </div>
      )}
      <div>
        <Button
          variant="primary"
          disabled={needsGstin}
          loading={patch.isPending}
          data-continue
          onClick={() => {
            if (status === client.gst_registration_status) return onDone();
            patch.mutate(
              { id: client.id, body: { gst_registration_status: status } },
              { onSuccess: onDone, onError: (e) => setError(e instanceof ApiError ? e.detail : String(e)) },
            );
          }}
        >
          Continue
        </Button>
        {needsGstin && <p className="mt-2 text-meta text-muted">Add a GSTIN, or choose another status.</p>}
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ step 4: year
function YearStep({
  client,
  state,
  onDone,
}: {
  client: ClientDetail;
  state: WizardState;
  onDone: (engagementId: string, fy: string) => void;
}) {
  const [fy, setFy] = React.useState(state.fyLabel);
  const create = useCreateEngagement();
  const options = fyOptions();
  const chosen = options.find((o) => o.label === fy) ?? options[0];
  const existing = client.engagements.find((e) => e.fy_label === fy && e.status !== "archived");
  const [error, setError] = React.useState<string | null>(null);
  const navigate = useNavigate();

  if (state.engagementId)
    return (
      <div className="flex flex-col gap-4">
        <Banner tone="ok" title={`Engagement for FY ${state.fyLabel} created`}>
          Continue to set up the team and profile.
        </Banner>
        <div>
          <Button variant="primary" onClick={() => onDone(state.engagementId!, state.fyLabel)} data-continue>
            Continue
          </Button>
        </div>
      </div>
    );

  return (
    <div className="flex flex-col gap-6">
      <Field label="Financial year">
        <RadioGroup value={fy} onValueChange={setFy} className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          {options.map((o) => (
            <label
              key={o.label}
              className={`flex cursor-pointer flex-col gap-1 rounded-panel border px-3 py-2.5 ${fy === o.label ? "border-ink bg-sunk" : "border-rule bg-surface hover:bg-sunk/60"}`}
            >
              <RadioItem value={o.label} label={<span className="tabular font-medium">FY {o.label}</span>} />
              <span className="tabular pl-6 text-meta text-muted">AY {o.ay}</span>
            </label>
          ))}
        </RadioGroup>
      </Field>
      <dl className="grid max-w-md grid-cols-2 gap-y-1 text-body">
        <dt className="text-muted">Period</dt>
        <dd className="tabular text-ink">
          1 Apr {chosen.start.slice(0, 4)} – 31 Mar {chosen.end.slice(0, 4)}
        </dd>
        <dt className="text-muted">Assessment year</dt>
        <dd className="tabular text-ink">AY {chosen.ay}</dd>
        <dt className="text-muted">Rule pack</dt>
        <dd className="text-ink">
          {isUnsupportedFy(fy) ? enumLabel("rulePack", "it2025") : enumLabel("rulePack", "it1961")}
        </dd>
      </dl>
      {isUnsupportedFy(fy) && (
        <Banner tone="warn" title="Audits for this year are not supported yet">
          FY 2026-27 onwards falls under the Income-tax Act 2025. Its rules and forms are not loaded, so procedures
          cannot run for this year.
        </Banner>
      )}
      {existing && (
        <Banner
          tone="info"
          title={`An engagement for FY ${fy} already exists`}
          action={
            <Button size="sm" onClick={() => navigate(`/e/${existing.id}`)}>
              Open existing
            </Button>
          }
        />
      )}
      {error && (
        <p className="text-body text-danger" role="alert">
          {error}
        </p>
      )}
      <div>
        <Button
          variant="primary"
          disabled={!!existing}
          loading={create.isPending}
          data-continue
          onClick={() => {
            setError(null);
            create.mutate(
              { clientId: client.id, body: { fy_label: fy } },
              {
                onSuccess: (e) => {
                  toast.success(`Engagement for FY ${fy} created`);
                  onDone(e.id, fy);
                },
                onError: (e) =>
                  setError(
                    e instanceof ApiError ? [e.detail, ...e.fieldErrors.map((f) => f.message)].join(" ") : String(e),
                  ),
              },
            );
          }}
        >
          Create engagement
        </Button>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ step 6: data
function DataStep({
  engagementId,
  state,
  dispatch,
  onFinish,
}: {
  engagementId: string;
  state: WizardState;
  dispatch: React.Dispatch<Action>;
  onFinish: () => void;
}) {
  const job = useJob(state.jobId ?? undefined);
  const snaps = useSnapshots(engagementId);
  const activate = useActivateSnapshot(engagementId);
  const snap = snaps.data?.find((s) => s.job_id === state.jobId);
  const canActivate =
    job.data?.status === "completed" && snap && (snap.status === "ready" || snap.status === "ready_with_warnings");
  React.useEffect(() => {
    if (job.data?.status === "completed") void snaps.refetch();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [job.data?.status]);
  return (
    <div className="flex flex-col gap-5">
      <TallyInstructions defaultOpen />
      <TallyUploader
        engagementId={engagementId}
        compact
        onJob={(id) => dispatch({ type: "patch", patch: { jobId: id } })}
      />
      <div className="flex flex-wrap items-center gap-2">
        {canActivate ? (
          <Button
            variant="primary"
            loading={activate.isPending}
            onClick={() =>
              activate.mutate(snap.id, {
                onSuccess: () => {
                  toast.success(`Snapshot #${snap.snapshot_no} activated`);
                  onFinish();
                },
              })
            }
          >
            Activate and open engagement
          </Button>
        ) : (
          <Button variant={state.jobId ? "primary" : "secondary"} onClick={onFinish}>
            {state.jobId ? "Open engagement" : "Skip for now"}
          </Button>
        )}
        {snap?.status === "ready_with_warnings" && (
          <span className="text-meta text-muted">Warnings must be acknowledged before procedures can run.</span>
        )}
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ dialog
export default function WizardDialog() {
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const [state, dispatch] = React.useReducer(reducer, params.get("client"), loadState);
  const client = useClient(state.clientId ?? undefined);

  React.useEffect(() => {
    try {
      sessionStorage.setItem(STORE_KEY, JSON.stringify(state));
    } catch {
      /* ignore */
    }
  }, [state]);

  const close = () => {
    try {
      sessionStorage.removeItem(STORE_KEY);
    } catch {
      /* ignore */
    }
    navigate(-1);
  };
  const finish = () => {
    const id = state.engagementId;
    try {
      sessionStorage.removeItem(STORE_KEY);
    } catch {
      /* ignore */
    }
    void queryClient.invalidateQueries({ queryKey: qk.dashboard });
    if (id) navigate(`/e/${id}`, { replace: true });
  };

  const c = client.data;
  const step = state.step;
  const constitution = c?.constitution ?? state.constitution;
  const back =
    step > 0 && !state.engagementId
      ? () => dispatch({ type: "go", step: step === 2 && state.existingClient ? 0 : step - 1 })
      : step > 4
        ? () => dispatch({ type: "go", step: step - 1 })
        : undefined;

  let body: React.ReactNode = null;
  if (step === 0) body = <ClientStep state={state} dispatch={dispatch} />;
  else if (step === 1)
    body = (
      <DetailsStep
        state={state}
        onDone={(id) => (dispatch({ type: "patch", patch: { clientId: id } }), dispatch({ type: "go", step: 2 }))}
      />
    );
  else if (!c) body = <Loader2 className="h-5 w-5 animate-spin text-muted" />;
  else if (step === 2) body = <GstStep client={c} onDone={() => dispatch({ type: "go", step: 3 })} />;
  else if (step === 3)
    body = (
      <YearStep
        client={c}
        state={state}
        onDone={(id, fy) => (
          dispatch({ type: "patch", patch: { engagementId: id, fyLabel: fy } }), dispatch({ type: "go", step: 4 })
        )}
      />
    );
  else if (step === 4 && state.engagementId)
    body = (
      <div className="flex flex-col gap-8">
        <section className="flex flex-col gap-3">
          <h2 className="text-section font-medium text-ink">Engagement team and materiality</h2>
          <TeamAndMateriality engagementId={state.engagementId} />
        </section>
        <section className="flex flex-col gap-3 border-t border-rule pt-6">
          <h2 className="text-section font-medium text-ink">Profile</h2>
          <ProfileForm engagementId={state.engagementId} />
        </section>
        {constitutionHasMembers(constitution) && (
          <section className="flex flex-col gap-3 border-t border-rule pt-6">
            <h2 className="text-section font-medium text-ink">Members</h2>
            <MembersPanel engagementId={state.engagementId} constitution={constitution} hasSnapshot={false} />
          </section>
        )}
        <div className="border-t border-rule pt-6">
          <Button variant="primary" onClick={() => dispatch({ type: "go", step: 5 })} data-continue>
            Continue to Tally data
          </Button>
        </div>
      </div>
    );
  else if (step === 5 && state.engagementId)
    body = <DataStep engagementId={state.engagementId} state={state} dispatch={dispatch} onFinish={finish} />;

  return (
    <DialogPrimitive.Root open onOpenChange={(o) => !o && close()}>
      <DialogPrimitive.Portal>
        <DialogPrimitive.Overlay className="fixed inset-0 z-50 bg-ink/30" />
        <DialogPrimitive.Content
          className="fixed inset-2 z-50 flex flex-col overflow-hidden rounded-dialog border border-rule bg-paper shadow-overlay md:inset-4"
          aria-describedby={undefined}
        >
          <header className="flex h-14 shrink-0 items-center justify-between gap-3 border-b border-rule bg-surface px-5">
            <div className="flex items-center gap-4">
              <Logo />
              <DialogPrimitive.Title className="text-body font-medium text-ink">New engagement</DialogPrimitive.Title>
              {c && <span className="hidden text-body text-muted md:inline">— {c.name}</span>}
            </div>
            <DialogPrimitive.Close
              className="rounded-input p-1.5 text-muted hover:bg-sunk hover:text-ink"
              aria-label="Close wizard"
            >
              <X className="h-4 w-4" />
            </DialogPrimitive.Close>
          </header>
          <div className="flex min-h-0 flex-1">
            <aside className="hidden w-64 shrink-0 border-r border-rule bg-surface p-4 md:block">
              <Stepper
                steps={STEPS}
                current={step}
                maxReached={state.maxReached}
                onJump={(i) =>
                  (i >= 2 && !c) || (i >= 4 && !state.engagementId) || (i === 1 && state.existingClient)
                    ? undefined
                    : dispatch({ type: "go", step: i })
                }
              />
            </aside>
            <main className="min-w-0 flex-1 overflow-y-auto">
              <div className="mx-auto flex max-w-3xl flex-col gap-6 px-6 py-8">
                <div className="flex items-center gap-3">
                  {back && (
                    <Button variant="subtle" size="icon" onClick={back} aria-label="Back">
                      <ArrowLeft />
                    </Button>
                  )}
                  <div>
                    <p className="tabular text-meta text-muted">
                      Step {step + 1} of {STEPS.length}
                    </p>
                    <h1 className="text-title font-medium text-ink">{STEPS[step].title}</h1>
                  </div>
                </div>
                {body}
              </div>
            </main>
          </div>
        </DialogPrimitive.Content>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  );
}

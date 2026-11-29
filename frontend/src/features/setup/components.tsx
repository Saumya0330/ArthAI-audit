import * as React from "react";
import type { ColumnDef } from "@tanstack/react-table";
import { Pencil, Plus, Trash2 } from "lucide-react";
import { toast } from "sonner";
import Big from "big.js";
import { ApiError } from "@/api/errors";
import type { Member, Profile, TbLine, Page } from "@/api/types";
import { api, unwrap } from "@/api/client";
import { useQuery } from "@tanstack/react-query";
import { Button } from "@/components/ui/button";
import { Field, Input, NativeSelect, Segmented, Switch, Textarea } from "@/components/ui/form-controls";
import { Dialog, DialogContent, DialogFooter } from "@/components/ui/overlay";
import { Panel, Skeleton } from "@/components/ui/misc";
import { DataTable } from "@/components/data/DataTable";
import { Chip, DateText, Pct } from "@/components/data/display";
import { ConfirmDialog } from "@/components/overlays/ConfirmDialog";
import { ErrorPanel } from "@/components/feedback/feedback";
import { enumLabel, enumOptions } from "@/lib/enums";
import { useDebounced } from "@/lib/hooks";
import { cn } from "@/lib/utils";
import { useConstitutions } from "@/features/clients/api";
import { validatePan } from "@/features/clients/api";
import { useFirmUsers } from "@/features/home/api";
import { InputField } from "@/features/inputs/InputField";
import {
  useInputDefinitions,
  useInputs,
  useMemberMutations,
  useMembers,
  useProfile,
  useSaveProfile,
} from "@/features/engagement/api";

// =================================================================== Profile (§6.5)
const TRI = [
  { value: "yes", label: "Yes" },
  { value: "no", label: "No" },
  { value: "unknown", label: "Not known" },
];

interface Question {
  key: keyof Profile;
  label: string;
  help: string;
}
const TRI_QUESTIONS: Question[] = [
  {
    key: "cash_receipts_within_limit",
    label: "Cash receipts within the limit for the higher turnover threshold?",
    help: "Aggregate cash receipts as declared by the client.",
  },
  {
    key: "cash_payments_within_limit",
    label: "Cash payments within the limit for the higher turnover threshold?",
    help: "Aggregate cash payments as declared by the client.",
  },
  {
    key: "declared_profit_below_presumptive",
    label: "Profit declared below the presumptive rate?",
    help: "Only relevant when a presumptive scheme applies.",
  },
  {
    key: "sec_44ad4_applicable",
    label: "Section 44AD(4) applies?",
    help: "The client opted out of 44AD within the lock-in period.",
  },
  {
    key: "income_exceeds_basic_exemption",
    label: "Income exceeds the basic exemption limit?",
    help: "As declared by the client.",
  },
];

export function ProfileForm({
  engagementId,
  locked,
  onSaved,
}: {
  engagementId: string;
  locked?: boolean;
  onSaved?: () => void;
}) {
  const q = useProfile(engagementId);
  const save = useSaveProfile(engagementId);
  const [draft, setDraft] = React.useState<Profile | null>(null);
  const [error, setError] = React.useState<string | null>(null);
  React.useEffect(() => {
    if (q.data) setDraft(q.data);
  }, [q.data]);

  if (q.error) return <ErrorPanel error={q.error} onRetry={() => void q.refetch()} />;
  if (!draft)
    return (
      <div className="flex flex-col gap-3">
        <Skeleton className="h-8 w-full" />
        <Skeleton className="h-8 w-full" />
        <Skeleton className="h-8 w-2/3" />
      </div>
    );

  const set = <K extends keyof Profile>(k: K, v: Profile[K]) => setDraft((d) => (d ? { ...d, [k]: v } : d));
  const dirty = JSON.stringify(draft) !== JSON.stringify(q.data);
  const showProfession = draft.activity_type === "profession" || draft.activity_type === "both";
  const otherLaw = draft.audited_under_other_law === "yes";
  const otherLawMissing = otherLaw && !draft.other_law_name?.trim();
  const moneyOk = (v: string | null) => !v || /^\d+(\.\d{1,2})?$/.test(v.replace(/,/g, ""));

  const submit = () => {
    setError(null);
    const body: Partial<Profile> = { ...draft };
    delete (body as Record<string, unknown>).engagement_id;
    delete (body as Record<string, unknown>).updated_at;
    if (!showProfession) body.profession_category = null;
    if (!otherLaw) {
      body.other_law_name = null;
      body.other_audit_report_date = null;
    }
    body.declared_turnover = draft.declared_turnover ? draft.declared_turnover.replace(/,/g, "") : null;
    body.declared_gross_receipts = draft.declared_gross_receipts
      ? draft.declared_gross_receipts.replace(/,/g, "")
      : null;
    save.mutate(body, {
      onSuccess: () => {
        toast.success("Profile saved");
        onSaved?.();
      },
      onError: (e) =>
        setError(
          e instanceof ApiError
            ? [e.detail, ...e.fieldErrors.map((f) => `${f.field}: ${f.message}`)].join(" ")
            : String(e),
        ),
    });
  };

  return (
    <form
      className="flex flex-col gap-6"
      onSubmit={(e) => {
        e.preventDefault();
        submit();
      }}
    >
      <p className="max-w-prose text-body text-muted">
        These are the client's declarations; applicability is computed from the books in Form 3CD.
      </p>
      <fieldset disabled={locked} className="grid grid-cols-1 gap-5 lg:grid-cols-2">
        <Field label="Activity" help="Business, profession, or both.">
          <NativeSelect value={draft.activity_type} onChange={(e) => set("activity_type", e.target.value)}>
            {enumOptions("activityType").map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </NativeSelect>
        </Field>
        {showProfession ? (
          <Field
            label="Profession category"
            htmlFor="profession_category"
            help="For example legal, medical, engineering, accountancy."
          >
            <Input
              id="profession_category"
              value={draft.profession_category ?? ""}
              onChange={(e) => set("profession_category", e.target.value || null)}
            />
          </Field>
        ) : (
          <div className="hidden lg:block" />
        )}
        <Field label="Presumptive scheme" help="The scheme the client says it follows, if any.">
          <NativeSelect value={draft.presumptive_scheme} onChange={(e) => set("presumptive_scheme", e.target.value)}>
            {enumOptions("presumptiveScheme").map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </NativeSelect>
        </Field>
        <Field label="Tax regime" help="As opted by the client for this year.">
          <NativeSelect value={draft.tax_regime_opted} onChange={(e) => set("tax_regime_opted", e.target.value)}>
            {enumOptions("taxRegime").map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </NativeSelect>
        </Field>
        <Field
          label="Declared turnover"
          htmlFor="declared_turnover"
          error={moneyOk(draft.declared_turnover) ? undefined : "Enter an amount like 12500000.00"}
          help="Rupees, as declared."
        >
          <Input
            id="declared_turnover"
            inputMode="decimal"
            className="text-right tabular"
            value={draft.declared_turnover ?? ""}
            onChange={(e) => set("declared_turnover", e.target.value || null)}
          />
        </Field>
        <Field
          label="Declared gross receipts"
          htmlFor="declared_gross_receipts"
          error={moneyOk(draft.declared_gross_receipts) ? undefined : "Enter an amount like 2500000.00"}
          help="For professions."
        >
          <Input
            id="declared_gross_receipts"
            inputMode="decimal"
            className="text-right tabular"
            value={draft.declared_gross_receipts ?? ""}
            onChange={(e) => set("declared_gross_receipts", e.target.value || null)}
          />
        </Field>
      </fieldset>

      <fieldset disabled={locked} className="flex flex-col divide-y divide-rule rounded-panel border border-rule">
        {[
          ...TRI_QUESTIONS,
          {
            key: "audited_under_other_law" as const,
            label: "Accounts audited under another law?",
            help: "For example a co-operative societies Act or a trust Act.",
          },
        ].map((qn) => (
          <div key={qn.key} className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
            <div className="min-w-0 max-w-xl">
              <p className="text-body text-ink">{qn.label}</p>
              <p className="text-meta text-muted">{qn.help}</p>
            </div>
            <Segmented
              size="sm"
              value={String(draft[qn.key] ?? "unknown")}
              options={TRI}
              onChange={(v) => set(qn.key, v as never)}
              disabled={locked}
              ariaLabel={qn.label}
            />
          </div>
        ))}
        {otherLaw && (
          <div className="grid grid-cols-1 gap-4 px-4 py-3 md:grid-cols-2">
            <Field
              label="Name of the other law"
              htmlFor="other_law_name"
              required
              error={otherLawMissing ? "Required when audited under another law" : undefined}
            >
              <Input
                id="other_law_name"
                value={draft.other_law_name ?? ""}
                onChange={(e) => set("other_law_name", e.target.value || null)}
                aria-invalid={otherLawMissing}
              />
            </Field>
            <Field label="Date of that audit report" htmlFor="other_audit_report_date">
              <Input
                id="other_audit_report_date"
                type="date"
                value={draft.other_audit_report_date ?? ""}
                onChange={(e) => set("other_audit_report_date", e.target.value || null)}
              />
            </Field>
          </div>
        )}
      </fieldset>

      <Field label="Notes" htmlFor="profile-notes">
        <Textarea
          id="profile-notes"
          disabled={locked}
          value={draft.notes ?? ""}
          onChange={(e) => set("notes", e.target.value || null)}
          rows={2}
        />
      </Field>
      {error && (
        <p className="text-body text-danger" role="alert">
          {error}
        </p>
      )}
      {!locked && (
        <div className="flex items-center justify-end gap-2">
          {draft.updated_at && (
            <span className="mr-auto text-meta text-muted">
              Last saved <DateText value={draft.updated_at} time />
            </span>
          )}
          <Button type="button" variant="ghost" disabled={!dirty} onClick={() => q.data && setDraft(q.data)}>
            Discard changes
          </Button>
          <Button
            type="submit"
            variant="primary"
            disabled={
              (!dirty && !!q.data?.updated_at) ||
              otherLawMissing ||
              !moneyOk(draft.declared_turnover) ||
              !moneyOk(draft.declared_gross_receipts)
            }
            loading={save.isPending}
          >
            Save profile
          </Button>
        </div>
      )}
    </form>
  );
}

// =================================================================== Members (§6.6)
const EXTRA_ROLES: Record<string, string[]> = {
  partnership_firm: ["partner"],
  llp: ["designated_partner", "partner"],
  huf: ["karta", "coparcener"],
  aop: ["member"],
  boi: ["member"],
  trust: ["trustee", "beneficiary"],
};

export function rolesFor(
  constitution: string | null | undefined,
  required: Record<string, number> | undefined,
): string[] {
  const set = new Set([...Object.keys(required ?? {}), ...(EXTRA_ROLES[constitution ?? ""] ?? [])]);
  return set.size ? [...set] : ["member"];
}

export const constitutionHasMembers = (c: string | null | undefined) => !!c && c in EXTRA_ROLES;

function LedgerCombobox({
  engagementId,
  value,
  onChange,
  hasSnapshot,
  id,
}: {
  engagementId: string;
  value: string;
  onChange: (v: string) => void;
  hasSnapshot: boolean;
  id?: string;
}) {
  const debounced = useDebounced(value, 300);
  const listId = React.useId();
  const q = useQuery({
    queryKey: ["explorer", engagementId, "ledger-search", debounced],
    queryFn: () =>
      unwrap<Page<TbLine>>(
        api.GET("/api/v1/engagements/{engagement_id}/explorer/ledgers", {
          params: { path: { engagement_id: engagementId }, query: { search: debounced, limit: 20 } },
        }),
      ),
    enabled: hasSnapshot && debounced.length > 0,
    retry: false,
  });
  return (
    <>
      <Input
        id={id}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        list={hasSnapshot ? listId : undefined}
        placeholder={hasSnapshot ? "Start typing a ledger name" : "Ledger name as in Tally"}
      />
      {hasSnapshot && (
        <datalist id={listId}>
          {q.data?.items.map((l) => (
            <option key={l.ledger_id} value={l.ledger_name}>
              {l.group_path}
            </option>
          ))}
        </datalist>
      )}
    </>
  );
}

const EMPTY_MEMBER: Partial<Member> = {
  name: "",
  pan: "",
  role: "",
  profit_share_pct: "",
  is_working_partner: false,
  capital_interest_rate_per_deed: "",
  remuneration_terms: "",
  capital_ledger_name: "",
  joined_on: "",
  left_on: "",
  deed_date: "",
};

function MemberDialog({
  open,
  onOpenChange,
  engagementId,
  member,
  roles,
  hasSnapshot,
}: {
  open: boolean;
  onOpenChange: (o: boolean) => void;
  engagementId: string;
  member: Member | null;
  roles: string[];
  hasSnapshot: boolean;
}) {
  const { create, patch } = useMemberMutations(engagementId);
  const [m, setM] = React.useState<Partial<Member>>(EMPTY_MEMBER);
  const [panMsg, setPanMsg] = React.useState<string | null>(null);
  const [error, setError] = React.useState<string | null>(null);
  React.useEffect(() => {
    if (!open) return;
    setM(
      member
        ? { ...EMPTY_MEMBER, ...Object.fromEntries(Object.entries(member).map(([k, v]) => [k, v ?? ""])) }
        : { ...EMPTY_MEMBER, role: roles[0] },
    );
    setError(null);
    setPanMsg(null);
  }, [open, member, roles]);

  const pan = useDebounced((m.pan ?? "").toUpperCase().trim(), 400);
  React.useEffect(() => {
    let cancel = false;
    if (pan.length !== 10) {
      setPanMsg(null);
      return;
    }
    validatePan(pan)
      .then((r) => !cancel && setPanMsg(r.valid ? null : r.errors.map((e) => e.message).join(" ")))
      .catch(() => undefined);
    return () => {
      cancel = true;
    };
  }, [pan]);

  const set = (k: keyof Member, v: string | boolean) => setM((p) => ({ ...p, [k]: v }));
  const pctOk = (v: unknown) => !v || /^\d+(\.\d{1,4})?$/.test(String(v));
  const valid =
    !!m.name?.trim() && !!m.role && pctOk(m.profit_share_pct) && pctOk(m.capital_interest_rate_per_deed) && !panMsg;

  const save = () => {
    const nn = (v: unknown) => (v === "" || v === undefined ? null : v);
    const body: Partial<Member> = {
      name: m.name?.trim(),
      pan: (nn(m.pan?.toUpperCase().trim()) as string | null) ?? null,
      role: m.role,
      profit_share_pct: nn(m.profit_share_pct) as string | null,
      is_working_partner: !!m.is_working_partner,
      capital_interest_rate_per_deed: nn(m.capital_interest_rate_per_deed) as string | null,
      remuneration_terms: nn(m.remuneration_terms) as string | null,
      capital_ledger_name: nn(m.capital_ledger_name) as string | null,
      joined_on: nn(m.joined_on) as string | null,
      left_on: nn(m.left_on) as string | null,
      deed_date: nn(m.deed_date) as string | null,
    };
    const opts = {
      onSuccess: () => {
        toast.success(member ? "Member updated" : "Member added");
        onOpenChange(false);
      },
      onError: (e: unknown) =>
        setError(e instanceof ApiError ? [e.detail, ...e.fieldErrors.map((f) => f.message)].join(" ") : String(e)),
    };
    if (member) patch.mutate({ memberId: member.id, body }, opts);
    else create.mutate(body, opts);
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent title={member ? `Edit ${member.name}` : "Add member"} size="lg">
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          <Field label="Name" required htmlFor="m-name">
            <Input id="m-name" value={m.name ?? ""} onChange={(e) => set("name", e.target.value)} />
          </Field>
          <Field label="PAN" htmlFor="m-pan" error={panMsg ?? undefined}>
            <Input
              id="m-pan"
              className="ids"
              maxLength={10}
              value={m.pan ?? ""}
              onChange={(e) => set("pan", e.target.value.toUpperCase())}
              aria-invalid={!!panMsg}
            />
          </Field>
          <Field label="Role" required htmlFor="m-role">
            <NativeSelect id="m-role" value={m.role ?? ""} onChange={(e) => set("role", e.target.value)}>
              {roles.map((r) => (
                <option key={r} value={r}>
                  {enumLabel("memberRole", r)}
                </option>
              ))}
            </NativeSelect>
          </Field>
          <Field
            label="Profit share"
            htmlFor="m-share"
            help="Percent, e.g. 50"
            error={pctOk(m.profit_share_pct) ? undefined : "Enter a number like 50"}
          >
            <Input
              id="m-share"
              inputMode="decimal"
              className="text-right tabular"
              value={String(m.profit_share_pct ?? "")}
              onChange={(e) => set("profit_share_pct", e.target.value)}
            />
          </Field>
          <Field
            label="Interest on capital per deed"
            htmlFor="m-rate"
            help="Percent per year"
            error={pctOk(m.capital_interest_rate_per_deed) ? undefined : "Enter a number like 12"}
          >
            <Input
              id="m-rate"
              inputMode="decimal"
              className="text-right tabular"
              value={String(m.capital_interest_rate_per_deed ?? "")}
              onChange={(e) => set("capital_interest_rate_per_deed", e.target.value)}
            />
          </Field>
          <Field
            label="Capital ledger"
            htmlFor="m-ledger"
            help={hasSnapshot ? "Pick from the Tally ledgers." : "Free text until Tally data is loaded."}
          >
            <LedgerCombobox
              id="m-ledger"
              engagementId={engagementId}
              hasSnapshot={hasSnapshot}
              value={String(m.capital_ledger_name ?? "")}
              onChange={(v) => set("capital_ledger_name", v)}
            />
          </Field>
          <Field label="Remuneration terms" htmlFor="m-rem" className="md:col-span-2">
            <Textarea
              id="m-rem"
              rows={2}
              value={String(m.remuneration_terms ?? "")}
              onChange={(e) => set("remuneration_terms", e.target.value)}
            />
          </Field>
          <Field label="Joined on" htmlFor="m-joined">
            <Input
              id="m-joined"
              type="date"
              value={String(m.joined_on ?? "")}
              onChange={(e) => set("joined_on", e.target.value)}
            />
          </Field>
          <Field label="Left on" htmlFor="m-left">
            <Input
              id="m-left"
              type="date"
              value={String(m.left_on ?? "")}
              onChange={(e) => set("left_on", e.target.value)}
            />
          </Field>
          <Field label="Deed date" htmlFor="m-deed">
            <Input
              id="m-deed"
              type="date"
              value={String(m.deed_date ?? "")}
              onChange={(e) => set("deed_date", e.target.value)}
            />
          </Field>
          <label className="flex items-center gap-2 self-end pb-1.5 text-body text-ink">
            <Switch checked={!!m.is_working_partner} onCheckedChange={(v) => set("is_working_partner", v)} /> Working
            partner
          </label>
        </div>
        {error && (
          <p className="mt-3 text-body text-danger" role="alert">
            {error}
          </p>
        )}
        <DialogFooter>
          <Button variant="ghost" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button variant="primary" disabled={!valid} loading={create.isPending || patch.isPending} onClick={save}>
            {member ? "Save member" : "Add member"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export function MembersPanel({
  engagementId,
  constitution,
  locked,
  hasSnapshot,
}: {
  engagementId: string;
  constitution: string | null | undefined;
  locked?: boolean;
  hasSnapshot: boolean;
}) {
  const q = useMembers(engagementId);
  const consts = useConstitutions();
  const { remove } = useMemberMutations(engagementId);
  const [editing, setEditing] = React.useState<Member | null>(null);
  const [adding, setAdding] = React.useState(false);
  const [deleting, setDeleting] = React.useState<Member | null>(null);
  const ref = consts.data?.find((c) => c.code === constitution);
  const roles = rolesFor(constitution, ref?.required_member_roles);

  const total = React.useMemo(() => {
    try {
      return (q.data ?? []).reduce((a, m) => a.plus(new Big(m.profit_share_pct || "0")), new Big(0));
    } catch {
      return null;
    }
  }, [q.data]);
  const totalOk = total !== null && total.eq(100);

  const columns = React.useMemo<ColumnDef<Member, unknown>[]>(
    () => [
      {
        header: "Name",
        id: "name",
        meta: { fixed: true },
        cell: ({ row }) => <span className="font-medium">{row.original.name}</span>,
      },
      { header: "PAN", id: "pan", cell: ({ row }) => <span className="ids">{row.original.pan ?? "–"}</span> },
      { header: "Role", id: "role", cell: ({ row }) => enumLabel("memberRole", row.original.role) },
      {
        header: "Share",
        id: "share",
        meta: { align: "right" },
        cell: ({ row }) => <Pct value={row.original.profit_share_pct} />,
      },
      { header: "Working", id: "working", cell: ({ row }) => (row.original.is_working_partner ? "Yes" : "No") },
      {
        header: "Interest per deed",
        id: "rate",
        meta: { align: "right" },
        cell: ({ row }) => <Pct value={row.original.capital_interest_rate_per_deed} />,
      },
      {
        header: "Capital ledger",
        id: "ledger",
        cell: ({ row }) => row.original.capital_ledger_name ?? <span className="text-muted">–</span>,
      },
      {
        header: "",
        id: "actions",
        meta: { fixed: true, align: "right" },
        cell: ({ row }) =>
          !locked && (
            <span className="inline-flex gap-1">
              <Button
                size="icon-sm"
                variant="subtle"
                aria-label={`Edit ${row.original.name}`}
                onClick={() => setEditing(row.original)}
              >
                <Pencil />
              </Button>
              <Button
                size="icon-sm"
                variant="subtle"
                aria-label={`Remove ${row.original.name}`}
                onClick={() => setDeleting(row.original)}
              >
                <Trash2 />
              </Button>
            </span>
          ),
      },
    ],
    [locked],
  );

  const required = Object.entries(ref?.required_member_roles ?? {});
  return (
    <div className="flex flex-col gap-3">
      <DataTable
        caption="Members"
        columns={columns}
        data={q.data}
        loading={q.isLoading}
        error={q.error}
        onRetry={() => void q.refetch()}
        rowId={(r) => r.id}
        emptyTitle="No members yet"
        emptyBody={
          required.length
            ? `A ${enumLabel("constitution", constitution).toLowerCase()} needs at least ${required.map(([r, n]) => `${n} ${enumLabel("memberRole", r).toLowerCase()}${n > 1 ? "s" : ""}`).join(" and ")}.`
            : undefined
        }
        maxHeight="none"
        toolbar={
          q.data && q.data.length > 0 ? (
            <span className={cn("inline-flex items-center gap-2 text-body", totalOk ? "text-ok" : "text-ink")}>
              Profit shares total <span className="tabular font-medium">{total ? `${total.toString()}%` : "–"}</span>
              {!totalOk && <Chip tone="warn">Should be 100%</Chip>}
            </span>
          ) : null
        }
        actions={
          !locked && (
            <Button size="sm" variant="primary" onClick={() => setAdding(true)}>
              <Plus /> Add member
            </Button>
          )
        }
      />
      <MemberDialog
        open={adding}
        onOpenChange={setAdding}
        engagementId={engagementId}
        member={null}
        roles={roles}
        hasSnapshot={hasSnapshot}
      />
      <MemberDialog
        open={!!editing}
        onOpenChange={(o) => !o && setEditing(null)}
        engagementId={engagementId}
        member={editing}
        roles={roles}
        hasSnapshot={hasSnapshot}
      />
      <ConfirmDialog
        open={!!deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
        title={`Remove ${deleting?.name ?? "member"}?`}
        description="Members cannot be removed once an audit run exists."
        confirmLabel="Remove member"
        tone="danger"
        loading={remove.isPending}
        error={remove.error instanceof ApiError ? remove.error.detail : null}
        onConfirm={() =>
          deleting &&
          remove.mutate(deleting.id, {
            onSuccess: () => {
              toast.success("Member removed");
              setDeleting(null);
            },
          })
        }
      />
    </div>
  );
}

// =================================================================== Team & materiality
export function TeamAndMateriality({ engagementId, locked }: { engagementId: string; locked?: boolean }) {
  const defs = useInputDefinitions(engagementId);
  const inputs = useInputs(engagementId);
  const users = useFirmUsers();
  if (defs.error) return <ErrorPanel error={defs.error} onRetry={() => void defs.refetch()} />;
  if (!defs.data || !inputs.data) return <Skeleton className="h-40 w-full" />;
  const keys = defs.data.filter((d) => d.key === "engagement.team" || d.key.startsWith("materiality."));
  const userList = users.data?.map((u) => ({ id: u.id, email: u.email }));
  return (
    <div className="flex flex-col gap-4">
      {keys.map((d) => (
        <InputField
          key={d.key}
          engagementId={engagementId}
          def={d}
          current={inputs.data.items.find((i) => i.key === d.key)}
          locked={locked}
          users={d.key === "engagement.team" ? userList : undefined}
        />
      ))}
    </div>
  );
}

export function SetupPanel({
  title,
  description,
  children,
}: {
  title: string;
  description?: string;
  children: React.ReactNode;
}) {
  return (
    <Panel title={title} description={description}>
      {children}
    </Panel>
  );
}

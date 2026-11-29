/** Settings (FRONTEND_PLAN §8.22): firm, users, AI, appearance. */
import * as React from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import { Plus, Trash2 } from "lucide-react";
import { toast } from "sonner";
import { ApiError } from "@/api/errors";
import type { Address, FirmMember } from "@/api/types";
import { Page as PageFrame, PageHeader } from "@/app/AppShell";
import { setAppearance, useAppearance } from "@/app/theme";
import { THEME_PRESETS } from "@/styles/themes";
import { Button } from "@/components/ui/button";
import { Field, Input, NativeSelect, Segmented, Switch, Textarea } from "@/components/ui/form-controls";
import { LinkTabs } from "@/components/ui/tabs";
import { Panel, Skeleton } from "@/components/ui/misc";
import { DateText } from "@/components/data/display";
import { Banner, ErrorPanel } from "@/components/feedback/feedback";
import { humanize } from "@/lib/format";
import { cn } from "@/lib/utils";
import { useCreateFirmUser, useFirmUsers } from "@/features/home/api";
import { useGstStates } from "@/features/clients/api";
import {
  useAiSettings,
  useAiUsage,
  useFirmMembers,
  useFirmProfile,
  useSaveAiSettings,
  useSaveFirmMembers,
  useSaveFirmProfile,
} from "./api";

const errText = (e: unknown) =>
  e instanceof ApiError ? [e.detail, ...e.fieldErrors.map((f) => f.message)].join(" ") : String(e);

function FirmTab() {
  const profile = useFirmProfile();
  const saveProfile = useSaveFirmProfile();
  const members = useFirmMembers();
  const saveMembers = useSaveFirmMembers();
  const states = useGstStates();
  const [name, setName] = React.useState("");
  const [frn, setFrn] = React.useState("");
  const [addr, setAddr] = React.useState<Address>({ line1: "" });
  const [list, setList] = React.useState<FirmMember[]>([]);
  React.useEffect(() => {
    if (profile.data) {
      setName(profile.data.firm_name ?? "");
      setFrn(profile.data.frn ?? "");
      setAddr(profile.data.address ?? { line1: "" });
    }
  }, [profile.data]);
  React.useEffect(() => {
    if (members.data) setList(members.data);
  }, [members.data]);
  if (profile.error) return <ErrorPanel error={profile.error} />;
  if (!profile.data || !members.data) return <Skeleton className="h-64 w-full" />;
  const setA = (k: keyof Address, v: string) => setAddr((a) => ({ ...a, [k]: v || null }));
  return (
    <div className="flex flex-col gap-6">
      <Panel title="Firm profile" description="Printed on the audit report and the e-filing file.">
        <form
          className="grid grid-cols-1 gap-4 md:grid-cols-2"
          onSubmit={(e) => {
            e.preventDefault();
            saveProfile.mutate(
              { firm_name: name, frn, address: addr },
              { onSuccess: () => toast.success("Firm profile saved"), onError: (er) => toast.error(errText(er)) },
            );
          }}
        >
          <Field label="Firm name">
            <Input value={name} onChange={(e) => setName(e.target.value)} />
          </Field>
          <Field label="Firm registration number">
            <Input value={frn} onChange={(e) => setFrn(e.target.value)} />
          </Field>
          <Field label="Address line 1" className="md:col-span-2">
            <Input value={addr.line1 ?? ""} onChange={(e) => setA("line1", e.target.value)} />
          </Field>
          <Field label="Address line 2" className="md:col-span-2">
            <Input value={addr.line2 ?? ""} onChange={(e) => setA("line2", e.target.value)} />
          </Field>
          <Field label="City">
            <Input value={addr.city ?? ""} onChange={(e) => setA("city", e.target.value)} />
          </Field>
          <Field label="State">
            <NativeSelect value={addr.state_code ?? ""} onChange={(e) => setA("state_code", e.target.value)}>
              <option value="">Choose</option>
              {states.data
                ?.filter((s) => !s.legacy)
                .map((s) => (
                  <option key={s.code} value={s.code}>
                    {s.name}
                  </option>
                ))}
            </NativeSelect>
          </Field>
          <Field label="PIN code">
            <Input value={addr.pincode ?? ""} maxLength={6} onChange={(e) => setA("pincode", e.target.value)} />
          </Field>
          <div className="flex items-end justify-end md:col-span-2">
            <Button type="submit" variant="primary" loading={saveProfile.isPending}>
              Save firm profile
            </Button>
          </div>
        </form>
      </Panel>
      <Panel
        title="CA members"
        description="The members who can sign reports. A member who has signed a report cannot be removed."
      >
        <div className="flex flex-col gap-2">
          {list.map((m, i) => (
            <div
              key={m.id ?? `new-${i}`}
              className="grid grid-cols-1 items-end gap-2 md:grid-cols-[1fr_12rem_auto_auto]"
            >
              <Field label={i === 0 ? "Name" : ""}>
                <Input
                  value={m.name}
                  onChange={(e) => setList((l) => l.map((x, k) => (k === i ? { ...x, name: e.target.value } : x)))}
                  aria-label="Name"
                />
              </Field>
              <Field label={i === 0 ? "Membership number" : ""}>
                <Input
                  value={m.membership_no}
                  inputMode="numeric"
                  maxLength={6}
                  onChange={(e) =>
                    setList((l) => l.map((x, k) => (k === i ? { ...x, membership_no: e.target.value } : x)))
                  }
                  aria-label="Membership number"
                />
              </Field>
              <label className="flex h-8 items-center gap-2 text-body text-ink">
                <Switch
                  checked={m.is_partner}
                  onCheckedChange={(v) => setList((l) => l.map((x, k) => (k === i ? { ...x, is_partner: v } : x)))}
                />{" "}
                Partner
              </label>
              <Button
                size="icon"
                variant="subtle"
                aria-label={`Remove ${m.name || "member"}`}
                onClick={() => setList((l) => l.filter((_, k) => k !== i))}
              >
                <Trash2 />
              </Button>
            </div>
          ))}
          <div className="flex justify-between gap-2 pt-2">
            <Button
              size="sm"
              variant="subtle"
              onClick={() => setList((l) => [...l, { name: "", membership_no: "", is_partner: true }])}
            >
              <Plus /> Add member
            </Button>
            <Button
              variant="primary"
              loading={saveMembers.isPending}
              disabled={list.some((m) => !m.name.trim() || !/^\d{6}$/.test(m.membership_no))}
              onClick={() =>
                saveMembers.mutate(list, {
                  onSuccess: () => toast.success("Members saved"),
                  onError: (er) => toast.error(errText(er)),
                })
              }
            >
              Save members
            </Button>
          </div>
          {list.some((m) => m.membership_no && !/^\d{6}$/.test(m.membership_no)) && (
            <p className="text-meta text-danger">Membership numbers have 6 digits.</p>
          )}
        </div>
      </Panel>
    </div>
  );
}

function UsersTab() {
  const users = useFirmUsers();
  const create = useCreateFirmUser();
  const [email, setEmail] = React.useState("");
  const [error, setError] = React.useState<string | null>(null);
  return (
    <div className="flex flex-col gap-6">
      <Panel
        title="Add a user"
        description="Users sign in with their e-mail until real authentication arrives. Engagement roles (preparer, reviewer, partner) are set per engagement in its team."
      >
        <form
          className="flex flex-wrap items-end gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            setError(null);
            create.mutate(
              { email: email.trim() },
              {
                onSuccess: () => {
                  toast.success("User added");
                  setEmail("");
                },
                onError: (er) => setError(errText(er)),
              },
            );
          }}
        >
          <Field label="E-mail" error={error}>
            <Input type="email" value={email} onChange={(e) => setEmail(e.target.value)} className="w-80" />
          </Field>
          <Button type="submit" variant="primary" disabled={!email.trim()} loading={create.isPending}>
            Add user
          </Button>
        </form>
      </Panel>
      <Panel title="Users" bodyClassName="p-0">
        {!users.data ? (
          <Skeleton className="m-4 h-20" />
        ) : (
          <ul className="divide-y divide-rule">
            {users.data.map((u) => (
              <li key={u.id} className="flex items-center justify-between gap-3 px-4 py-2 text-body">
                <span className="text-ink">{u.email}</span>
                <span className="text-meta text-muted">
                  {humanize(u.role)}, added <DateText value={u.created_at} />
                </span>
              </li>
            ))}
          </ul>
        )}
      </Panel>
    </div>
  );
}

function AiTab() {
  const q = useAiSettings();
  const save = useSaveAiSettings();
  const month = new Date().toISOString().slice(0, 7);
  const usage = useAiUsage({ from: `${month}-01` });
  const [budget, setBudget] = React.useState("");
  const [style, setStyle] = React.useState("");
  React.useEffect(() => {
    if (q.data) {
      setBudget(q.data.monthly_budget_usd ?? "");
      setStyle(q.data.style_guide ?? "");
    }
  }, [q.data]);
  if (q.error) return <ErrorPanel error={q.error} />;
  if (!q.data) return <Skeleton className="h-64 w-full" />;
  const d = q.data;
  const put = (body: Record<string, unknown>, msg = "AI settings saved") =>
    save.mutate(body, { onSuccess: () => toast.success(msg), onError: (e) => toast.error(errText(e)) });
  return (
    <div className="flex flex-col gap-6">
      <Banner tone="info" title="AI suggestions always need review">
        Nothing an agent proposes changes the audit until a person accepts it. The model connection has not been
        verified live yet; any user of the firm can change these settings.
      </Banner>
      <Panel title="AI for this firm">
        <div className="flex flex-col gap-4">
          {(
            [
              ["enabled", "Switch AI on", "Shows the Assistant in every engagement."],
              [
                "use_firm_history",
                "Learn from the firm's past decisions",
                "Uses accepted and rejected suggestions of this firm.",
              ],
              ["allow_party_names", "Send party names to the model", "When off, names are masked."],
              ["debug_capture", "Debug capture", d.debug_capture_note ?? ""],
            ] as const
          ).map(([k, l, help]) => (
            <label key={k} className="flex items-start justify-between gap-4">
              <span>
                <span className="block text-body text-ink">{l}</span>
                <span className="block text-meta text-muted">{help}</span>
              </span>
              <Switch checked={!!d[k]} onCheckedChange={(v) => put({ [k]: v })} />
            </label>
          ))}
          <div className="grid grid-cols-1 gap-4 border-t border-rule pt-4 md:grid-cols-2">
            <Field label="Monthly budget (USD)" help="Empty means no limit.">
              <div className="flex gap-2">
                <Input
                  value={budget}
                  inputMode="decimal"
                  onChange={(e) => setBudget(e.target.value)}
                  className="w-40 text-right tabular"
                />
                <Button onClick={() => put({ monthly_budget_usd: budget.trim() || null })}>Save</Button>
              </div>
            </Field>
          </div>
          <Field label="Style guide for drafted text">
            <Textarea rows={3} value={style} onChange={(e) => setStyle(e.target.value)} />
          </Field>
          <div>
            <Button onClick={() => put({ style_guide: style.trim() || null })}>Save style guide</Button>
          </div>
        </div>
      </Panel>
      <Panel title="Agents" description="Switch individual agents off.">
        <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
          {d.aliases.map((a) => (
            <label
              key={a}
              className="flex items-center justify-between gap-3 rounded-input border border-rule px-3 py-2 text-body text-ink"
            >
              {humanize(a)}
              <Switch
                checked={d.alias_flags[a] !== false}
                onCheckedChange={(v) => put({ alias_flags: { ...d.alias_flags, [a]: v } })}
              />
            </label>
          ))}
        </div>
      </Panel>
      <Panel
        title="Usage this month"
        bodyClassName="p-0"
        description={usage.data ? `Cost so far $${usage.data.month_cost_usd}` : undefined}
      >
        {!usage.data ? (
          <Skeleton className="m-4 h-16" />
        ) : usage.data.items.length === 0 ? (
          <p className="px-4 py-4 text-body text-muted">No AI calls this month.</p>
        ) : (
          <table className="w-full text-table">
            <thead className="bg-sunk text-meta text-muted">
              <tr>
                {["Agent", "Model", "Calls", "Input tokens", "Output tokens", "Cost (USD)"].map((h, i) => (
                  <th key={h} className={cn("h-8 px-3 font-medium", i > 1 ? "text-right" : "text-left")}>
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {usage.data.items.map((u, i) => (
                <tr key={i} className="h-row border-t border-rule">
                  <td className="px-3">{humanize(u.alias)}</td>
                  <td className="px-3 text-muted">{u.model_id}</td>
                  <td className="num px-3">{u.calls}</td>
                  <td className="num px-3">{u.input_tokens}</td>
                  <td className="num px-3">{u.output_tokens}</td>
                  <td className="num px-3">{u.cost_usd}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Panel>
    </div>
  );
}

function AppearanceTab() {
  const a = useAppearance();
  return (
    <div className="flex flex-col gap-6">
      <Panel title="Theme">
        <Segmented
          value={a.theme}
          onChange={(v) => setAppearance({ theme: v })}
          options={[
            { value: "system", label: "Follow the system" },
            { value: "light", label: "Light" },
            { value: "dark", label: "Dark" },
          ]}
        />
      </Panel>
      <Panel title="Colours and fonts" description="Presets change the whole app at once.">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {THEME_PRESETS.map((p) => (
            <button
              key={p.id}
              type="button"
              onClick={() => setAppearance({ preset: p.id })}
              aria-pressed={a.preset === p.id}
              className={cn(
                "flex flex-col gap-2 rounded-panel border p-3 text-left",
                a.preset === p.id ? "border-ink" : "border-rule hover:border-muted/50",
              )}
            >
              <span className="flex gap-1" aria-hidden>
                {p.previewSwatches.map((c) => (
                  <span key={c} className="h-6 w-6 rounded-input border border-rule" style={{ background: c }} />
                ))}
              </span>
              <span className="text-body font-medium text-ink">{p.label}</span>
              <span className="text-meta text-muted">{p.fonts.join(" and ")}</span>
            </button>
          ))}
        </div>
      </Panel>
      <Panel title="Table density">
        <Segmented
          value={a.density}
          onChange={(v) => setAppearance({ density: v })}
          options={[
            { value: "compact", label: "Compact" },
            { value: "comfortable", label: "Comfortable" },
          ]}
        />
      </Panel>
    </div>
  );
}

export default function SettingsPage() {
  return (
    <PageFrame>
      <PageHeader title="Settings" />
      <LinkTabs
        tabs={[
          { to: "/settings/firm", label: "Firm" },
          { to: "/settings/users", label: "Users" },
          { to: "/settings/ai", label: "AI" },
          { to: "/settings/appearance", label: "Appearance" },
        ]}
      />
      <Routes>
        <Route index element={<Navigate to="/settings/firm" replace />} />
        <Route path="firm" element={<FirmTab />} />
        <Route path="users" element={<UsersTab />} />
        <Route path="ai" element={<AiTab />} />
        <Route path="appearance" element={<AppearanceTab />} />
      </Routes>
    </PageFrame>
  );
}

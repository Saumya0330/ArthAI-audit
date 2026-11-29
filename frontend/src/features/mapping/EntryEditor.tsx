/** Mapping entry editor panel: head + sub-head, tags by category, party, classification, review. */
import * as React from "react";
import { toast } from "sonner";
import { ApiError } from "@/api/errors";
import type { FsHead, MappingEntry, Party, TaxTag } from "@/api/types";
import { Button } from "@/components/ui/button";
import { Checkbox, Field, Input, NativeSelect, Switch, Textarea } from "@/components/ui/form-controls";
import { Chip, EnumChip, NetAmount } from "@/components/data/display";
import { enumOptions } from "@/lib/enums";
import { humanize } from "@/lib/format";
import { cn } from "@/lib/utils";
import Big from "big.js";

export function closingNet(e: Pick<MappingEntry, "closing_debit" | "closing_credit">): string {
  try {
    return new Big(e.closing_debit || "0").minus(new Big(e.closing_credit || "0")).toFixed(2);
  } catch {
    return "0.00";
  }
}

/** Natures that suit a ledger by its closing side (Dr: asset/expense; Cr: liability/equity/income). */
export function suitableNatures(e: MappingEntry): string[] | null {
  const n = closingNet(e);
  if (/^-?0*\.?0*$/.test(n)) return null;
  return n.startsWith("-") ? ["liability", "equity", "income"] : ["asset", "expense"];
}

export function HeadPicker({
  heads,
  value,
  sub,
  onChange,
  natures,
  disabled,
  id = "head",
}: {
  heads: FsHead[];
  value: string | null;
  sub: string | null;
  onChange: (head: string | null, sub: string | null) => void;
  natures?: string[] | null;
  disabled?: boolean;
  id?: string;
}) {
  const [all, setAll] = React.useState(false);
  const list = heads.filter(
    (h) => h.mappable && (all || !natures || !h.nature || natures.includes(h.nature) || h.code === value),
  );
  const current = heads.find((h) => h.code === value);
  const groups: [string, FsHead[]][] = [
    ["Balance sheet", list.filter((h) => h.statement === "BS")],
    ["Profit and loss", list.filter((h) => h.statement === "PL")],
  ];
  return (
    <div className="flex flex-col gap-2">
      <NativeSelect
        id={id}
        value={value ?? ""}
        disabled={disabled}
        onChange={(e) => onChange(e.target.value || null, null)}
      >
        <option value="">Not mapped</option>
        {groups.map(([g, hs]) =>
          hs.length ? (
            <optgroup key={g} label={g}>
              {hs.map((h) => (
                <option key={h.code} value={h.code}>
                  {h.label}
                </option>
              ))}
            </optgroup>
          ) : null,
        )}
      </NativeSelect>
      {current && current.sub_heads.length > 0 && (
        <NativeSelect
          aria-label="Sub-head"
          value={sub ?? ""}
          disabled={disabled}
          onChange={(e) => onChange(value, e.target.value || null)}
        >
          <option value="">No sub-head</option>
          {current.sub_heads.map((s) => (
            <option key={s.code} value={s.code}>
              {s.label}
            </option>
          ))}
        </NativeSelect>
      )}
      {natures && (
        <label className="flex items-center gap-2 text-meta text-muted">
          <Checkbox checked={all} onCheckedChange={(v) => setAll(v === true)} /> Show heads of every nature
        </label>
      )}
    </div>
  );
}

const CATEGORY_LABELS: Record<string, string> = {
  gst: "GST",
  tds: "TDS",
  nature: "Nature of expense or income",
  disallowance: "Disallowance",
  party: "Party",
};

export function TagPicker({
  tags,
  value,
  onChange,
  disabled,
}: {
  tags: TaxTag[];
  value: string[];
  onChange: (v: string[]) => void;
  disabled?: boolean;
}) {
  const byCat = React.useMemo(() => {
    const m = new Map<string, TaxTag[]>();
    tags.forEach((t) => m.set(t.category, [...(m.get(t.category) ?? []), t]));
    return [...m.entries()];
  }, [tags]);
  const set = new Set(value);
  const toggle = (t: TaxTag, on: boolean) => {
    let next = value.filter((c) => c !== t.code);
    if (on) {
      if (t.exclusive_group)
        next = next.filter((c) => tags.find((x) => x.code === c)?.exclusive_group !== t.exclusive_group);
      next.push(t.code);
    }
    onChange(next);
  };
  return (
    <div className="flex flex-col gap-3">
      {byCat.map(([cat, list]) => (
        <details key={cat} open={list.some((t) => set.has(t.code))} className="rounded-panel border border-rule">
          <summary className="flex cursor-pointer items-center justify-between px-3 py-1.5 text-body text-ink">
            {CATEGORY_LABELS[cat] ?? humanize(cat)}
            <span className="tabular text-meta text-muted">{list.filter((t) => set.has(t.code)).length || ""}</span>
          </summary>
          <ul className="flex flex-col gap-1 border-t border-rule px-3 py-2">
            {list.map((t) => (
              <li key={t.code}>
                <label className="flex items-start gap-2 text-table text-ink" title={t.description ?? undefined}>
                  {t.exclusive_group ? (
                    <input
                      type="radio"
                      name={`tag-${t.exclusive_group}`}
                      checked={set.has(t.code)}
                      disabled={disabled}
                      onChange={() => toggle(t, true)}
                      onClick={() => set.has(t.code) && toggle(t, false)}
                      className="mt-0.5 accent-[rgb(var(--ink-blue))]"
                    />
                  ) : (
                    <Checkbox
                      checked={set.has(t.code)}
                      disabled={disabled}
                      onCheckedChange={(v) => toggle(t, v === true)}
                      className="mt-0.5"
                    />
                  )}
                  <span>
                    {t.label}
                    <span className="ml-1.5 text-meta text-muted">{t.code}</span>
                  </span>
                </label>
              </li>
            ))}
          </ul>
        </details>
      ))}
    </div>
  );
}

function PartyForm({ party, onChange, disabled }: { party: Party; onChange: (p: Party) => void; disabled?: boolean }) {
  const set = <K extends keyof Party>(k: K, v: Party[K]) => onChange({ ...party, [k]: v });
  const sel = (k: keyof Party, table: Parameters<typeof enumOptions>[0], label: string) => (
    <Field label={label}>
      <NativeSelect
        value={(party[k] as string) ?? ""}
        disabled={disabled}
        onChange={(e) => set(k, (e.target.value || null) as never)}
      >
        <option value="">Not set</option>
        {enumOptions(table).map((o) => (
          <option key={o.value} value={o.value}>
            {o.label}
          </option>
        ))}
      </NativeSelect>
    </Field>
  );
  return (
    <fieldset disabled={disabled} className="grid grid-cols-1 gap-3 sm:grid-cols-2">
      {sel("party_type", "partyType", "Party type")}
      <Field label="PAN">
        <Input
          className="ids"
          maxLength={10}
          value={party.pan ?? ""}
          onChange={(e) => set("pan", e.target.value.toUpperCase() || null)}
        />
      </Field>
      <Field label="GSTIN">
        <Input
          className="ids"
          maxLength={15}
          value={party.gstin ?? ""}
          onChange={(e) => set("gstin", e.target.value.toUpperCase() || null)}
        />
      </Field>
      {sel("gst_registration_type", "partyGstType", "GST registration")}
      {sel("deductee_type", "deducteeType", "Deductee type")}
      {sel("payee_category", "payeeCategory", "Payee category (194A)")}
      {sel("msme_status", "msmeStatus", "MSME status")}
      <Field label="Udyam number">
        <Input value={party.udyam_number ?? ""} onChange={(e) => set("udyam_number", e.target.value || null)} />
      </Field>
      <Field label="MSME activity">
        <Input value={party.msme_activity ?? ""} onChange={(e) => set("msme_activity", e.target.value || null)} />
      </Field>
      <Field label="Agreed credit days (MSME)">
        <Input
          inputMode="numeric"
          value={party.msme_agreed_days ?? ""}
          onChange={(e) => set("msme_agreed_days", e.target.value ? Number.parseInt(e.target.value, 10) || null : null)}
        />
      </Field>
      <label className="flex items-center gap-2 text-body text-ink">
        <Switch
          checked={!!party.related_party?.is_related}
          onCheckedChange={(v) =>
            set("related_party", { is_related: v, relationship: party.related_party?.relationship ?? null })
          }
        />{" "}
        Related party
      </label>
      {party.related_party?.is_related && (
        <Field label="Relationship">
          <Input
            value={party.related_party.relationship ?? ""}
            onChange={(e) => set("related_party", { is_related: true, relationship: e.target.value || null })}
          />
        </Field>
      )}
      <label className="flex items-center gap-2 text-body text-ink">
        <Switch checked={!!party.is_transporter} onCheckedChange={(v) => set("is_transporter", v)} /> Transporter
      </label>
      <Field label="Lower deduction certificate">
        <Input
          value={party.lower_deduction_certificate ?? ""}
          onChange={(e) => set("lower_deduction_certificate", e.target.value || null)}
        />
      </Field>
    </fieldset>
  );
}

export interface EntryDraft {
  head_code: string | null;
  subhead_code: string | null;
  tags: string[];
  party: Party | null;
  classification_basis: string | null;
  current_portion_amount: string | null;
  reviewed: boolean;
  override_note: string | null;
  note: string | null;
}

export function draftOf(e: MappingEntry): EntryDraft {
  return {
    head_code: e.head_code,
    subhead_code: e.subhead_code,
    tags: [...e.tags],
    party: e.party ? { ...e.party } : null,
    classification_basis: e.classification_basis,
    current_portion_amount: e.current_portion_amount,
    reviewed: e.reviewed,
    override_note: e.override_note,
    note: e.note,
  };
}

/** PATCH body with only changed fields (tags as add/remove). */
export function patchBody(e: MappingEntry, d: EntryDraft): Record<string, unknown> {
  const b: Record<string, unknown> = {};
  if (d.head_code !== e.head_code || d.subhead_code !== e.subhead_code) {
    b.head_code = d.head_code;
    b.subhead_code = d.subhead_code;
  }
  const add = d.tags.filter((t) => !e.tags.includes(t));
  const remove = e.tags.filter((t) => !d.tags.includes(t));
  if (add.length) b.add_tags = add;
  if (remove.length) b.remove_tags = remove;
  if (JSON.stringify(d.party) !== JSON.stringify(e.party) && d.party) b.party = d.party;
  if (d.classification_basis !== e.classification_basis) b.classification_basis = d.classification_basis;
  if (d.current_portion_amount !== e.current_portion_amount) b.current_portion_amount = d.current_portion_amount;
  if (d.reviewed !== e.reviewed) b.reviewed = d.reviewed;
  if (d.override_note !== e.override_note) b.override_note = d.override_note;
  if (d.note !== e.note) b.note = d.note;
  return b;
}

export function EntryEditor({
  entry,
  heads,
  tags,
  editable,
  saving,
  onSave,
}: {
  entry: MappingEntry;
  heads: FsHead[];
  tags: TaxTag[];
  editable: boolean;
  saving?: boolean;
  onSave: (body: Record<string, unknown>) => Promise<unknown>;
}) {
  const [d, setD] = React.useState<EntryDraft>(() => draftOf(entry));
  const [error, setError] = React.useState<string | null>(null);
  React.useEffect(() => {
    setD(draftOf(entry));
    setError(null);
  }, [entry]);
  const head = heads.find((h) => h.code === d.head_code);
  const isBs = head?.statement === "BS";
  const isParty = /debtor|creditor|party|loan|deposit/i.test(entry.group_path) || !!entry.party;
  const body = patchBody(entry, d);
  const dirty = Object.keys(body).length > 0;

  const save = async () => {
    setError(null);
    try {
      await onSave(body);
      toast.success(`${entry.ledger_name} saved`);
    } catch (e) {
      setError(
        e instanceof ApiError
          ? [e.detail, ...e.fieldErrors.map((f) => `${f.field}: ${f.message}`)].join(" ")
          : String(e),
      );
    }
  };

  return (
    <div className="flex flex-col gap-5">
      <div>
        <h3 className="text-lead font-medium text-ink">{entry.ledger_name}</h3>
        <p className="text-meta text-muted">{entry.group_path}</p>
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <NetAmount value={closingNet(entry)} />
          {entry.provenance && <EnumChip table="provenance" value={entry.provenance} icon={false} />}
          {entry.confidence && (
            <span className="text-meta text-muted">confidence {Math.round(Number(entry.confidence) * 100)}%</span>
          )}
          {entry.needs_review && !entry.reviewed && <Chip tone="warn">Needs review</Chip>}
          {entry.rule_id && <span className="text-meta text-muted">{entry.rule_id}</span>}
        </div>
      </div>
      <Field label="Statement head" htmlFor="entry-head">
        <HeadPicker
          heads={heads}
          value={d.head_code}
          sub={d.subhead_code}
          natures={suitableNatures(entry)}
          disabled={!editable}
          onChange={(h, s) => setD((x) => ({ ...x, head_code: h, subhead_code: s }))}
          id="entry-head"
        />
      </Field>
      {isBs && (
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <Field label="Current / non-current">
            <NativeSelect
              value={d.classification_basis ?? ""}
              disabled={!editable}
              onChange={(e) => setD((x) => ({ ...x, classification_basis: e.target.value || null }))}
            >
              <option value="">Not set</option>
              {enumOptions("classificationBasis").map((o) => (
                <option key={o.value} value={o.value}>
                  {o.label}
                </option>
              ))}
            </NativeSelect>
          </Field>
          {d.classification_basis === "split" && (
            <Field label="Current portion" help="Cannot exceed the closing balance.">
              <Input
                className="text-right tabular"
                inputMode="decimal"
                disabled={!editable}
                value={d.current_portion_amount ?? ""}
                onChange={(e) => setD((x) => ({ ...x, current_portion_amount: e.target.value || null }))}
              />
            </Field>
          )}
        </div>
      )}
      <section className="flex flex-col gap-2">
        <h4 className="text-body font-medium text-ink">Tax tags</h4>
        <TagPicker tags={tags} value={d.tags} disabled={!editable} onChange={(t) => setD((x) => ({ ...x, tags: t }))} />
      </section>
      <details className="rounded-panel border border-rule" open={isParty}>
        <summary className="cursor-pointer px-3 py-2 text-body font-medium text-ink">Party details</summary>
        <div className="border-t border-rule p-3">
          <p className="mb-3 text-meta text-muted">
            MSME status is never filled in automatically; record it only from the party's declaration or Udyam
            certificate.
          </p>
          <PartyForm party={d.party ?? {}} disabled={!editable} onChange={(p) => setD((x) => ({ ...x, party: p }))} />
        </div>
      </details>
      <Field label="Override note" help="Why you changed the suggested head, for the reviewer.">
        <Textarea
          rows={2}
          disabled={!editable}
          value={d.override_note ?? ""}
          onChange={(e) => setD((x) => ({ ...x, override_note: e.target.value || null }))}
        />
      </Field>
      <Field label="Note">
        <Textarea
          rows={2}
          disabled={!editable}
          value={d.note ?? ""}
          onChange={(e) => setD((x) => ({ ...x, note: e.target.value || null }))}
        />
      </Field>
      <label className="flex items-center gap-2 text-body text-ink">
        <Switch
          checked={d.reviewed}
          disabled={!editable}
          onCheckedChange={(v) => setD((x) => ({ ...x, reviewed: v }))}
        />{" "}
        Reviewed
      </label>
      {error && (
        <p className="text-body text-danger" role="alert">
          {error}
        </p>
      )}
      {editable && (
        <div className={cn("sticky bottom-0 -mx-4 flex justify-end gap-2 border-t border-rule bg-surface px-4 py-3")}>
          <Button variant="ghost" disabled={!dirty} onClick={() => setD(draftOf(entry))}>
            Discard
          </Button>
          <Button variant="primary" disabled={!dirty} loading={saving} onClick={() => void save()}>
            Save entry
          </Button>
        </div>
      )}
      {!editable && (
        <p className="text-meta text-muted">Only a draft version can be edited. Create a draft to make changes.</p>
      )}
    </div>
  );
}

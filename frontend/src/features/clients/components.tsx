import * as React from "react";
import { useForm, type UseFormReturn } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { z } from "zod";
import { CheckCircle2, Loader2 } from "lucide-react";
import { toast } from "sonner";
import { ApiError } from "@/api/errors";
import type { Client, GstinValidation, GstRegistration } from "@/api/types";
import { Button } from "@/components/ui/button";
import { Field, Input, NativeSelect, Switch, Textarea } from "@/components/ui/form-controls";
import { Dialog, DialogContent, DialogFooter } from "@/components/ui/overlay";
import { useDebounced } from "@/lib/hooks";
import { enumOptions } from "@/lib/enums";
import { useAddGstRegistration, useGstStates, usePatchGstRegistration, validateGstin } from "./api";

// --------------------------------------------------------------- details form
export const detailsSchema = z.object({
  name: z.string().trim().min(1, "Enter the client's name"),
  trade_name: z.string().trim().optional(),
  commencement_date: z.string().optional(),
  llpin: z.string().trim().optional(),
  line1: z.string().trim().min(1, "Enter the first address line"),
  line2: z.string().trim().optional(),
  city: z.string().trim().optional(),
  district: z.string().trim().optional(),
  state_code: z.string().min(1, "Choose the state"),
  pincode: z
    .string()
    .trim()
    .optional()
    .refine((v) => !v || /^\d{6}$/.test(v), "PIN code has 6 digits"),
  nature_of_business: z.string().trim().optional(),
});
export type DetailsValues = z.infer<typeof detailsSchema>;

export function detailsDefaults(c?: Partial<Client> | null): DetailsValues {
  return {
    name: c?.name ?? "",
    trade_name: c?.trade_name ?? "",
    commencement_date: c?.commencement_date ?? "",
    llpin: c?.llpin ?? "",
    line1: c?.address?.line1 ?? "",
    line2: c?.address?.line2 ?? "",
    city: c?.address?.city ?? "",
    district: c?.address?.district ?? "",
    state_code: c?.address?.state_code ?? c?.state_code ?? "",
    pincode: c?.address?.pincode ?? "",
    nature_of_business: c?.nature_of_business ?? "",
  };
}

const nn = (v: string | undefined) => (v && v.trim() ? v.trim() : null);

export function detailsToBody(v: DetailsValues, constitution: string | null | undefined) {
  return {
    name: v.name.trim(),
    trade_name: nn(v.trade_name),
    commencement_date: nn(v.commencement_date),
    llpin: constitution === "llp" ? nn(v.llpin) : null,
    address: {
      line1: v.line1.trim(),
      line2: nn(v.line2),
      city: nn(v.city),
      district: nn(v.district),
      state_code: v.state_code,
      pincode: nn(v.pincode),
    },
    state_code: v.state_code,
    nature_of_business: nn(v.nature_of_business),
  };
}

/** Put API field errors (`address.pincode`, `llpin`…) onto the form. Returns unplaced messages. */
export function applyFieldErrors(form: UseFormReturn<DetailsValues>, err: unknown): string[] {
  if (!(err instanceof ApiError)) return [String(err)];
  const rest: string[] = [];
  for (const fe of err.fieldErrors) {
    const key = fe.field.replace(/^address\./, "") as keyof DetailsValues;
    if (key in detailsDefaults()) form.setError(key, { message: fe.message });
    else rest.push(fe.message);
  }
  if (!err.fieldErrors.length) rest.push(err.detail);
  return rest;
}

export function ClientDetailsFields({
  form,
  constitution,
  disabled,
}: {
  form: UseFormReturn<DetailsValues>;
  constitution: string | null | undefined;
  disabled?: boolean;
}) {
  const states = useGstStates();
  const { register, formState } = form;
  const e = formState.errors;
  return (
    <fieldset disabled={disabled} className="grid grid-cols-1 gap-4 md:grid-cols-2">
      <Field label="Legal name" htmlFor="name" required error={e.name?.message} className="md:col-span-2">
        <Input id="name" {...register("name")} aria-invalid={!!e.name} />
      </Field>
      <Field label="Trade name" htmlFor="trade_name" error={e.trade_name?.message}>
        <Input id="trade_name" {...register("trade_name")} />
      </Field>
      <Field label="Date of commencement" htmlFor="commencement_date" error={e.commencement_date?.message}>
        <Input id="commencement_date" type="date" {...register("commencement_date")} />
      </Field>
      {constitution === "llp" && (
        <Field
          label="LLPIN"
          htmlFor="llpin"
          error={e.llpin?.message}
          help="As on the certificate of incorporation, e.g. AAB-1234."
        >
          <Input id="llpin" className="ids" {...register("llpin")} />
        </Field>
      )}
      <Field label="Address line 1" htmlFor="line1" required error={e.line1?.message} className="md:col-span-2">
        <Input id="line1" {...register("line1")} aria-invalid={!!e.line1} />
      </Field>
      <Field label="Address line 2" htmlFor="line2" className="md:col-span-2">
        <Input id="line2" {...register("line2")} />
      </Field>
      <Field label="City" htmlFor="city">
        <Input id="city" {...register("city")} />
      </Field>
      <Field label="District" htmlFor="district">
        <Input id="district" {...register("district")} />
      </Field>
      <Field label="State" htmlFor="state_code" required error={e.state_code?.message}>
        <NativeSelect id="state_code" {...register("state_code")} aria-invalid={!!e.state_code}>
          <option value="">Choose a state</option>
          {states.data
            ?.filter((s) => !s.legacy)
            .map((s) => (
              <option key={s.code} value={s.code}>
                {s.name} ({s.code})
              </option>
            ))}
        </NativeSelect>
      </Field>
      <Field label="PIN code" htmlFor="pincode" error={e.pincode?.message}>
        <Input id="pincode" inputMode="numeric" maxLength={6} {...register("pincode")} aria-invalid={!!e.pincode} />
      </Field>
      <Field
        label="Nature of business"
        htmlFor="nature_of_business"
        className="md:col-span-2"
        help="As described in the books or the deed, e.g. wholesale trading of hardware."
      >
        <Textarea id="nature_of_business" rows={2} {...register("nature_of_business")} />
      </Field>
    </fieldset>
  );
}

export function useDetailsForm(c?: Partial<Client> | null) {
  return useForm<DetailsValues>({ resolver: zodResolver(detailsSchema), defaultValues: detailsDefaults(c) });
}

// --------------------------------------------------------------- GSTIN live validation
export function useGstinValidation(gstin: string, pan?: string | null) {
  const [result, setResult] = React.useState<GstinValidation | null>(null);
  const [loading, setLoading] = React.useState(false);
  const debounced = useDebounced(gstin.trim().toUpperCase(), 400);
  React.useEffect(() => {
    let cancelled = false;
    if (debounced.length < 15) {
      setResult(null);
      return;
    }
    setLoading(true);
    validateGstin(debounced, pan ?? undefined)
      .then((r) => !cancelled && setResult(r))
      .catch(() => !cancelled && setResult(null))
      .finally(() => !cancelled && setLoading(false));
    return () => {
      cancelled = true;
    };
  }, [debounced, pan]);
  return { result, loading };
}

export function GstinInput({
  value,
  onChange,
  pan,
  id = "gstin",
}: {
  value: string;
  onChange: (v: string) => void;
  pan?: string | null;
  id?: string;
}) {
  const { result, loading } = useGstinValidation(value, pan);
  const error = result && !result.valid ? result.errors.map((e) => e.message).join(" ") : undefined;
  return (
    <Field
      label="GSTIN"
      htmlFor={id}
      required
      error={error}
      help={
        result?.valid ? (
          <span className="inline-flex items-center gap-1 text-ok">
            <CheckCircle2 className="h-3.5 w-3.5" /> Valid — {result.state_name}
            {result.warnings.length > 0 && (
              <span className="text-warn">. {result.warnings.map((w) => w.message).join(" ")}</span>
            )}
          </span>
        ) : (
          "15 characters; the PAN inside it must be the client's PAN."
        )
      }
      aside={loading ? <Loader2 className="h-3.5 w-3.5 animate-spin text-muted" /> : null}
    >
      <Input
        id={id}
        value={value}
        onChange={(e) => onChange(e.target.value.toUpperCase().replace(/\s/g, ""))}
        maxLength={15}
        className="ids"
        aria-invalid={!!error}
        autoComplete="off"
      />
    </Field>
  );
}

// --------------------------------------------------------------- GST registration dialog
export function GstRegistrationDialog({
  open,
  onOpenChange,
  clientId,
  pan,
  existing,
}: {
  open: boolean;
  onOpenChange: (o: boolean) => void;
  clientId: string;
  pan: string | null;
  existing?: GstRegistration | null;
}) {
  const add = useAddGstRegistration();
  const patch = usePatchGstRegistration();
  const [gstin, setGstin] = React.useState(existing?.gstin ?? "");
  const [type, setType] = React.useState(existing?.registration_type ?? "regular");
  const [status, setStatus] = React.useState(existing?.status ?? "active");
  const [from, setFrom] = React.useState(existing?.effective_from ?? "");
  const [cancelled, setCancelled] = React.useState(existing?.cancelled_from ?? "");
  const [tradeName, setTradeName] = React.useState(existing?.trade_name ?? "");
  const [primary, setPrimary] = React.useState(existing?.is_primary ?? false);
  const [error, setError] = React.useState<string | null>(null);
  const { result } = useGstinValidation(existing ? "" : gstin, pan);

  React.useEffect(() => {
    if (!open) return;
    setGstin(existing?.gstin ?? "");
    setType(existing?.registration_type ?? "regular");
    setStatus(existing?.status ?? "active");
    setFrom(existing?.effective_from ?? "");
    setCancelled(existing?.cancelled_from ?? "");
    setTradeName(existing?.trade_name ?? "");
    setPrimary(existing?.is_primary ?? false);
    setError(null);
  }, [open, existing]);

  const save = () => {
    setError(null);
    const common = {
      registration_type: type,
      status,
      effective_from: from || null,
      cancelled_from: status === "cancelled" ? cancelled || null : null,
      trade_name: tradeName || null,
      is_primary: primary,
    };
    const onError = (e: unknown) =>
      setError(
        e instanceof ApiError
          ? [e.detail, ...e.fieldErrors.map((f) => f.message)].filter(Boolean).join(" ")
          : String(e),
      );
    if (existing) {
      patch.mutate(
        { id: existing.id, body: common },
        {
          onSuccess: () => {
            toast.success("Registration updated");
            onOpenChange(false);
          },
          onError,
        },
      );
    } else {
      add.mutate(
        { clientId, body: { gstin, ...common } },
        {
          onSuccess: () => {
            toast.success("Registration added");
            onOpenChange(false);
          },
          onError,
        },
      );
    }
  };

  const canSave = existing ? true : !!result?.valid && (status !== "cancelled" || !!cancelled);

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        title={existing ? `Edit ${existing.gstin}` : "Add GST registration"}
        description="Registrations are never deleted; mark them cancelled instead."
      >
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          {!existing && (
            <div className="md:col-span-2">
              <GstinInput value={gstin} onChange={setGstin} pan={pan} />
            </div>
          )}
          <Field label="Registration type" htmlFor="reg-type">
            <NativeSelect id="reg-type" value={type} onChange={(e) => setType(e.target.value)}>
              {enumOptions("gstRegType").map((o) => (
                <option key={o.value} value={o.value}>
                  {o.label}
                </option>
              ))}
            </NativeSelect>
          </Field>
          <Field label="Status" htmlFor="reg-status">
            <NativeSelect id="reg-status" value={status} onChange={(e) => setStatus(e.target.value)}>
              {enumOptions("gstRegStatus").map((o) => (
                <option key={o.value} value={o.value}>
                  {o.label}
                </option>
              ))}
            </NativeSelect>
          </Field>
          <Field label="Effective from" htmlFor="reg-from">
            <Input id="reg-from" type="date" value={from} onChange={(e) => setFrom(e.target.value)} />
          </Field>
          {status === "cancelled" && (
            <Field label="Cancelled from" htmlFor="reg-cancelled" required>
              <Input id="reg-cancelled" type="date" value={cancelled} onChange={(e) => setCancelled(e.target.value)} />
            </Field>
          )}
          <Field label="Trade name on registration" htmlFor="reg-trade" className="md:col-span-2">
            <Input id="reg-trade" value={tradeName} onChange={(e) => setTradeName(e.target.value)} />
          </Field>
          <label className="flex items-center gap-2 text-body text-ink md:col-span-2">
            <Switch checked={primary} onCheckedChange={setPrimary} /> Primary registration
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
          <Button variant="primary" onClick={save} disabled={!canSave} loading={add.isPending || patch.isPending}>
            {existing ? "Save changes" : "Add registration"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

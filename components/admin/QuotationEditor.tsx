"use client";

import { useRouter } from "next/navigation";
import { useEffect, useId, useMemo, useState, type FormEvent } from "react";
import { Plus, Send, Trash2 } from "lucide-react";

import { ActionButton, FormAlert } from "@/components/auth/ui";
import { SelectField, TextAreaField, TextField } from "@/components/forms/fields";
import { ApiError, api } from "@/lib/auth/client";
import { formatDate, numberFormat } from "@/lib/portal/labels";
import { incotermLabels, paymentPolicyOptions, unitLabels } from "@/lib/rfq/labels";
import { advanceMinor, chargeInputPattern, formatMoney, lineTotalMinor, minorToString, priceInputPattern, toScaled } from "@/lib/rfq/money";
import type { AdminQuotation } from "@/lib/rfq/types";

const INCOTERMS = Object.keys(incotermLabels);
const UNITS = Object.keys(unitLabels);

type Line = { product_id: string; name: string; quantity: string; unit: string; packaging: string; unit_price: string; batch_id: string; notes: string };
type Charge = { key: string; label: string; amount: string };
type PlanChoice = keyof typeof paymentPolicyOptions;
const PLAN_CHOICES = Object.keys(paymentPolicyOptions) as PlanChoice[];

function planChoice(q: AdminQuotation): PlanChoice {
  const p = q.content.payment_plan;
  if (!p || p.policy === "standard_70_30") return "standard_70_30";
  return p.basis === "fixed" ? "custom_fixed" : "custom_percent";
}

function fromQuotation(q: AdminQuotation) {
  const c = q.content;
  return {
    lines: c.lines.map<Line>((l) => ({
      product_id: l.product_id,
      name: `${l.product.name} ${l.product.strength}`,
      quantity: String(l.quantity),
      unit: l.unit,
      packaging: l.packaging,
      unit_price: l.unit_price ?? "",
      batch_id: l.batch_id ?? "",
      notes: l.notes ?? "",
    })),
    charges: c.charges.map<Charge>((ch, i) => ({ key: `c${i}`, label: ch.label, amount: ch.amount })),
    incoterm: c.incoterm ?? "",
    incotermPlace: c.incoterm_place ?? "",
    // Structured payment terms (P5-A). A draft prepared before P5 has none and starts from the standard policy.
    planChoice: planChoice(q),
    advancePercent: c.payment_plan?.policy === "custom" && c.payment_plan.basis === "percent" ? String(c.payment_plan.advance_percent ?? "") : "",
    advanceAmount: c.payment_plan?.basis === "fixed" ? c.payment_plan.advance_amount : "",
    advanceDescription: c.payment_plan?.advance_description ?? "",
    balanceDescription: c.payment_plan?.balance_description ?? "",
    deliveryEstimate: c.delivery_estimate ?? "",
    validityDays: String(c.validity_days),
    terms: c.terms,
    notes: c.notes ?? "",
  };
}

export function QuotationEditor({ quotation }: { quotation: AdminQuotation }) {
  const router = useRouter();
  const uid = useId();
  const [form, setForm] = useState(() => fromQuotation(quotation));
  const [version, setVersion] = useState(quotation.version);
  const [errors, setErrors] = useState<Record<string, string>>(quotation.problems ?? {});
  const [result, setResult] = useState<{ tone: "success" | "error" | "info"; text: string }>();
  const [busy, setBusy] = useState<"save" | "submit" | null>(null);
  const [dirty, setDirty] = useState(false);
  const currency = quotation.currency;
  const requested = new Map((quotation.requested ?? []).map((r) => [r.product_id, r]));

  useEffect(() => {
    if (!dirty) return;
    const warn = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);

  const preview = useMemo(() => {
    const lineTotals = form.lines.map((l) => (priceInputPattern.test(l.unit_price.trim()) ? lineTotalMinor(Number(l.quantity), l.unit_price.trim(), currency) : null));
    const subtotal = lineTotals.reduce<bigint>((sum, t) => sum + (t ?? BigInt(0)), BigInt(0));
    const charges = form.charges.reduce<bigint>((sum, c) => sum + (chargeInputPattern.test(c.amount.trim()) ? (toScaled(c.amount.trim(), 2) ?? BigInt(0)) : BigInt(0)), BigInt(0));
    const total = subtotal + charges;
    // The payment split, as the server will compute it: the advance first, the balance is always the remainder.
    let advance: bigint | null = null;
    if (form.planChoice === "standard_70_30") advance = advanceMinor(total, 70);
    else if (form.planChoice === "custom_percent" && /^\d{1,3}$/.test(form.advancePercent) && Number(form.advancePercent) <= 100) advance = advanceMinor(total, Number(form.advancePercent));
    else if (form.planChoice === "custom_fixed" && chargeInputPattern.test(form.advanceAmount.trim())) advance = toScaled(form.advanceAmount.trim(), 2);
    return {
      lineTotals: lineTotals.map((t) => (t === null ? null : minorToString(t, currency))),
      subtotal: minorToString(subtotal, currency),
      charges: minorToString(charges, currency),
      total: minorToString(total, currency),
      advance: advance === null ? null : minorToString(advance, currency),
      balance: advance === null ? null : minorToString(total - advance, currency),
      overTotal: advance !== null && advance > total,
    };
  }, [form.lines, form.charges, form.planChoice, form.advancePercent, form.advanceAmount, currency]);

  function set<K extends keyof ReturnType<typeof fromQuotation>>(key: K, value: ReturnType<typeof fromQuotation>[K]) {
    setForm((f) => ({ ...f, [key]: value }));
    setDirty(true);
  }

  function setLine(i: number, patch: Partial<Line>) {
    set("lines", form.lines.map((l, j) => (j === i ? { ...l, ...patch } : l)));
  }

  function setCharge(key: string, patch: Partial<Charge>) {
    set("charges", form.charges.map((c) => (c.key === key ? { ...c, ...patch } : c)));
  }

  function localProblems(): Record<string, string> {
    const found: Record<string, string> = {};
    form.lines.forEach((l, i) => {
      if (!/^\d+$/.test(l.quantity) || Number(l.quantity) < 1) found[`lines.${i}.quantity`] = "Enter a whole number of at least 1.";
      if (l.unit_price.trim() && !priceInputPattern.test(l.unit_price.trim())) found[`lines.${i}.unit_price`] = "Use a decimal price with up to 4 decimal places, for example 0.0450.";
      if (l.packaging.trim().length < 2) found[`lines.${i}.packaging`] = "Describe the packaging.";
    });
    form.charges.forEach((c, i) => {
      if (c.label.trim().length < 2) found[`charges.${i}.label`] = "Name the charge.";
      if (!chargeInputPattern.test(c.amount.trim())) found[`charges.${i}.amount`] = "Use an amount with up to 2 decimal places.";
    });
    if (form.planChoice === "custom_percent" && !(/^\d{1,3}$/.test(form.advancePercent) && Number(form.advancePercent) <= 100)) {
      found["payment_plan.advance_percent"] = "Enter the advance as a whole percentage from 0 to 100.";
    }
    if (form.planChoice === "custom_fixed" && !chargeInputPattern.test(form.advanceAmount.trim())) {
      found["payment_plan.advance_amount"] = "Enter the advance with up to 2 decimal places.";
    }
    const days = Number(form.validityDays);
    if (!Number.isInteger(days) || days < 7 || days > 90) found.validity_days = "Choose between 7 and 90 days.";
    return found;
  }

  async function save(): Promise<AdminQuotation | null> {
    const found = localProblems();
    setErrors(found);
    if (Object.keys(found).length) {
      setResult({ tone: "error", text: "Some fields need attention." });
      return null;
    }
    const body = {
      version,
      currency,
      lines: form.lines.map((l) => ({
        product_id: l.product_id,
        quantity: Number(l.quantity),
        unit: l.unit,
        packaging: l.packaging.trim(),
        unit_price: l.unit_price.trim() || null,
        batch_id: l.batch_id || null,
        notes: l.notes.trim() || null,
      })),
      charges: form.charges.map((c) => ({ label: c.label.trim(), amount: c.amount.trim() })),
      incoterm: form.incoterm || null,
      incoterm_place: form.incotermPlace.trim() || null,
      payment_plan: {
        ...(form.planChoice === "standard_70_30"
          ? { policy: "standard_70_30" }
          : form.planChoice === "custom_percent"
            ? { policy: "custom", basis: "percent", advance_percent: Number(form.advancePercent) }
            : { policy: "custom", basis: "fixed", advance_amount: form.advanceAmount.trim() }),
        advance_description: form.advanceDescription.trim() || null,
        balance_description: form.balanceDescription.trim() || null,
      },
      delivery_estimate: form.deliveryEstimate.trim() || null,
      validity_days: Number(form.validityDays),
      terms: form.terms,
      notes: form.notes.trim() || null,
    };
    try {
      const { quotation: saved } = await api<{ quotation: AdminQuotation }>(`/api/admin/quotations/${quotation.id}`, { method: "PUT", json: body });
      setVersion(saved.version);
      setErrors(saved.problems ?? {});
      setDirty(false);
      return saved;
    } catch (e) {
      if (e instanceof ApiError) {
        setErrors(e.fields);
        setResult({ tone: "error", text: e.message });
      } else {
        setResult({ tone: "error", text: "The quotation could not be saved." });
      }
      return null;
    }
  }

  async function onSave(event: FormEvent) {
    event.preventDefault();
    setBusy("save");
    setResult(undefined);
    const saved = await save();
    if (saved) {
      setResult({
        tone: Object.keys(saved.problems).length ? "info" : "success",
        text: Object.keys(saved.problems).length ? "Draft saved. Complete the highlighted fields before submitting." : "Draft saved. It is ready to submit for approval.",
      });
      router.refresh();
    }
    setBusy(null);
  }

  async function onSubmitForApproval() {
    setBusy("submit");
    setResult(undefined);
    const saved = await save();
    if (saved) {
      if (Object.keys(saved.problems).length) {
        setResult({ tone: "error", text: "Complete the highlighted fields before submitting for approval." });
      } else {
        try {
          await api(`/api/admin/quotations/${quotation.id}/submit`, { method: "POST", json: { version: saved.version } });
          router.refresh();
          return;
        } catch (e) {
          if (e instanceof ApiError) setErrors(e.fields);
          setResult({ tone: "error", text: e instanceof ApiError ? e.message : "The quotation could not be submitted." });
        }
      }
    }
    setBusy(null);
  }

  const field = (id: string) => `${uid}-${id}`;

  return (
    <form onSubmit={onSave} noValidate className="space-y-6">
      {result ? <FormAlert tone={result.tone} title={result.text} /> : null}

      <section aria-labelledby={field("lines")} className="rounded-3xl border border-line bg-white p-5 shadow-[var(--shadow-card)] sm:p-7">
        <h2 id={field("lines")} className="text-lg font-bold text-brand-900">Products and prices</h2>
        <p className="mt-1 text-sm text-muted">Unit prices in {currency}, up to 4 decimal places. Line totals are rounded half-up to the cent.</p>
        <ol className="mt-5 space-y-4">
          {form.lines.map((l, i) => {
            const req = requested.get(l.product_id);
            const batches = quotation.batch_options?.[l.product_id] ?? [];
            return (
              <li key={l.product_id} className="rounded-2xl border border-line p-4 sm:p-5">
                <div className="flex flex-wrap items-baseline justify-between gap-2">
                  <p className="font-semibold text-ink">
                    {i + 1}. {l.name}
                  </p>
                  {req ? (
                    <p className="text-xs text-muted">
                      Requested: {numberFormat.format(req.quantity)} {unitLabels[req.unit] ?? req.unit} · {req.packaging}
                    </p>
                  ) : null}
                </div>
                <div className="mt-4 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
                  <TextField
                    id={field(`qty-${i}`)}
                    label="Quantity"
                    inputMode="numeric"
                    value={l.quantity}
                    maxLength={8}
                    onChange={(e) => setLine(i, { quantity: e.target.value.replace(/[^\d]/g, "") })}
                    error={errors[`lines.${i}.quantity`]}
                  />
                  <SelectField id={field(`unit-${i}`)} label="Unit" value={l.unit} onChange={(e) => setLine(i, { unit: e.target.value })}>
                    {UNITS.map((u) => (
                      <option key={u} value={u}>{unitLabels[u]}</option>
                    ))}
                  </SelectField>
                  <TextField
                    id={field(`price-${i}`)}
                    label={`Unit price (${currency})`}
                    inputMode="decimal"
                    placeholder="0.0000"
                    value={l.unit_price}
                    maxLength={12}
                    onChange={(e) => setLine(i, { unit_price: e.target.value.replace(/[^\d.]/g, "") })}
                    error={errors[`lines.${i}.unit_price`]}
                  />
                  <div>
                    <p className="text-sm font-semibold text-brand-900">Line total</p>
                    <p className="mt-2 flex h-12 items-center rounded-xl bg-surface px-3.5 text-[0.9375rem] font-semibold text-ink" aria-live="polite">
                      {formatMoney(preview.lineTotals[i], currency)}
                    </p>
                  </div>
                  <TextField
                    id={field(`pack-${i}`)}
                    label="Packaging"
                    className="sm:col-span-2"
                    value={l.packaging}
                    maxLength={200}
                    onChange={(e) => setLine(i, { packaging: e.target.value })}
                    error={errors[`lines.${i}.packaging`]}
                  />
                  <SelectField
                    id={field(`batch-${i}`)}
                    label="Proposed batch"
                    optional
                    className="sm:col-span-2"
                    value={l.batch_id}
                    onChange={(e) => setLine(i, { batch_id: e.target.value })}
                    error={errors[`lines.${i}.batch_id`]}
                    hint={batches.length ? undefined : "No released batch is available for this destination."}
                  >
                    <option value="">Not specified</option>
                    {batches.map((b) => (
                      <option key={b.id} value={b.id}>
                        {b.batch_number} · expires {formatDate(b.expiry_date)} · {numberFormat.format(b.quantity_available)} {b.unit} free
                      </option>
                    ))}
                  </SelectField>
                  <TextField
                    id={field(`notes-${i}`)}
                    label="Note shown on the quotation"
                    optional
                    className="sm:col-span-2 lg:col-span-4"
                    value={l.notes}
                    maxLength={300}
                    onChange={(e) => setLine(i, { notes: e.target.value })}
                  />
                </div>
              </li>
            );
          })}
        </ol>
      </section>

      <section aria-labelledby={field("charges")} className="rounded-3xl border border-line bg-white p-5 shadow-[var(--shadow-card)] sm:p-7">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 id={field("charges")} className="text-lg font-bold text-brand-900">Additional charges</h2>
          <button
            type="button"
            disabled={form.charges.length >= 5}
            onClick={() => set("charges", [...form.charges, { key: `n${Date.now()}`, label: "", amount: "" }])}
            className="inline-flex h-10 items-center gap-1.5 rounded-xl border border-brand-800/25 px-3.5 text-sm font-semibold text-brand-800 hover:bg-brand-50 disabled:opacity-60"
          >
            <Plus className="h-4 w-4" aria-hidden="true" /> Add charge
          </button>
        </div>
        <p className="mt-1 text-sm text-muted">For example freight, insurance or documentation, as the Incoterms rule requires.</p>
        {form.charges.length ? (
          <ul className="mt-4 space-y-3">
            {form.charges.map((c, i) => (
              <li key={c.key} className="grid gap-3 sm:grid-cols-[1fr_12rem_auto] sm:items-end">
                <TextField id={field(`cl-${i}`)} label="Charge" value={c.label} maxLength={60} onChange={(e) => setCharge(c.key, { label: e.target.value })} error={errors[`charges.${i}.label`]} />
                <TextField
                  id={field(`ca-${i}`)}
                  label={`Amount (${currency})`}
                  inputMode="decimal"
                  value={c.amount}
                  maxLength={12}
                  onChange={(e) => setCharge(c.key, { amount: e.target.value.replace(/[^\d.]/g, "") })}
                  error={errors[`charges.${i}.amount`]}
                />
                <button
                  type="button"
                  onClick={() => set("charges", form.charges.filter((x) => x.key !== c.key))}
                  className="inline-flex h-12 items-center justify-center gap-1.5 rounded-xl px-3 text-sm font-semibold text-red-800 hover:bg-red-50"
                >
                  <Trash2 className="h-4 w-4" aria-hidden="true" /> Remove<span className="sr-only"> {c.label}</span>
                </button>
              </li>
            ))}
          </ul>
        ) : null}
        <dl className="ml-auto mt-6 grid max-w-xs grid-cols-[1fr_auto] gap-x-6 gap-y-1.5 border-t border-line pt-4 text-sm">
          <dt className="text-muted">Subtotal</dt>
          <dd className="text-right font-semibold text-ink">{formatMoney(preview.subtotal, currency)}</dd>
          <dt className="text-muted">Charges</dt>
          <dd className="text-right text-ink">{formatMoney(preview.charges, currency)}</dd>
          <dt className="font-bold text-brand-900">Total</dt>
          <dd className="text-right font-extrabold text-brand-900">{formatMoney(preview.total, currency)}</dd>
        </dl>
      </section>

      <section aria-labelledby={field("terms")} className="rounded-3xl border border-line bg-white p-5 shadow-[var(--shadow-card)] sm:p-7">
        <h2 id={field("terms")} className="text-lg font-bold text-brand-900">Commercial terms</h2>
        <div className="mt-5 grid gap-5 sm:grid-cols-2">
          <SelectField id={field("incoterm")} label="Incoterms® 2020 rule" value={form.incoterm} onChange={(e) => set("incoterm", e.target.value)} error={errors.incoterm}>
            <option value="">Choose…</option>
            {INCOTERMS.map((t) => (
              <option key={t} value={t}>{incotermLabels[t]}</option>
            ))}
          </SelectField>
          <TextField id={field("place")} label="Named place" value={form.incotermPlace} maxLength={120} onChange={(e) => set("incotermPlace", e.target.value)} error={errors.incoterm_place} />
          <fieldset className="grid gap-4 rounded-2xl border border-line p-4 sm:col-span-2 sm:grid-cols-2 sm:p-5" aria-describedby={field("plan-help")}>
            <legend className="px-1 text-sm font-semibold text-ink">Payment terms</legend>
            <p id={field("plan-help")} className="text-sm text-muted sm:col-span-2">
              Finance must verify the advance before dispatch; the balance is due after successful delivery. Once the buyer accepts, the order keeps exactly these terms.
            </p>
            <SelectField
              id={field("plan")}
              label="Payment policy"
              className="sm:col-span-2"
              value={form.planChoice}
              onChange={(e) => set("planChoice", e.target.value as PlanChoice)}
              error={errors.payment_plan}
            >
              {PLAN_CHOICES.map((p) => (
                <option key={p} value={p}>{paymentPolicyOptions[p]}</option>
              ))}
            </SelectField>
            {form.planChoice === "custom_percent" ? (
              <TextField id={field("advance-percent")} label="Advance (%)" inputMode="numeric" maxLength={3} hint="A whole number from 0 to 100. The balance is the rest."
                value={form.advancePercent} onChange={(e) => set("advancePercent", e.target.value.replace(/[^\d]/g, ""))}
                error={errors["payment_plan.advance_percent"]} />
            ) : null}
            {form.planChoice === "custom_fixed" ? (
              <TextField id={field("advance-amount")} label={`Advance amount (${currency})`} inputMode="decimal" maxLength={12} hint="The balance is the quotation total minus this amount."
                value={form.advanceAmount} onChange={(e) => set("advanceAmount", e.target.value)}
                error={errors["payment_plan.advance_amount"] ?? (preview.overTotal ? "The advance cannot be more than the quotation total." : undefined)} />
            ) : null}
            <TextField id={field("advance-desc")} label="Advance note" optional maxLength={120} placeholder="For example: by bank transfer"
              value={form.advanceDescription} onChange={(e) => set("advanceDescription", e.target.value)} />
            <TextField id={field("balance-desc")} label="Balance note" optional maxLength={120} placeholder="For example: on arrival of the goods"
              value={form.balanceDescription} onChange={(e) => set("balanceDescription", e.target.value)} />
            <dl className="grid grid-cols-[1fr_auto] gap-x-6 gap-y-1 text-sm sm:col-span-2" aria-live="polite">
              <dt className="text-muted">Advance, before dispatch</dt>
              <dd className="text-right font-semibold text-ink">{formatMoney(preview.advance, currency)}</dd>
              <dt className="text-muted">Balance, after delivery</dt>
              <dd className="text-right font-semibold text-ink">{formatMoney(preview.balance, currency)}</dd>
            </dl>
          </fieldset>
          <TextField
            id={field("delivery")}
            label="Delivery estimate"
            placeholder="For example: 4 to 6 weeks after order confirmation"
            value={form.deliveryEstimate}
            maxLength={200}
            onChange={(e) => set("deliveryEstimate", e.target.value)}
            error={errors.delivery_estimate}
          />
          <TextField
            id={field("validity")}
            label="Validity (days)"
            inputMode="numeric"
            hint="Counted from the day the quotation is sent."
            value={form.validityDays}
            maxLength={2}
            onChange={(e) => set("validityDays", e.target.value.replace(/[^\d]/g, ""))}
            error={errors.validity_days}
          />
          <TextAreaField
            id={field("notes")}
            label="Notes to the buyer"
            optional
            className="sm:col-span-2"
            value={form.notes}
            maxLength={1000}
            onChange={(e) => set("notes", e.target.value)}
          />
          <TextAreaField
            id={field("tc")}
            label="Terms and conditions"
            className="sm:col-span-2"
            rows={10}
            value={form.terms}
            maxLength={6000}
            onChange={(e) => set("terms", e.target.value)}
            error={errors.terms}
          />
        </div>
      </section>

      <div className="flex flex-col gap-3 rounded-3xl border border-line bg-surface p-5 sm:flex-row sm:items-center sm:justify-end sm:p-7">
        {dirty ? <p className="text-sm text-muted sm:mr-auto">You have unsaved changes.</p> : null}
        <ActionButton variant="secondary" busy={busy === "save"} busyLabel="Saving…" disabled={busy !== null}>
          Save draft
        </ActionButton>
        <ActionButton type="button" onClick={onSubmitForApproval} busy={busy === "submit"} busyLabel="Submitting…" disabled={busy !== null}>
          <Send className="h-4 w-4" aria-hidden="true" /> Save and submit for approval
        </ActionButton>
      </div>
    </form>
  );
}

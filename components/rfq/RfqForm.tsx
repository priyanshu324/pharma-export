"use client";

import { useRouter } from "next/navigation";
import { useEffect, useId, useMemo, useState, useSyncExternalStore, type FormEvent } from "react";
import { FilePlus2, Plus, Trash2 } from "lucide-react";

import { ActionButton, FormAlert } from "@/components/auth/ui";
import { SelectField, TextAreaField, TextField } from "@/components/forms/fields";
import { ApiError, api } from "@/lib/auth/client";
import { uploadRules } from "@/lib/auth/options";
import { incotermLabels, rfqDocumentLabels, unitLabels } from "@/lib/rfq/labels";
import type { BuyerRfqDetail, RfqFormOptions, RfqFormProduct } from "@/lib/rfq/types";

const OTHER = "__other";
const MAX_ITEMS = 25;
const MAX_QUANTITY = 10_000_000;

type Item = { key: string; product: RfqFormProduct; quantity: string; unit: string; packaging: string; packagingOther: string; notes: string };
type Attachment = { key: string; file: File; type: string };
type Errors = Record<string, string>;

function newItem(product: RfqFormProduct): Item {
  return {
    key: `${product.id}-${Math.random().toString(36).slice(2, 8)}`,
    product,
    quantity: "",
    unit: product.default_unit,
    packaging: product.packaging_options[0] ?? OTHER,
    packagingOther: "",
    notes: "",
  };
}

function isoDate(d: Date) {
  return d.toISOString().slice(0, 10);
}

const noSubscription = () => () => {};

/** Today's date in the browser; null while rendering on the server, so both render the same markup. */
function useToday(): string | null {
  return useSyncExternalStore(noSubscription, () => isoDate(new Date()), () => null);
}

function addDays(day: string, days: number) {
  return isoDate(new Date(Date.parse(`${day}T00:00:00Z`) + days * 86400000));
}

export function RfqForm({ initial, preselect }: { initial: RfqFormOptions; preselect?: string }) {
  const router = useRouter();
  const uid = useId();
  const [options, setOptions] = useState(initial);
  const [destination, setDestination] = useState(initial.destination);
  const [items, setItems] = useState<Item[]>(() => {
    const p = initial.products.find((x) => x.id === preselect);
    return p ? [newItem(p)] : [];
  });
  const [picker, setPicker] = useState("");
  const [location, setLocation] = useState("");
  const [requiredBy, setRequiredBy] = useState("");
  const [incoterm, setIncoterm] = useState("");
  const [requirements, setRequirements] = useState("");
  const [reference, setReference] = useState("");
  const [files, setFiles] = useState<Attachment[]>([]);
  const [errors, setErrors] = useState<Errors>({});
  const [problem, setProblem] = useState<{ tone: "error" | "info"; text: string }>();
  const [busy, setBusy] = useState(false);
  const [loadingOptions, setLoadingOptions] = useState(false);
  const today = useToday();
  const dateBounds = today ? { min: addDays(today, 7), max: addDays(today, 730) } : undefined;

  useEffect(() => {
    if (problem) document.getElementById(`${uid}-alert`)?.focus();
  }, [problem, uid]);

  const available = useMemo(() => options.products.filter((p) => !items.some((i) => i.product.id === p.id)), [options.products, items]);

  async function changeDestination(value: string) {
    setDestination(value);
    setLoadingOptions(true);
    try {
      const next = await api<RfqFormOptions>(`/api/portal/rfq-form?destination=${encodeURIComponent(value)}`);
      setOptions(next);
      const eligible = new Set(next.products.map((p) => p.id));
      const removed = items.filter((i) => !eligible.has(i.product.id));
      setItems((all) => all.filter((i) => eligible.has(i.product.id)));
      if (removed.length) {
        setProblem({
          tone: "info",
          text: `${removed.map((i) => i.product.name).join(", ")} ${removed.length === 1 ? "is" : "are"} not offered for ${value} and ${removed.length === 1 ? "was" : "were"} removed.`,
        });
      }
    } catch (e) {
      setProblem({ tone: "error", text: e instanceof ApiError ? e.message : "Could not load products for this destination." });
    } finally {
      setLoadingOptions(false);
    }
  }

  function addProduct() {
    const p = options.products.find((x) => x.id === picker);
    if (!p) {
      setErrors((e) => ({ ...e, picker: "Choose a product to add." }));
      return;
    }
    setItems((all) => [...all, newItem(p)]);
    setPicker("");
    setErrors((e) => {
      const next = { ...e };
      delete next.picker;
      delete next.items;
      return next;
    });
  }

  function updateItem(key: string, patch: Partial<Item>) {
    setItems((all) => all.map((i) => (i.key === key ? { ...i, ...patch } : i)));
  }

  function addFiles(list: FileList | null) {
    if (!list) return;
    const added = Array.from(list).map((file) => ({ key: `${file.name}-${file.size}-${Math.random().toString(36).slice(2, 6)}`, file, type: "" }));
    setFiles((all) => [...all, ...added]);
  }

  function validate(): Errors {
    const found: Errors = {};
    if (!items.length) found.items = "Add at least one product.";
    items.forEach((item, i) => {
      const n = Number(item.quantity);
      if (!/^\d+$/.test(item.quantity.trim()) || n < 1 || n > MAX_QUANTITY) found[`items.${i}.quantity`] = "Enter a whole number of at least 1.";
      const packaging = item.packaging === OTHER ? item.packagingOther.trim() : item.packaging;
      if (packaging.length < 2) found[`items.${i}.packaging`] = "Describe the packaging you need.";
    });
    if (location.trim().length < 2) found.delivery_location = "Enter the delivery city, port or airport.";
    if (requiredBy && dateBounds && (requiredBy < dateBounds.min || requiredBy > dateBounds.max)) {
      found.required_by = "Choose a date between 7 days and 2 years from today.";
    }
    if (files.length > uploadRules.maxFiles) found.documents = `Attach at most ${uploadRules.maxFiles} documents.`;
    files.forEach((f, i) => {
      if (!uploadRules.types.includes(f.file.type)) found[`documents.${i}`] = "Attach PDF, JPEG or PNG files only.";
      else if (f.file.size > uploadRules.maxBytes) found[`documents.${i}`] = "Each file must be 10 MB or smaller.";
      else if (!f.type) found[`documents.${i}`] = "Choose the document type.";
    });
    return found;
  }

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    const found = validate();
    setErrors(found);
    if (Object.keys(found).length) {
      setProblem({ tone: "error", text: "Some details need attention before you submit." });
      return;
    }
    const payload = {
      items: items.map((i) => ({
        product_id: i.product.id,
        quantity: Number(i.quantity),
        unit: i.unit,
        packaging: i.packaging === OTHER ? i.packagingOther.trim() : i.packaging,
        notes: i.notes.trim() || null,
      })),
      destination_country: destination,
      delivery_location: location.trim(),
      required_by: requiredBy || null,
      preferred_incoterm: incoterm || null,
      delivery_requirements: requirements.trim() || null,
      buyer_reference: reference.trim() || null,
    };
    const form = new FormData();
    form.append("payload", JSON.stringify(payload));
    for (const f of files) {
      form.append("documents", f.file, f.file.name);
      form.append("document_types", f.type);
    }
    setBusy(true);
    setProblem(undefined);
    try {
      const { rfq } = await api<{ rfq: BuyerRfqDetail }>("/api/portal/rfqs", { method: "POST", form });
      router.push(`/portal/rfqs/${rfq.id}?submitted=1`);
    } catch (e) {
      if (e instanceof ApiError) {
        setErrors(e.fields);
        setProblem({ tone: "error", text: e.message });
      } else {
        setProblem({ tone: "error", text: "Your request could not be submitted. Please try again." });
      }
      setBusy(false);
    }
  }

  if (!options.can_submit) {
    return <FormAlert tone="info" title="Your account can view requests but not submit them. Ask your company administrator." />;
  }

  return (
    <form onSubmit={onSubmit} noValidate className="space-y-8" aria-describedby={problem ? `${uid}-alert` : undefined}>
      {problem ? <FormAlert id={`${uid}-alert`} tone={problem.tone} title={problem.text} /> : null}

      <section aria-labelledby={`${uid}-dest`} className="rounded-3xl border border-line bg-white p-5 shadow-[var(--shadow-card)] sm:p-7">
        <h2 id={`${uid}-dest`} className="text-lg font-bold text-brand-900">1. Destination</h2>
        <p className="mt-1 text-sm text-muted">Products are offered per market. Changing the destination updates the products you can request.</p>
        <div className="mt-5 grid gap-5 sm:grid-cols-2">
          <SelectField
            id={`${uid}-destination`}
            label="Destination country"
            value={destination}
            onChange={(e) => changeDestination(e.target.value)}
            disabled={loadingOptions || busy}
            hint={options.your_market && destination !== options.your_market ? `Your company is registered in ${options.your_market}.` : undefined}
          >
            {options.markets.map((m) => (
              <option key={m} value={m}>{m}</option>
            ))}
          </SelectField>
          <TextField
            id={`${uid}-location`}
            label="Delivery city, port or airport"
            value={location}
            maxLength={120}
            onChange={(e) => setLocation(e.target.value)}
            error={errors.delivery_location}
            placeholder="For example: Kathmandu, Tribhuvan International Airport"
          />
        </div>
      </section>

      <section aria-labelledby={`${uid}-products`} className="rounded-3xl border border-line bg-white p-5 shadow-[var(--shadow-card)] sm:p-7">
        <h2 id={`${uid}-products`} className="text-lg font-bold text-brand-900">2. Products and quantities</h2>
        <p className="mt-1 text-sm text-muted">Add each product once, with the quantity and packaging you need.</p>

        <div className="mt-5 flex flex-col gap-3 sm:flex-row sm:items-end">
          <SelectField
            id={`${uid}-picker`}
            label="Product"
            className="min-w-0 flex-1"
            value={picker}
            onChange={(e) => setPicker(e.target.value)}
            error={errors.picker}
            disabled={loadingOptions || items.length >= MAX_ITEMS}
          >
            <option value="">{available.length ? "Choose a product…" : "All available products are added"}</option>
            {available.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name} {p.strength} · {p.dosage_form}
                {p.batches_available ? "" : " (no batch listed at the moment)"}
              </option>
            ))}
          </SelectField>
          <button
            type="button"
            onClick={addProduct}
            disabled={!available.length || items.length >= MAX_ITEMS}
            className="inline-flex h-12 shrink-0 items-center justify-center gap-2 rounded-xl border border-brand-800/25 bg-white px-5 font-semibold text-brand-800 hover:border-brand-800 hover:bg-brand-50 disabled:cursor-not-allowed disabled:opacity-60"
          >
            <Plus className="h-4 w-4" aria-hidden="true" /> Add product
          </button>
        </div>
        {errors.items ? <p className="mt-3 text-sm font-medium text-red-700" role="alert">{errors.items}</p> : null}

        {items.length ? (
          <ol className="mt-6 space-y-4">
            {items.map((item, i) => (
              <li key={item.key} className="rounded-2xl border border-line p-4 sm:p-5">
                <div className="flex items-start justify-between gap-3">
                  <div className="min-w-0">
                    <p className="font-semibold text-ink">
                      {i + 1}. {item.product.name} {item.product.strength}
                    </p>
                    <p className="text-xs text-muted">
                      {item.product.generic_name} · {item.product.dosage_form}
                    </p>
                    {errors[`items.${i}.product_id`] ? (
                      <p className="mt-1 text-sm font-medium text-red-700">{errors[`items.${i}.product_id`]}</p>
                    ) : null}
                  </div>
                  <button
                    type="button"
                    onClick={() => setItems((all) => all.filter((x) => x.key !== item.key))}
                    className="inline-flex shrink-0 items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-sm font-semibold text-red-800 hover:bg-red-50"
                  >
                    <Trash2 className="h-4 w-4" aria-hidden="true" /> Remove<span className="sr-only"> {item.product.name}</span>
                  </button>
                </div>
                <div className="mt-4 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
                  <TextField
                    id={`${uid}-qty-${i}`}
                    label="Quantity"
                    inputMode="numeric"
                    value={item.quantity}
                    onChange={(e) => updateItem(item.key, { quantity: e.target.value.replace(/[^\d]/g, "") })}
                    error={errors[`items.${i}.quantity`]}
                    maxLength={8}
                  />
                  <SelectField id={`${uid}-unit-${i}`} label="Unit" value={item.unit} onChange={(e) => updateItem(item.key, { unit: e.target.value })} error={errors[`items.${i}.unit`]}>
                    {options.units.map((u) => (
                      <option key={u} value={u}>{unitLabels[u] ?? u}</option>
                    ))}
                  </SelectField>
                  <SelectField
                    id={`${uid}-pack-${i}`}
                    label="Preferred packaging"
                    className="sm:col-span-2"
                    value={item.packaging}
                    onChange={(e) => updateItem(item.key, { packaging: e.target.value })}
                    error={item.packaging === OTHER ? undefined : errors[`items.${i}.packaging`]}
                  >
                    {item.product.packaging_options.map((p) => (
                      <option key={p} value={p}>{p}</option>
                    ))}
                    <option value={OTHER}>Other packaging (describe)</option>
                  </SelectField>
                  {item.packaging === OTHER ? (
                    <TextField
                      id={`${uid}-packother-${i}`}
                      label="Describe the packaging"
                      className="sm:col-span-2"
                      value={item.packagingOther}
                      maxLength={200}
                      onChange={(e) => updateItem(item.key, { packagingOther: e.target.value })}
                      error={errors[`items.${i}.packaging`]}
                    />
                  ) : null}
                  <TextField
                    id={`${uid}-notes-${i}`}
                    label="Notes for this product"
                    optional
                    className={item.packaging === OTHER ? "sm:col-span-2" : "sm:col-span-2 lg:col-span-4"}
                    value={item.notes}
                    maxLength={500}
                    onChange={(e) => updateItem(item.key, { notes: e.target.value })}
                    error={errors[`items.${i}.notes`]}
                    placeholder="For example: minimum remaining shelf life"
                  />
                </div>
              </li>
            ))}
          </ol>
        ) : (
          <p className="mt-6 rounded-2xl border border-dashed border-line p-6 text-center text-sm text-muted">No products added yet.</p>
        )}
      </section>

      <section aria-labelledby={`${uid}-delivery`} className="rounded-3xl border border-line bg-white p-5 shadow-[var(--shadow-card)] sm:p-7">
        <h2 id={`${uid}-delivery`} className="text-lg font-bold text-brand-900">3. Delivery requirements</h2>
        <div className="mt-5 grid gap-5 sm:grid-cols-2">
          <TextField
            id={`${uid}-required`}
            label="Required by"
            type="date"
            optional
            min={dateBounds?.min}
            max={dateBounds?.max}
            value={requiredBy}
            onChange={(e) => setRequiredBy(e.target.value)}
            error={errors.required_by}
            hint="At least 7 days from today."
          />
          <SelectField id={`${uid}-incoterm`} label="Preferred Incoterms® rule" optional value={incoterm} onChange={(e) => setIncoterm(e.target.value)} error={errors.preferred_incoterm}>
            <option value="">No preference</option>
            {options.incoterms.map((t) => (
              <option key={t} value={t}>{incotermLabels[t] ?? t}</option>
            ))}
          </SelectField>
          <TextAreaField
            id={`${uid}-requirements`}
            label="Delivery and documentation requirements"
            optional
            className="sm:col-span-2"
            value={requirements}
            maxLength={2000}
            onChange={(e) => setRequirements(e.target.value)}
            error={errors.delivery_requirements}
            hint="Temperature control, labelling, documents you need with the shipment, delivery windows."
          />
          <TextField
            id={`${uid}-reference`}
            label="Your reference"
            optional
            value={reference}
            maxLength={60}
            onChange={(e) => setReference(e.target.value)}
            error={errors.buyer_reference}
            hint="A tender or purchase requisition number, if you have one."
          />
        </div>
      </section>

      <section aria-labelledby={`${uid}-docs`} className="rounded-3xl border border-line bg-white p-5 shadow-[var(--shadow-card)] sm:p-7">
        <h2 id={`${uid}-docs`} className="text-lg font-bold text-brand-900">4. Supporting documents</h2>
        <p className="mt-1 text-sm text-muted">Optional. Tender documents, import permits or specifications. PDF, JPEG or PNG, up to 10 MB each, at most {uploadRules.maxFiles}.</p>
        <label
          htmlFor={`${uid}-files`}
          className="mt-5 flex cursor-pointer items-center justify-center gap-2 rounded-2xl border border-dashed border-brand-800/30 p-5 text-sm font-semibold text-brand-800 hover:bg-brand-50"
        >
          <FilePlus2 className="h-5 w-5" aria-hidden="true" /> Choose files
        </label>
        <input
          id={`${uid}-files`}
          type="file"
          multiple
          accept={uploadRules.accept}
          className="sr-only"
          onChange={(e) => {
            addFiles(e.target.files);
            e.target.value = "";
          }}
        />
        {errors.documents ? <p className="mt-2 text-sm font-medium text-red-700">{errors.documents}</p> : null}
        {files.length ? (
          <ul className="mt-4 space-y-3">
            {files.map((f, i) => (
              <li key={f.key} className="grid gap-3 rounded-2xl border border-line p-3.5 sm:grid-cols-[1fr_16rem_auto] sm:items-end">
                <div className="min-w-0 text-sm">
                  <p className="truncate font-semibold text-ink">{f.file.name}</p>
                  <p className="text-xs text-muted">{(f.file.size / 1024 / 1024).toFixed(2)} MB</p>
                  {errors[`documents.${i}`] ? <p className="mt-1 font-medium text-red-700">{errors[`documents.${i}`]}</p> : null}
                </div>
                <SelectField
                  id={`${uid}-doctype-${i}`}
                  label="Document type"
                  value={f.type}
                  onChange={(e) => setFiles((all) => all.map((x) => (x.key === f.key ? { ...x, type: e.target.value } : x)))}
                >
                  <option value="">Choose…</option>
                  {options.document_types.map((t) => (
                    <option key={t} value={t}>{rfqDocumentLabels[t] ?? t}</option>
                  ))}
                </SelectField>
                <button
                  type="button"
                  onClick={() => setFiles((all) => all.filter((x) => x.key !== f.key))}
                  className="inline-flex h-12 items-center justify-center gap-1.5 rounded-xl px-3 text-sm font-semibold text-red-800 hover:bg-red-50"
                >
                  <Trash2 className="h-4 w-4" aria-hidden="true" /> Remove<span className="sr-only"> {f.file.name}</span>
                </button>
              </li>
            ))}
          </ul>
        ) : null}
      </section>

      <div className="flex flex-col-reverse gap-4 rounded-3xl border border-line bg-surface p-5 sm:flex-row sm:items-center sm:justify-between sm:p-7">
        <p className="text-sm text-muted">
          {items.length} {items.length === 1 ? "product" : "products"} for {destination}. Prices are quoted by our sales team; submitting does not commit you to buy.
        </p>
        <ActionButton busy={busy} busyLabel="Submitting…" className="w-full sm:w-auto" disabled={loadingOptions}>
          Submit request for quotation
        </ActionButton>
      </div>
    </form>
  );
}

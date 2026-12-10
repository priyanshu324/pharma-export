"use client";

import Link from "next/link";
import { Check, FileText, MailCheck, Pencil, Trash2, Upload } from "lucide-react";
import { useEffect, useId, useState, type ChangeEvent, type FormEvent, type ReactNode } from "react";

import { SelectField, TextField } from "@/components/forms/fields";
import { ApiError, api } from "@/lib/auth/client";
import {
  authRoutes,
  businessCategories,
  countries,
  productInterests,
  uploadRules,
  verificationDocumentTypes,
} from "@/lib/auth/options";
import { ActionButton, FormAlert, PasswordField, emailPattern, passwordHint, passwordProblem } from "./ui";

type Data = {
  full_name: string;
  email: string;
  phone: string;
  password: string;
  confirm: string;
  legal_name: string;
  country: string;
  country_other: string;
  line1: string;
  line2: string;
  city: string;
  region: string;
  postal_code: string;
  registration_number: string;
  tax_id: string;
  licence_number: string;
  licence_authority: string;
  licence_expiry: string;
  business_category: string;
  interests: string[];
  declaration: boolean;
};

type Doc = { key: string; file: File; type: string };
type FieldKey = keyof Data | "documents";
type Errors = Partial<Record<FieldKey, string>>;

const empty: Data = {
  full_name: "", email: "", phone: "", password: "", confirm: "",
  legal_name: "", country: "", country_other: "", line1: "", line2: "", city: "", region: "", postal_code: "",
  registration_number: "", tax_id: "",
  licence_number: "", licence_authority: "", licence_expiry: "", business_category: "", interests: [],
  declaration: false,
};

const steps = [
  { title: "Account", description: "Your sign-in details." },
  { title: "Company", description: "Legal and address details of the buying company." },
  { title: "Verification", description: "Licences, business profile and supporting documents." },
  { title: "Review & submit", description: "Check everything, then send your application for verification." },
] as const;

const stepFields: FieldKey[][] = [
  ["full_name", "email", "phone", "password", "confirm"],
  ["legal_name", "country", "country_other", "line1", "line2", "city", "region", "postal_code", "registration_number", "tax_id"],
  ["licence_number", "licence_authority", "licence_expiry", "business_category", "interests", "documents"],
  ["declaration"],
];

const PHONE = /^\+?[0-9][0-9 ()-]{6,19}$/;

/** Backend field paths (backend/app/models.py) mapped to this form's fields. */
const serverFields: Record<string, FieldKey> = {
  "account.full_name": "full_name",
  "account.email": "email",
  "account.phone": "phone",
  "account.password": "password",
  "company.legal_name": "legal_name",
  "company.country": "country",
  company: "country_other",
  "company.country_other": "country_other",
  "company.address.line1": "line1",
  "company.address.line2": "line2",
  "company.address.city": "city",
  "company.address.region": "region",
  "company.address.postal_code": "postal_code",
  "company.registration_number": "registration_number",
  "company.tax_id": "tax_id",
  verification: "licence_number",
  "verification.importer_licence_number": "licence_number",
  "verification.importer_licence_authority": "licence_authority",
  "verification.importer_licence_expiry": "licence_expiry",
  "verification.business_category": "business_category",
  "verification.product_interests": "interests",
  documents: "documents",
  declaration: "declaration",
};

function mapServerField(path: string): FieldKey | undefined {
  return serverFields[path] ?? serverFields[path.replace(/\.\d+$/, "")];
}

const fieldId = (key: FieldKey) => `reg-${key.replace(/_/g, "-")}`;

function formatBytes(bytes: number): string {
  return bytes < 1024 * 1024 ? `${Math.max(1, Math.round(bytes / 1024))} KB` : `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}


function validateStep(step: number, d: Data, docs: Doc[]): Errors {
  const e: Errors = {};
  if (step === 0) {
    if (d.full_name.trim().length < 2) e.full_name = "Enter your full name.";
    if (!emailPattern.test(d.email.trim())) e.email = "Enter a valid business email address.";
    if (!PHONE.test(d.phone.trim())) e.phone = "Enter a phone number with country code, for example +977 1 4xxxxxx.";
    e.password = passwordProblem(d.password, d.email.trim(), d.full_name);
    if (!e.password && d.confirm !== d.password) e.confirm = "The passwords do not match.";
  }
  if (step === 1) {
    if (d.legal_name.trim().length < 2) e.legal_name = "Enter the company's registered legal name.";
    if (!d.country) e.country = "Choose the country where the company is registered.";
    if (d.country === "Other" && !d.country_other.trim()) e.country_other = "Enter the country.";
    if (d.line1.trim().length < 2) e.line1 = "Enter the business address.";
    if (!d.city.trim()) e.city = "Enter the city.";
    if (d.registration_number.trim().length < 2) e.registration_number = "Enter the company registration number.";
  }
  if (step === 2) {
    if ((d.licence_authority.trim() || d.licence_expiry) && !d.licence_number.trim())
      e.licence_number = "Enter the licence number, or clear the other licence fields.";
    if (d.licence_expiry && d.licence_expiry < new Date().toISOString().slice(0, 10)) e.licence_expiry = "The licence expiry date is in the past.";
    if (!d.business_category) e.business_category = "Choose the option that best describes your business.";
    if (d.interests.length === 0) e.interests = "Choose at least one product interest.";
    if (docs.length === 0) e.documents = "Upload at least one supporting document, such as your company registration certificate.";
    else if (docs.some((doc) => !doc.type)) e.documents = "Choose a document type for each file.";
  }
  if (step === 3 && !d.declaration) e.declaration = "Confirm that the information is accurate to submit.";
  return Object.fromEntries(Object.entries(e).filter(([, v]) => v)) as Errors;
}

export function RegisterWizard() {
  const uid = useId();
  const [step, setStep] = useState(0);
  const [data, setData] = useState<Data>(empty);
  const [docs, setDocs] = useState<Doc[]>([]);
  const [errors, setErrors] = useState<Errors>({});
  const [problem, setProblem] = useState<string>();
  const [busy, setBusy] = useState(false);
  const [submitted, setSubmitted] = useState<string>();

  const titleId = `${uid}-step-title`;
  const problemId = `${uid}-problem`;
  /** Focus target applied after React has rendered the new step (a new object re-triggers it). */
  const [focusRequest, setFocusRequest] = useState<{ id: string; block: ScrollLogicalPosition } | null>(null);
  const focusLater = (id: string, block: ScrollLogicalPosition = "center") => setFocusRequest({ id, block });

  useEffect(() => {
    if (!focusRequest) return;
    const el = document.getElementById(focusRequest.id);
    el?.focus({ preventScroll: true });
    el?.scrollIntoView({ block: focusRequest.block });
  }, [focusRequest]);

  const set = <K extends keyof Data>(key: K, value: Data[K]) => {
    setData((d) => ({ ...d, [key]: value }));
    if (errors[key]) setErrors((e) => ({ ...e, [key]: undefined }));
  };
  const text = (key: keyof Data) => ({
    id: fieldId(key),
    value: data[key] as string,
    error: errors[key],
    onChange: (e: ChangeEvent<HTMLInputElement | HTMLSelectElement>) => set(key, e.target.value as never),
  });

  function goTo(next: number, focusId = titleId) {
    setStep(next);
    focusLater(focusId, "start");
  }

  function onContinue(event: FormEvent) {
    event.preventDefault();
    const found = validateStep(step, data, docs);
    setErrors(found);
    const first = stepFields[step].find((key) => found[key]);
    if (first) {
      focusLater(first === "interests" ? `${fieldId("interests")}-0` : fieldId(first));
      return;
    }
    setProblem(undefined);
    if (step < steps.length - 1) goTo(step + 1);
    else void submit();
  }

  function addFiles(event: ChangeEvent<HTMLInputElement>) {
    const files = Array.from(event.target.files ?? []);
    event.target.value = "";
    const rejected: string[] = [];
    const room = uploadRules.maxFiles - docs.length;
    const accepted = files.filter((file) => {
      if (!uploadRules.types.includes(file.type)) rejected.push(`${file.name}: upload PDF, JPEG or PNG files only.`);
      else if (file.size > uploadRules.maxBytes) rejected.push(`${file.name}: larger than ${formatBytes(uploadRules.maxBytes)}.`);
      else if (file.size === 0) rejected.push(`${file.name}: the file is empty.`);
      else return true;
      return false;
    });
    if (accepted.length > room) rejected.push(`Only ${uploadRules.maxFiles} files can be uploaded.`);
    setDocs((current) => [...current, ...accepted.slice(0, room).map((file) => ({ key: crypto.randomUUID(), file, type: "" }))]);
    setErrors((e) => ({ ...e, documents: rejected.length ? rejected.join(" ") : undefined }));
  }

  async function submit() {
    setBusy(true);
    setProblem(undefined);
    const payload = {
      account: { full_name: data.full_name.trim(), email: data.email.trim(), phone: data.phone.trim(), password: data.password },
      company: {
        legal_name: data.legal_name.trim(),
        country: data.country,
        country_other: data.country === "Other" ? data.country_other.trim() : null,
        address: {
          line1: data.line1.trim(),
          line2: data.line2.trim() || null,
          city: data.city.trim(),
          region: data.region.trim() || null,
          postal_code: data.postal_code.trim() || null,
        },
        registration_number: data.registration_number.trim(),
        tax_id: data.tax_id.trim() || null,
      },
      verification: {
        importer_licence_number: data.licence_number.trim() || null,
        importer_licence_authority: data.licence_authority.trim() || null,
        importer_licence_expiry: data.licence_expiry || null,
        business_category: data.business_category,
        product_interests: data.interests,
      },
      declaration: data.declaration,
    };
    const form = new FormData();
    form.append("payload", JSON.stringify(payload));
    for (const doc of docs) {
      form.append("documents", doc.file, doc.file.name);
      form.append("document_types", doc.type);
    }
    try {
      await api("/api/auth/register", { method: "POST", form });
      setData((d) => ({ ...d, password: "", confirm: "" }));
      setSubmitted(data.email.trim());
      focusLater(`${uid}-done`, "start");
    } catch (error) {
      const message = error instanceof ApiError ? error.message : "Your registration could not be submitted. Please try again.";
      const mapped: Errors = {};
      if (error instanceof ApiError) {
        for (const [path, text] of Object.entries(error.fields)) {
          const key = mapServerField(path);
          if (key) mapped[key] ??= text;
        }
      }
      const firstStep = stepFields.findIndex((fields) => fields.some((f) => mapped[f]));
      setErrors(mapped);
      setProblem(message);
      if (firstStep >= 0) goTo(firstStep, problemId);
      else focusLater(problemId);
    } finally {
      setBusy(false);
    }
  }

  if (submitted) {
    return (
      <div id={`${uid}-done`} tabIndex={-1} className="space-y-6 focus:outline-none" role="status">
        <div className="flex items-start gap-4">
          <span className="flex h-12 w-12 shrink-0 items-center justify-center rounded-2xl bg-accent-100 text-accent-700">
            <MailCheck className="h-6 w-6" aria-hidden="true" />
          </span>
          <div>
            <h2 className="text-xl font-bold text-brand-900">Registration submitted for verification</h2>
            <p className="mt-2 text-sm leading-relaxed text-muted">
              Check the inbox for <strong className="text-ink">{submitted}</strong> and confirm your email address. The link expires in 48 hours.
            </p>
          </div>
        </div>
        <ol className="space-y-3 rounded-2xl bg-surface p-5 text-sm text-ink">
          {[
            "Confirm your email address using the link we sent.",
            "Our compliance team reviews your company details and documents.",
            "Once approved, sign in to open the private catalogue.",
          ].map((item, i) => (
            <li key={item} className="flex gap-3">
              <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-white text-xs font-bold text-brand-800 ring-1 ring-line">{i + 1}</span>
              {item}
            </li>
          ))}
        </ol>
        <Link href={authRoutes.login} className="inline-flex font-semibold text-brand-800 underline underline-offset-2">Go to sign in</Link>
      </div>
    );
  }

  const current = steps[step];

  return (
    <form onSubmit={onContinue} noValidate aria-labelledby={titleId}>
      <nav aria-label="Registration progress">
        <ol className="grid grid-cols-4 gap-2">
          {steps.map((s, i) => {
            const state = i < step ? "done" : i === step ? "current" : "upcoming";
            return (
              <li key={s.title} aria-current={state === "current" ? "step" : undefined} className="min-w-0">
                <div className={`h-1.5 rounded-full ${state === "upcoming" ? "bg-line" : "bg-accent-500"}`} aria-hidden="true" />
                <p className={`mt-2 flex items-center gap-1 text-xs font-semibold sm:text-sm ${state === "upcoming" ? "text-muted" : "text-brand-900"}`}>
                  {state === "done" ? <Check className="h-3.5 w-3.5 shrink-0 text-accent-600" aria-hidden="true" /> : null}
                  <span className="sr-only">Step {i + 1}: </span>
                  <span className="truncate">{s.title}</span>
                  <span className="sr-only">{state === "done" ? " (completed)" : state === "current" ? " (current)" : ""}</span>
                </p>
              </li>
            );
          })}
        </ol>
      </nav>

      <div className="mt-8">
        <p className="text-xs font-semibold uppercase tracking-[0.14em] text-accent-600">Step {step + 1} of {steps.length}</p>
        <h2 id={titleId} tabIndex={-1} className="mt-1 scroll-mt-28 text-xl font-bold text-brand-900 focus:outline-none sm:text-2xl">{current.title}</h2>
        <p className="mt-1 text-sm text-muted">{current.description}</p>
      </div>

      {problem ? (
        <div className="mt-6">
          <FormAlert id={problemId} tone="error" title={problem}>
            {Object.keys(errors).length ? <p>The highlighted fields below need attention.</p> : null}
          </FormAlert>
        </div>
      ) : null}

      <div className="mt-6 space-y-5">
        {step === 0 ? (
          <>
            <TextField label="Full name" autoComplete="name" maxLength={120} {...text("full_name")} />
            <TextField
              label="Business email"
              type="email"
              inputMode="email"
              autoComplete="email"
              maxLength={254}
              hint="Use your company address. You will confirm it before signing in."
              {...text("email")}
            />
            <TextField label="Phone number" type="tel" inputMode="tel" autoComplete="tel" maxLength={24} hint="Include the country code, e.g. +977 or +254." {...text("phone")} />
            <PasswordField id={fieldId("password")} label="Password" value={data.password} onChange={(v) => set("password", v)} error={errors.password} hint={passwordHint} autoComplete="new-password" />
            <PasswordField id={fieldId("confirm")} label="Repeat password" value={data.confirm} onChange={(v) => set("confirm", v)} error={errors.confirm} autoComplete="new-password" />
          </>
        ) : null}

        {step === 1 ? (
          <>
            <TextField label="Legal company name" autoComplete="organization" maxLength={200} hint="Exactly as shown on your registration certificate." {...text("legal_name")} />
            <div className="grid gap-5 sm:grid-cols-2">
              <SelectField label="Country of registration" {...text("country")}>
                <option value="">Choose a country</option>
                {countries.map((c) => (
                  <option key={c.value} value={c.value}>{c.label}</option>
                ))}
              </SelectField>
              {data.country === "Other" ? <TextField label="Country name" autoComplete="country-name" maxLength={80} {...text("country_other")} /> : null}
            </div>
            <fieldset className="space-y-5 rounded-2xl border border-line p-4 sm:p-5">
              <legend className="px-1 text-sm font-semibold text-brand-900">Business address</legend>
              <TextField label="Address line 1" autoComplete="address-line1" maxLength={200} {...text("line1")} />
              <TextField label="Address line 2" optional autoComplete="address-line2" maxLength={200} {...text("line2")} />
              <div className="grid gap-5 sm:grid-cols-3">
                <TextField label="City" autoComplete="address-level2" maxLength={100} {...text("city")} />
                <TextField label="State / province" optional autoComplete="address-level1" maxLength={100} {...text("region")} />
                <TextField label="Postal code" optional autoComplete="postal-code" maxLength={20} {...text("postal_code")} />
              </div>
            </fieldset>
            <div className="grid gap-5 sm:grid-cols-2">
              <TextField label="Company registration number" maxLength={64} {...text("registration_number")} />
              <TextField label="Tax identification number" optional maxLength={64} hint="For example PAN (Nepal) or KRA PIN (Kenya), where applicable." {...text("tax_id")} />
            </div>
          </>
        ) : null}

        {step === 2 ? (
          <>
            <fieldset className="space-y-5 rounded-2xl border border-line p-4 sm:p-5">
              <legend className="px-1 text-sm font-semibold text-brand-900">
                Importer licence <span className="font-normal text-muted">(where applicable)</span>
              </legend>
              <TextField label="Licence number" optional maxLength={64} {...text("licence_number")} />
              <div className="grid gap-5 sm:grid-cols-2">
                <TextField label="Issuing authority" optional maxLength={120} {...text("licence_authority")} />
                <TextField label="Expiry date" optional type="date" {...text("licence_expiry")} />
              </div>
            </fieldset>

            <SelectField label="Business category" {...text("business_category")}>
              <option value="">Choose a category</option>
              {Object.entries(businessCategories).map(([value, label]) => (
                <option key={value} value={value}>{label}</option>
              ))}
            </SelectField>

            <fieldset aria-describedby={errors.interests ? `${fieldId("interests")}-error` : undefined}>
              <legend className="text-sm font-semibold text-brand-900">Intended product interests</legend>
              <p className="mt-1 text-sm text-muted">Choose all that apply.</p>
              <div className="mt-3 grid gap-2 sm:grid-cols-2">
                {Object.entries(productInterests).map(([value, label], i) => {
                  const checked = data.interests.includes(value);
                  return (
                    <label
                      key={value}
                      className={`flex cursor-pointer items-center gap-3 rounded-xl border px-3.5 py-3 text-sm transition-colors ${
                        checked ? "border-accent-500 bg-accent-100/50 text-brand-950" : "border-line hover:border-brand-800/30"
                      }`}
                    >
                      <input
                        id={`${fieldId("interests")}-${i}`}
                        type="checkbox"
                        checked={checked}
                        onChange={() => set("interests", checked ? data.interests.filter((v) => v !== value) : [...data.interests, value])}
                        className="h-4 w-4 shrink-0 accent-accent-600"
                      />
                      {label}
                    </label>
                  );
                })}
              </div>
              {errors.interests ? <p id={`${fieldId("interests")}-error`} className="mt-2 text-sm font-medium text-red-700">{errors.interests}</p> : null}
            </fieldset>

            <fieldset aria-describedby={`${fieldId("documents")}-hint${errors.documents ? ` ${fieldId("documents")}-error` : ""}`}>
              <legend className="text-sm font-semibold text-brand-900">Supporting documents</legend>
              <p id={`${fieldId("documents")}-hint`} className="mt-1 text-sm text-muted">
                For example your company registration certificate, tax registration and importer licence. PDF, JPEG or PNG, up to{" "}
                {formatBytes(uploadRules.maxBytes)} each, {uploadRules.maxFiles} files at most.
              </p>
              <label
                htmlFor={fieldId("documents")}
                className={`mt-3 flex cursor-pointer flex-col items-center justify-center gap-2 rounded-2xl border-2 border-dashed px-4 py-7 text-center transition-colors focus-within:border-accent-500 focus-within:ring-4 focus-within:ring-accent-500/15 hover:border-accent-500 ${
                  errors.documents ? "border-red-600" : "border-line"
                } ${docs.length >= uploadRules.maxFiles ? "pointer-events-none opacity-60" : ""}`}
              >
                <Upload className="h-6 w-6 text-accent-600" aria-hidden="true" />
                <span className="text-sm font-semibold text-brand-900">Choose files to upload</span>
                <span className="text-xs text-muted">Files are only sent when you submit the application.</span>
                <input
                  id={fieldId("documents")}
                  type="file"
                  multiple
                  accept={uploadRules.accept}
                  onChange={addFiles}
                  className="sr-only"
                  disabled={docs.length >= uploadRules.maxFiles}
                />
              </label>
              {errors.documents ? <p id={`${fieldId("documents")}-error`} className="mt-2 text-sm font-medium text-red-700">{errors.documents}</p> : null}
              {docs.length ? (
                <ul className="mt-4 space-y-3" aria-label="Selected documents">
                  {docs.map((doc, i) => (
                    <li key={doc.key} className="rounded-2xl border border-line p-3.5 sm:flex sm:items-end sm:gap-4">
                      <div className="flex min-w-0 flex-1 items-center gap-3 sm:pb-3">
                        <FileText className="h-5 w-5 shrink-0 text-brand-800" aria-hidden="true" />
                        <span className="min-w-0">
                          <span className="block truncate text-sm font-semibold text-ink">{doc.file.name}</span>
                          <span className="block text-xs text-muted">{formatBytes(doc.file.size)}</span>
                        </span>
                      </div>
                      <div className="mt-3 flex items-end gap-2 sm:mt-0 sm:w-72">
                        <SelectField
                          id={`${uid}-doc-type-${i}`}
                          label="Document type"
                          className="flex-1"
                          value={doc.type}
                          error={errors.documents && !doc.type ? "Choose a type." : undefined}
                          onChange={(e) => {
                            const type = e.target.value;
                            setDocs((all) => all.map((d) => (d.key === doc.key ? { ...d, type } : d)));
                          }}
                        >
                          <option value="">Choose…</option>
                          {Object.entries(verificationDocumentTypes).map(([value, label]) => (
                            <option key={value} value={value}>{label}</option>
                          ))}
                        </SelectField>
                        <button
                          type="button"
                          onClick={() => setDocs((all) => all.filter((d) => d.key !== doc.key))}
                          aria-label={`Remove ${doc.file.name}`}
                          className="mb-0.5 inline-flex h-11 w-11 shrink-0 items-center justify-center rounded-xl text-muted transition-colors hover:bg-red-50 hover:text-red-700"
                        >
                          <Trash2 className="h-5 w-5" aria-hidden="true" />
                        </button>
                      </div>
                    </li>
                  ))}
                </ul>
              ) : null}
            </fieldset>
          </>
        ) : null}

        {step === 3 ? (
          <>
            <ReviewSection
              title="Account"
              onEdit={() => goTo(0)}
              rows={[["Full name", data.full_name], ["Business email", data.email], ["Phone", data.phone], ["Password", "Set (hidden)"]]}
            />
            <ReviewSection
              title="Company"
              onEdit={() => goTo(1)}
              rows={[
                ["Legal name", data.legal_name],
                ["Country", data.country === "Other" ? data.country_other : data.country],
                ["Address", [data.line1, data.line2, data.city, data.region, data.postal_code].filter(Boolean).join(", ")],
                ["Registration number", data.registration_number],
                ["Tax identification", data.tax_id || "Not provided"],
              ]}
            />
            <ReviewSection
              title="Verification"
              onEdit={() => goTo(2)}
              rows={[
                [
                  "Importer licence",
                  data.licence_number
                    ? [data.licence_number, data.licence_authority, data.licence_expiry && `expires ${data.licence_expiry}`].filter(Boolean).join(" · ")
                    : "Not provided",
                ],
                ["Business category", businessCategories[data.business_category] ?? ""],
                ["Product interests", data.interests.map((v) => productInterests[v]).join(", ")],
                [
                  "Documents",
                  <ul key="docs" className="space-y-1">
                    {docs.map((d) => (
                      <li key={d.key}>
                        {d.file.name} <span className="text-muted">({verificationDocumentTypes[d.type]})</span>
                      </li>
                    ))}
                  </ul>,
                ],
              ]}
            />
            <div>
              <label className={`flex cursor-pointer gap-3 rounded-2xl border p-4 text-sm leading-relaxed ${errors.declaration ? "border-red-600" : "border-line"}`}>
                <input
                  id={fieldId("declaration")}
                  type="checkbox"
                  checked={data.declaration}
                  onChange={(e) => set("declaration", e.target.checked)}
                  aria-invalid={errors.declaration ? true : undefined}
                  aria-describedby={errors.declaration ? `${fieldId("declaration")}-error` : undefined}
                  className="mt-0.5 h-4 w-4 shrink-0 accent-accent-600"
                />
                <span>
                  I confirm that I am authorised to register this company and that the information and documents provided are accurate. I understand that
                  access to the private catalogue is granted only after verification.
                </span>
              </label>
              {errors.declaration ? <p id={`${fieldId("declaration")}-error`} className="mt-2 text-sm font-medium text-red-700">{errors.declaration}</p> : null}
            </div>
          </>
        ) : null}
      </div>

      <div className="mt-8 flex flex-col-reverse gap-3 border-t border-line pt-6 sm:flex-row sm:justify-between">
        {step > 0 ? (
          <ActionButton type="button" variant="secondary" onClick={() => goTo(step - 1)} disabled={busy}>
            Back
          </ActionButton>
        ) : (
          <span className="hidden sm:block" />
        )}
        <ActionButton busy={busy} busyLabel="Submitting…">
          {step === steps.length - 1 ? "Submit for verification" : "Continue"}
        </ActionButton>
      </div>
    </form>
  );
}

function ReviewSection({ title, rows, onEdit }: { title: string; rows: [string, ReactNode][]; onEdit: () => void }) {
  return (
    <section className="rounded-2xl border border-line" aria-label={`${title} details`}>
      <div className="flex items-center justify-between gap-3 border-b border-line px-4 py-3 sm:px-5">
        <h3 className="font-semibold text-brand-900">{title}</h3>
        <button type="button" onClick={onEdit} className="inline-flex items-center gap-1.5 rounded-lg px-2 py-1 text-sm font-semibold text-brand-800 hover:bg-mist">
          <Pencil className="h-3.5 w-3.5" aria-hidden="true" />
          Edit<span className="sr-only"> {title.toLowerCase()} details</span>
        </button>
      </div>
      <dl className="divide-y divide-line">
        {rows.map(([label, value]) => (
          <div key={label} className="grid gap-1 px-4 py-3 text-sm sm:grid-cols-3 sm:gap-4 sm:px-5">
            <dt className="text-muted">{label}</dt>
            <dd className="break-words font-medium text-ink sm:col-span-2">{value || "—"}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

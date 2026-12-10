"use client";

import { useRouter } from "next/navigation";
import { useEffect, useId, useState, type FormEvent } from "react";

import { ActionButton, FormAlert } from "@/components/auth/ui";
import { SelectField, TextAreaField, TextField } from "@/components/forms/fields";
import { ApiError, api } from "@/lib/auth/client";
import { uploadRules } from "@/lib/auth/options";

type Option = { value: string; label: string };

export type FieldSpec = {
  /** Body key; dots create nested objects ("contact.email"). */
  name: string;
  label: string;
  type?: "text" | "int" | "money" | "date" | "textarea" | "select" | "checkbox" | "multiselect" | "file";
  options?: Option[];
  optional?: boolean;
  hint?: string;
  placeholder?: string;
  defaultValue?: string | boolean | string[];
  /** Full width in the two-column grid. */
  wide?: boolean;
  /** file fields: the document types to choose from (omit when the type is another field of the body). */
  docTypes?: Option[];
  /** On PATCH, send null when this optional field is cleared instead of omitting it. */
  clearable?: boolean;
};

type Props = {
  endpoint: string;
  method?: "POST" | "PUT" | "PATCH" | "DELETE";
  fields: FieldSpec[];
  submitLabel: string;
  /** Merged into the JSON body (e.g. a version number or a fixed decision). */
  extra?: Record<string, unknown>;
  /** "payload": multipart with the JSON body as `payload` plus documents; "files": documents only. */
  multipart?: "payload" | "files";
  success?: string;
  /** Path to open after success; "{id}" is replaced with the value at `idFrom` in the response. */
  redirectTo?: string;
  idFrom?: string;
  variant?: "primary" | "secondary" | "danger";
  /** Multipart field name for the file (default "documents", sent with "document_types"). */
  fileKey?: string;
  /** Sensitive actions: a question shown after the first submit; the request is sent only once it is confirmed. */
  confirm?: string;
  /** Send a `client_token` idempotency key, kept across retries of one submission and renewed after it succeeds, so a
   * double click or a retry after a lost response is answered with the stored record instead of creating a second one. */
  idempotent?: boolean;
};

function newToken(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") return crypto.randomUUID();
  const bytes = new Uint8Array(16);
  crypto.getRandomValues(bytes);
  return Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
}

function setPath(target: Record<string, unknown>, path: string, value: unknown) {
  const keys = path.split(".");
  let node = target;
  for (const key of keys.slice(0, -1)) node = (node[key] ??= {}) as Record<string, unknown>;
  node[keys[keys.length - 1]] = value;
}

function getPath(source: unknown, path: string): unknown {
  return path.split(".").reduce<unknown>((node, key) => (node && typeof node === "object" ? (node as Record<string, unknown>)[key] : undefined), source);
}

/** A small declarative form for staff and buyer actions. The server validates everything again. */
export function ApiForm({ endpoint, method = "POST", fields, submitLabel, extra, multipart, success, redirectTo, idFrom, variant, fileKey = "documents", confirm, idempotent }: Props) {
  const router = useRouter();
  const uid = useId();
  const initial = Object.fromEntries(fields.map((f) => [f.name, f.defaultValue ?? (f.type === "checkbox" ? false : f.type === "multiselect" ? [] : "")]));
  const [values, setValues] = useState<Record<string, string | boolean | string[]>>(initial);
  const [file, setFile] = useState<File | null>(null);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [result, setResult] = useState<{ tone: "success" | "error"; text: string; reasons?: string[] }>();
  const [busy, setBusy] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [token, setToken] = useState(newToken);
  const confirmId = `${uid}-confirm`;

  useEffect(() => {
    if (confirming) document.getElementById(confirmId)?.focus();
  }, [confirming, confirmId]);

  const set = (name: string, value: string | boolean | string[]) => setValues((v) => ({ ...v, [name]: value }));

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const formEl = event.currentTarget;
    const found: Record<string, string> = {};
    const body: Record<string, unknown> = { ...(extra ?? {}), ...(idempotent ? { client_token: token } : {}) };
    for (const f of fields) {
      if (f.type === "file") continue;
      const raw = values[f.name];
      const empty = raw === "" || (Array.isArray(raw) && raw.length === 0);
      if (empty && !f.optional && f.type !== "checkbox" && f.type !== "multiselect") found[f.name] = `Enter ${f.label.toLowerCase()}.`;
      if (empty && method === "PATCH" && !f.clearable) continue;
      let value: unknown = empty && f.type !== "multiselect" ? null : raw;
      if (f.type === "int" && !empty) {
        if (!/^-?\d+$/.test(String(raw))) found[f.name] = "Enter a whole number.";
        value = Number(raw);
      }
      if (f.type === "money" && !empty && !/^\d+(\.\d{1,2})?$/.test(String(raw))) found[f.name] = "Enter an amount such as 1250.00.";
      setPath(body, f.name, typeof value === "string" ? value.trim() : value);
    }
    const fileField = fields.find((f) => f.type === "file");
    if (fileField) {
      if (!file && !fileField.optional) found[fileField.name] = "Choose a file.";
      else if (file && !uploadRules.types.includes(file.type)) found[fileField.name] = "Upload a PDF, JPEG or PNG file.";
      else if (file && file.size > uploadRules.maxBytes) found[fileField.name] = "The file is larger than 10 MB.";
      if (file && fileField.docTypes && !values[`${fileField.name}__type`]) found[`${fileField.name}__type`] = "Choose the document type.";
    }
    setErrors(found);
    if (Object.keys(found).length) return;
    if (confirm && !confirming) {
      setConfirming(true);
      return;
    }
    setConfirming(false);

    let form: FormData | undefined;
    if (multipart) {
      form = new FormData();
      if (multipart === "payload") form.append("payload", JSON.stringify(body));
      if (file && fileField) {
        form.append(fileKey, file, file.name);
        if (fileField.docTypes) form.append("document_types", String(values[`${fileField.name}__type`]));
      }
    }
    setBusy(true);
    setResult(undefined);
    try {
      const response = await api<unknown>(endpoint, form ? { method, form } : { method, json: body });
      if (redirectTo) {
        const id = idFrom ? String(getPath(response, idFrom) ?? "") : "";
        router.push(redirectTo.replace("{id}", id));
        return;
      }
      setResult({ tone: "success", text: success ?? "Saved." });
      if (idempotent) setToken(newToken());
      setValues(initial);
      setFile(null);
      formEl.reset();
      router.refresh();
    } catch (e) {
      if (e instanceof ApiError) setErrors(e.fields);
      setResult({ tone: "error", text: e instanceof ApiError ? e.message : "This could not be saved.", reasons: e instanceof ApiError ? e.reasons : [] });
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={onSubmit} noValidate className="space-y-4">
      {result ? (
        <FormAlert tone={result.tone} title={result.text}>
          {result.reasons?.length ? <ul className="mt-1 list-disc space-y-1 pl-5">{result.reasons.map((r) => <li key={r}>{r}</li>)}</ul> : null}
        </FormAlert>
      ) : null}
      <div className="grid gap-4 sm:grid-cols-2">
        {fields.map((f) => {
          const id = `${uid}-${f.name}`;
          const common = { id, label: f.label, optional: f.optional, hint: f.hint, error: errors[f.name], className: f.wide ? "sm:col-span-2" : undefined };
          const value = values[f.name];
          if (f.type === "textarea")
            return <TextAreaField key={f.name} {...common} value={String(value)} maxLength={2000} onChange={(e) => set(f.name, e.target.value)} />;
          if (f.type === "select")
            return (
              <SelectField key={f.name} {...common} value={String(value)} onChange={(e) => set(f.name, e.target.value)}>
                <option value="">{f.optional ? "Not specified" : "Choose…"}</option>
                {f.options?.map((o) => (
                  <option key={o.value} value={o.value}>{o.label}</option>
                ))}
              </SelectField>
            );
          if (f.type === "checkbox")
            return (
              <label key={f.name} className={`flex items-start gap-3 text-sm text-ink ${f.wide ? "sm:col-span-2" : ""}`}>
                <input type="checkbox" checked={Boolean(value)} onChange={(e) => set(f.name, e.target.checked)} className="mt-0.5 h-4 w-4 accent-accent-600" />
                {f.label}
              </label>
            );
          if (f.type === "multiselect")
            return (
              <fieldset key={f.name} className={f.wide ? "sm:col-span-2" : undefined}>
                <legend className="text-sm font-semibold text-brand-900">{f.label}</legend>
                <div className="mt-2 flex flex-wrap gap-x-5 gap-y-2">
                  {f.options?.map((o) => {
                    const list = Array.isArray(value) ? value : [];
                    return (
                      <label key={o.value} className="flex items-center gap-2 text-sm text-ink">
                        <input
                          type="checkbox"
                          checked={list.includes(o.value)}
                          onChange={(e) => set(f.name, e.target.checked ? [...list, o.value] : list.filter((x) => x !== o.value))}
                          className="h-4 w-4 accent-accent-600"
                        />
                        {o.label}
                      </label>
                    );
                  })}
                </div>
                {errors[f.name] ? <p className="mt-1 text-sm font-medium text-red-700">{errors[f.name]}</p> : null}
              </fieldset>
            );
          if (f.type === "file")
            return (
              <div key={f.name} className={`grid gap-4 sm:col-span-2 ${f.docTypes ? "sm:grid-cols-2" : ""}`}>
                <div>
                  <label htmlFor={id} className="block text-sm font-semibold text-brand-900">
                    {f.label}
                    {f.optional ? <span className="ml-1 font-normal text-muted">(optional)</span> : null}
                  </label>
                  <input
                    id={id}
                    type="file"
                    accept={uploadRules.accept}
                    onChange={(e) => setFile(e.target.files?.[0] ?? null)}
                    aria-invalid={errors[f.name] ? true : undefined}
                    className="mt-2 block w-full rounded-xl border border-line bg-white text-sm text-ink file:mr-3 file:h-12 file:cursor-pointer file:border-0 file:bg-mist file:px-4 file:font-semibold file:text-brand-800"
                  />
                  <p className="mt-1 text-xs text-muted">PDF, JPEG or PNG, up to 10 MB.</p>
                  {errors[f.name] || errors[fileKey] ? <p className="mt-1 text-sm font-medium text-red-700">{errors[f.name] ?? errors[fileKey]}</p> : null}
                </div>
                {f.docTypes ? <SelectField
                  id={`${id}-type`}
                  label="Document type"
                  value={String(values[`${f.name}__type`] ?? "")}
                  onChange={(e) => set(`${f.name}__type`, e.target.value)}
                  error={errors[`${f.name}__type`]}
                >
                  <option value="">Choose…</option>
                  {f.docTypes?.map((o) => (
                    <option key={o.value} value={o.value}>{o.label}</option>
                  ))}
                </SelectField> : null}
              </div>
            );
          return (
            <TextField
              key={f.name}
              {...common}
              type={f.type === "date" ? "date" : "text"}
              inputMode={f.type === "int" ? "numeric" : f.type === "money" ? "decimal" : undefined}
              placeholder={f.placeholder}
              value={String(value)}
              maxLength={f.type === "money" ? 14 : 300}
              onChange={(e) => set(f.name, e.target.value)}
            />
          );
        })}
      </div>
      {confirming ? (
        <div id={confirmId} tabIndex={-1} role="alertdialog" aria-labelledby={`${confirmId}-text`}
          className="rounded-2xl border border-amber-300/70 bg-amber-50 p-4 focus:outline-none focus-visible:ring-4 focus-visible:ring-amber-400/40"
          onKeyDown={(e) => { if (e.key === "Escape") setConfirming(false); }}>
          <p id={`${confirmId}-text`} className="text-sm font-semibold text-amber-950">{confirm}</p>
          <div className="mt-3 flex flex-wrap gap-2">
            <ActionButton busy={busy} busyLabel="Saving…" variant={variant}>Yes, {submitLabel.charAt(0).toLowerCase()}{submitLabel.slice(1)}</ActionButton>
            <ActionButton type="button" variant="secondary" onClick={() => setConfirming(false)}>Cancel</ActionButton>
          </div>
        </div>
      ) : (
        <ActionButton busy={busy} busyLabel="Saving…" variant={variant}>
          {submitLabel}
        </ActionButton>
      )}
    </form>
  );
}

"use client";

import { useRouter } from "next/navigation";
import { useId, useState, type FormEvent } from "react";
import { Check, MessageSquareText, X } from "lucide-react";

import { ActionButton, FormAlert } from "@/components/auth/ui";
import { SelectField, TextAreaField, TextField } from "@/components/forms/fields";
import { ApiError, api } from "@/lib/auth/client";
import { uploadRules } from "@/lib/auth/options";
import { formatMoney } from "@/lib/rfq/money";
import { rfqDocumentLabels } from "@/lib/rfq/labels";

type Result = { tone: "success" | "error"; text: string } | undefined;

function errorText(e: unknown, fallback: string) {
  return e instanceof ApiError ? e.message : fallback;
}

/** Reply to an information request, optionally with documents. */
export function RespondToRfq({ rfqId, documentTypes }: { rfqId: string; documentTypes: string[] }) {
  const router = useRouter();
  const uid = useId();
  const [message, setMessage] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [type, setType] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [result, setResult] = useState<Result>();
  const [busy, setBusy] = useState(false);

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const formEl = event.currentTarget;
    const found: Record<string, string> = {};
    if (message.trim().length < 10) found.message = "Write your reply (at least 10 characters).";
    if (file && !uploadRules.types.includes(file.type)) found.file = "Attach a PDF, JPEG or PNG file.";
    else if (file && file.size > uploadRules.maxBytes) found.file = "The file is larger than 10 MB.";
    if (file && !type) found.type = "Choose the document type.";
    setErrors(found);
    if (Object.keys(found).length) return;
    const form = new FormData();
    form.append("message", message.trim());
    if (file) {
      form.append("documents", file, file.name);
      form.append("document_types", type);
    }
    setBusy(true);
    setResult(undefined);
    try {
      await api(`/api/portal/rfqs/${rfqId}/respond`, { method: "POST", form });
      setResult({ tone: "success", text: "Your reply was sent to our sales team." });
      setMessage("");
      setFile(null);
      setType("");
      formEl.reset();
      router.refresh();
    } catch (e) {
      if (e instanceof ApiError) setErrors(e.fields);
      setResult({ tone: "error", text: errorText(e, "Your reply could not be sent.") });
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={onSubmit} noValidate className="space-y-4">
      {result ? <FormAlert tone={result.tone} title={result.text} /> : null}
      <TextAreaField id={`${uid}-message`} label="Your reply" value={message} maxLength={2000} onChange={(e) => setMessage(e.target.value)} error={errors.message} />
      <div className="grid gap-4 sm:grid-cols-2">
        <div>
          <label htmlFor={`${uid}-file`} className="block text-sm font-semibold text-brand-900">
            Attach a document <span className="font-normal text-muted">(optional)</span>
          </label>
          <input
            id={`${uid}-file`}
            type="file"
            accept={uploadRules.accept}
            onChange={(e) => setFile(e.target.files?.[0] ?? null)}
            aria-invalid={errors.file ? true : undefined}
            aria-describedby={errors.file ? `${uid}-file-error` : undefined}
            className="mt-2 block w-full rounded-xl border border-line bg-white text-sm text-ink file:mr-3 file:h-12 file:cursor-pointer file:border-0 file:bg-mist file:px-4 file:font-semibold file:text-brand-800"
          />
          {errors.file ? <p id={`${uid}-file-error`} className="mt-1 text-sm font-medium text-red-700">{errors.file}</p> : null}
        </div>
        {file ? (
          <SelectField id={`${uid}-type`} label="Document type" value={type} onChange={(e) => setType(e.target.value)} error={errors.type}>
            <option value="">Choose…</option>
            {documentTypes.map((t) => (
              <option key={t} value={t}>{rfqDocumentLabels[t] ?? t}</option>
            ))}
          </SelectField>
        ) : null}
      </div>
      <ActionButton busy={busy} busyLabel="Sending…">Send reply</ActionButton>
    </form>
  );
}

export function CancelRfq({ rfqId }: { rfqId: string }) {
  const router = useRouter();
  const uid = useId();
  const [open, setOpen] = useState(false);
  const [note, setNote] = useState("");
  const [result, setResult] = useState<Result>();
  const [busy, setBusy] = useState(false);

  async function cancel(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    try {
      await api(`/api/portal/rfqs/${rfqId}/cancel`, { method: "POST", json: { note: note.trim() || null } });
      router.refresh();
    } catch (e) {
      setResult({ tone: "error", text: errorText(e, "The request could not be cancelled.") });
      setBusy(false);
    }
  }

  if (!open) {
    return (
      <button type="button" onClick={() => setOpen(true)} className="text-sm font-semibold text-red-800 underline-offset-2 hover:underline">
        Cancel this request
      </button>
    );
  }
  return (
    <form onSubmit={cancel} noValidate className="space-y-4 rounded-2xl border border-red-700/20 bg-red-50/40 p-4">
      {result ? <FormAlert tone={result.tone} title={result.text} /> : null}
      <p className="text-sm text-ink">Cancelling stops our team working on this request. You can submit a new one at any time.</p>
      <TextField id={`${uid}-note`} label="Reason" optional value={note} maxLength={2000} onChange={(e) => setNote(e.target.value)} />
      <div className="flex flex-wrap gap-3">
        <ActionButton variant="danger" busy={busy} busyLabel="Cancelling…">Cancel request</ActionButton>
        <ActionButton type="button" variant="secondary" onClick={() => setOpen(false)}>Keep it open</ActionButton>
      </div>
    </form>
  );
}

type Mode = "accept" | "reject" | "negotiate";

/** Accept, reject or negotiate the revision the buyer is looking at. */
export function QuotationResponse({
  quotationId,
  revision,
  total,
  currency,
  validUntil,
  actions,
}: {
  quotationId: string;
  revision: number;
  total: string;
  currency: string;
  validUntil: string;
  actions: Mode[];
}) {
  const router = useRouter();
  const uid = useId();
  const [mode, setMode] = useState<Mode | null>(null);
  const [confirm, setConfirm] = useState(false);
  const [po, setPo] = useState("");
  const [text, setText] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [result, setResult] = useState<Result>();
  const [busy, setBusy] = useState(false);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    if (!mode) return;
    const found: Record<string, string> = {};
    if (mode === "accept" && !confirm) found.confirm = "Confirm that you accept the quotation and its terms.";
    if (mode !== "accept" && text.trim().length < 10) found.text = "Write at least 10 characters.";
    setErrors(found);
    if (Object.keys(found).length) return;
    const body =
      mode === "accept"
        ? { accept_terms: true, revision, purchase_order_reference: po.trim() || null, note: text.trim() || null }
        : mode === "reject"
          ? { revision, reason: text.trim() }
          : { message: text.trim() };
    setBusy(true);
    setResult(undefined);
    try {
      await api(`/api/portal/quotations/${quotationId}/${mode}`, { method: "POST", json: body });
      setResult({
        tone: "success",
        text: mode === "accept" ? "Quotation accepted. Our team will contact you to confirm the order." : mode === "reject" ? "Quotation declined." : "Your message was sent to our sales team.",
      });
      setMode(null);
      setText("");
      router.refresh();
    } catch (e) {
      setResult({ tone: "error", text: errorText(e, "Your response could not be saved.") });
      router.refresh();
    } finally {
      setBusy(false);
    }
  }

  const choice = (m: Mode, label: string, Icon: typeof Check, style: string) =>
    actions.includes(m) ? (
      <button
        type="button"
        aria-pressed={mode === m}
        onClick={() => {
          setMode(m);
          setErrors({});
          setResult(undefined);
        }}
        className={`inline-flex h-11 items-center justify-center gap-2 rounded-xl px-4 text-sm font-semibold ring-1 ring-inset transition-colors ${mode === m ? style : "bg-white text-ink ring-line hover:ring-brand-800/40"}`}
      >
        <Icon className="h-4 w-4" aria-hidden="true" /> {label}
      </button>
    ) : null;

  return (
    <div className="space-y-4">
      {result ? <FormAlert tone={result.tone} title={result.text} /> : null}
      <div className="grid gap-2 sm:grid-cols-3 lg:grid-cols-1 xl:grid-cols-3">
        {choice("accept", "Accept", Check, "bg-emerald-600 text-white ring-emerald-600")}
        {choice("negotiate", "Negotiate", MessageSquareText, "bg-brand-800 text-white ring-brand-800")}
        {choice("reject", "Decline", X, "bg-red-700 text-white ring-red-700")}
      </div>
      {mode ? (
        <form onSubmit={onSubmit} noValidate className="space-y-4 rounded-2xl border border-line bg-surface p-4">
          {mode === "accept" ? (
            <>
              <p className="text-sm text-ink">
                You are accepting revision {revision} for <strong>{formatMoney(total, currency)}</strong>, valid until {validUntil}. Our team then confirms the order with a proforma invoice.
              </p>
              <TextField id={`${uid}-po`} label="Your purchase order number" optional value={po} maxLength={60} onChange={(e) => setPo(e.target.value)} />
              <TextAreaField id={`${uid}-note`} label="Note to our team" optional value={text} maxLength={2000} onChange={(e) => setText(e.target.value)} />
              <div>
                <label className="flex items-start gap-3 text-sm text-ink">
                  <input
                    type="checkbox"
                    checked={confirm}
                    onChange={(e) => setConfirm(e.target.checked)}
                    aria-invalid={errors.confirm ? true : undefined}
                    aria-describedby={errors.confirm ? `${uid}-confirm-error` : undefined}
                    className="mt-0.5 h-4 w-4 shrink-0 accent-accent-600"
                  />
                  I am authorised to accept this quotation for my company, and I accept its prices and terms and conditions.
                </label>
                {errors.confirm ? <p id={`${uid}-confirm-error`} className="mt-1 text-sm font-medium text-red-700">{errors.confirm}</p> : null}
              </div>
            </>
          ) : (
            <TextAreaField
              id={`${uid}-text`}
              label={mode === "reject" ? "Why are you declining?" : "What would you like to change?"}
              hint={mode === "negotiate" ? "For example the price, quantities, packaging or delivery. Our team replies with a revised quotation or a message." : undefined}
              value={text}
              maxLength={2000}
              onChange={(e) => setText(e.target.value)}
              error={errors.text}
            />
          )}
          <div className="flex flex-wrap gap-3">
            <ActionButton busy={busy} busyLabel="Saving…" variant={mode === "reject" ? "danger" : "primary"}>
              {mode === "accept" ? "Accept quotation" : mode === "reject" ? "Decline quotation" : "Send to our team"}
            </ActionButton>
            <ActionButton type="button" variant="secondary" onClick={() => setMode(null)}>Back</ActionButton>
          </div>
        </form>
      ) : null}
    </div>
  );
}

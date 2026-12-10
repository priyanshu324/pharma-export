"use client";

import { useRouter } from "next/navigation";
import { useId, useState, type FormEvent } from "react";
import { FilePlus2 } from "lucide-react";

import { ActionButton, FormAlert } from "@/components/auth/ui";
import { SelectField, TextAreaField } from "@/components/forms/fields";
import { ApiError, api } from "@/lib/auth/client";
import { authRoutes, roleLabels } from "@/lib/auth/options";
import type { Role } from "@/lib/auth/types";
import type { AdminQuotation, AdminRfqAction } from "@/lib/rfq/types";

type Result = { tone: "success" | "error"; text: string } | undefined;

const message = (e: unknown, fallback: string) => (e instanceof ApiError ? e.message : fallback);

export function AssignRfq({ rfqId, staff, current }: { rfqId: string; staff: { id: string; full_name: string; role: string }[]; current?: string }) {
  const router = useRouter();
  const uid = useId();
  const [userId, setUserId] = useState(current ?? "");
  const [result, setResult] = useState<Result>();
  const [busy, setBusy] = useState(false);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    if (!userId) {
      setResult({ tone: "error", text: "Choose a member of the sales team." });
      return;
    }
    setBusy(true);
    try {
      await api(`/api/admin/rfqs/${rfqId}/assign`, { method: "POST", json: { user_id: userId } });
      setResult({ tone: "success", text: "Assignment saved." });
      router.refresh();
    } catch (e) {
      setResult({ tone: "error", text: message(e, "The assignment could not be saved.") });
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={onSubmit} noValidate className="space-y-3">
      {result ? <FormAlert tone={result.tone} title={result.text} /> : null}
      <SelectField id={`${uid}-assignee`} label="Assigned to" value={userId} onChange={(e) => setUserId(e.target.value)}>
        <option value="">Choose…</option>
        {staff.map((s) => (
          <option key={s.id} value={s.id}>
            {s.full_name} · {roleLabels[s.role as Role] ?? s.role}
          </option>
        ))}
      </SelectField>
      <ActionButton variant="secondary" busy={busy} busyLabel="Saving…" className="w-full">
        {current ? "Reassign" : "Assign"}
      </ActionButton>
    </form>
  );
}

export function InternalNoteForm({ rfqId }: { rfqId: string }) {
  const router = useRouter();
  const uid = useId();
  const [body, setBody] = useState("");
  const [error, setError] = useState<string>();
  const [busy, setBusy] = useState(false);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    if (body.trim().length < 2) {
      setError("Write a note.");
      return;
    }
    setBusy(true);
    setError(undefined);
    try {
      await api(`/api/admin/rfqs/${rfqId}/notes`, { method: "POST", json: { body: body.trim() } });
      setBody("");
      router.refresh();
    } catch (e) {
      setError(message(e, "The note could not be saved."));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={onSubmit} noValidate className="space-y-3">
      <TextAreaField
        id={`${uid}-note`}
        label="Add an internal note"
        hint="Visible to staff only. Never shown to the buyer."
        value={body}
        maxLength={2000}
        onChange={(e) => setBody(e.target.value)}
        error={error}
      />
      <ActionButton variant="secondary" busy={busy} busyLabel="Saving…">Save note</ActionButton>
    </form>
  );
}

type Decision = Extract<AdminRfqAction, "start_review" | "approve" | "request_info" | "reject">;

const decisionCopy: Record<Decision, { label: string; description: string; button: string; noteRequired: boolean; variant: "primary" | "secondary" | "danger" }> = {
  start_review: { label: "Start review", description: "Marks the RFQ as under review and takes ownership if unassigned.", button: "Start review", noteRequired: false, variant: "secondary" },
  approve: { label: "Approve for quotation", description: "Confirms the buyer, destination and products are eligible. A quotation can then be prepared.", button: "Approve RFQ", noteRequired: false, variant: "primary" },
  request_info: { label: "Request information", description: "Asks the buyer for more details or documents. They reply in the portal.", button: "Send request", noteRequired: true, variant: "secondary" },
  reject: { label: "Reject", description: "Closes the RFQ without a quotation. The buyer sees your message.", button: "Reject RFQ", noteRequired: true, variant: "danger" },
};

export function RfqDecision({ rfqId, actions }: { rfqId: string; actions: AdminRfqAction[] }) {
  const router = useRouter();
  const uid = useId();
  const available = (Object.keys(decisionCopy) as Decision[]).filter((d) => actions.includes(d));
  const [action, setAction] = useState<Decision | "">("");
  const [note, setNote] = useState("");
  const [errors, setErrors] = useState<{ action?: string; note?: string }>({});
  const [result, setResult] = useState<Result>();
  const [busy, setBusy] = useState(false);

  if (!available.length) return <p className="text-sm text-muted">No review decisions are available in this state.</p>;
  const selected = action ? decisionCopy[action] : null;

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    const found = {
      action: action ? undefined : "Choose a decision.",
      note: selected?.noteRequired && note.trim().length < 10 ? "Write a message to the buyer (at least 10 characters)." : undefined,
    };
    setErrors(found);
    if (found.action || found.note || !action) return;
    setBusy(true);
    setResult(undefined);
    try {
      await api(`/api/admin/rfqs/${rfqId}/decision`, { method: "POST", json: { action, note: note.trim() || null } });
      setResult({ tone: "success", text: `Saved: ${decisionCopy[action].label.toLowerCase()}.` });
      setAction("");
      setNote("");
      router.refresh();
    } catch (e) {
      setResult({ tone: "error", text: message(e, "The decision could not be saved.") });
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={onSubmit} noValidate className="space-y-4">
      {result ? <FormAlert tone={result.tone} title={result.text} /> : null}
      <fieldset aria-describedby={errors.action ? `${uid}-error` : undefined}>
        <legend className="sr-only">Decision</legend>
        <div className="space-y-2">
          {available.map((a) => (
            <label
              key={a}
              className={`flex cursor-pointer gap-3 rounded-xl border p-3.5 text-sm transition-colors ${action === a ? "border-accent-500 bg-accent-100/40" : "border-line hover:border-brand-800/30"}`}
            >
              <input
                type="radio"
                name={`${uid}-action`}
                value={a}
                checked={action === a}
                onChange={() => {
                  setAction(a);
                  setErrors({});
                }}
                className="mt-0.5 h-4 w-4 shrink-0 accent-accent-600"
              />
              <span>
                <span className="block font-semibold text-ink">{decisionCopy[a].label}</span>
                <span className="block text-muted">{decisionCopy[a].description}</span>
              </span>
            </label>
          ))}
        </div>
        {errors.action ? <p id={`${uid}-error`} className="mt-2 text-sm font-medium text-red-700">{errors.action}</p> : null}
      </fieldset>
      {action && action !== "start_review" ? (
        <TextAreaField
          id={`${uid}-note`}
          label="Message to the buyer"
          optional={!selected?.noteRequired}
          hint="Shown to the buyer in the portal and sent by email."
          value={note}
          maxLength={2000}
          onChange={(e) => setNote(e.target.value)}
          error={errors.note}
        />
      ) : null}
      <ActionButton variant={selected?.variant ?? "primary"} busy={busy} busyLabel="Saving…" className="w-full">
        {selected?.button ?? "Save decision"}
      </ActionButton>
    </form>
  );
}

export function CreateQuotation({ rfqId }: { rfqId: string }) {
  const router = useRouter();
  const [error, setError] = useState<string>();
  const [busy, setBusy] = useState(false);

  async function create() {
    setBusy(true);
    setError(undefined);
    try {
      const { quotation } = await api<{ quotation: AdminQuotation }>(`/api/admin/rfqs/${rfqId}/quotation`, { method: "POST" });
      router.push(`${authRoutes.adminQuotations}/${quotation.id}`);
    } catch (e) {
      setError(message(e, "The quotation could not be created."));
      setBusy(false);
    }
  }

  return (
    <div className="space-y-3">
      {error ? <FormAlert tone="error" title={error} /> : null}
      <ActionButton type="button" onClick={create} busy={busy} busyLabel="Creating…" className="w-full">
        <FilePlus2 className="h-4 w-4" aria-hidden="true" /> Prepare quotation
      </ActionButton>
    </div>
  );
}

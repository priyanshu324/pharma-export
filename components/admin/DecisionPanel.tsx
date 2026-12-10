"use client";

import { useRouter } from "next/navigation";
import { useId, useState, type FormEvent } from "react";

import { ActionButton, FormAlert } from "@/components/auth/ui";
import { TextAreaField } from "@/components/forms/fields";
import { ApiError, api } from "@/lib/auth/client";
import type { AdminBuyerDetail } from "@/lib/auth/types";

type Action = AdminBuyerDetail["allowed_actions"][number];

const actionCopy: Record<Action, { label: string; button: string; description: string; noteRequired: boolean; variant: "primary" | "secondary" | "danger" }> = {
  approve: {
    label: "Approve",
    button: "Approve company",
    description: "Grants the company's users access to the private catalogue.",
    noteRequired: false,
    variant: "primary",
  },
  request_info: {
    label: "Request information",
    button: "Send information request",
    description: "Asks the buyer for more details or documents. They can upload and resubmit.",
    noteRequired: true,
    variant: "secondary",
  },
  reject: {
    label: "Reject",
    button: "Reject application",
    description: "Closes the application. The buyer cannot resubmit.",
    noteRequired: true,
    variant: "danger",
  },
  suspend: {
    label: "Suspend access",
    button: "Suspend access",
    description: "Withdraws access immediately and signs the company's users out everywhere.",
    noteRequired: true,
    variant: "danger",
  },
  reinstate: {
    label: "Reinstate",
    button: "Reinstate access",
    description: "Restores the status the company had before it was suspended.",
    noteRequired: true,
    variant: "primary",
  },
};

export function DecisionPanel({ organizationId, actions }: { organizationId: string; actions: Action[] }) {
  const router = useRouter();
  const uid = useId();
  const [action, setAction] = useState<Action | "">("");
  const [note, setNote] = useState("");
  const [errors, setErrors] = useState<{ action?: string; note?: string }>({});
  const [result, setResult] = useState<{ tone: "success" | "error"; text: string }>();
  const [busy, setBusy] = useState(false);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    const copy = action ? actionCopy[action] : null;
    const found = {
      action: action ? undefined : "Choose what to do with this application.",
      note: copy?.noteRequired && note.trim().length < 10 ? "Write a message to the buyer (at least 10 characters)." : undefined,
    };
    setErrors(found);
    if (found.action || found.note || !action) return;

    const base = `/api/admin/buyers/${organizationId}`;
    setBusy(true);
    setResult(undefined);
    try {
      if (action === "suspend" || action === "reinstate") {
        await api(`${base}/${action}`, { method: "POST", json: { note: note.trim() } });
      } else {
        await api(`${base}/decision`, { method: "POST", json: { action, note: note.trim() || null } });
      }
      setResult({ tone: "success", text: `Saved: ${actionCopy[action].label.toLowerCase()}. The buyer has been notified by email.` });
      setAction("");
      setNote("");
      router.refresh();
    } catch (e) {
      setResult({ tone: "error", text: e instanceof ApiError ? e.message : "The decision could not be saved." });
    } finally {
      setBusy(false);
    }
  }

  const selected = action ? actionCopy[action] : null;

  return (
    <form onSubmit={onSubmit} noValidate className="space-y-5">
      {result ? <FormAlert tone={result.tone} title={result.text} /> : null}
      <fieldset aria-describedby={errors.action ? `${uid}-action-error` : undefined}>
        <legend className="text-sm font-semibold text-brand-900">Decision</legend>
        <div className="mt-3 space-y-2">
          {actions.map((a) => (
            <label
              key={a}
              className={`flex cursor-pointer gap-3 rounded-xl border p-3.5 text-sm transition-colors ${
                action === a ? "border-accent-500 bg-accent-100/40" : "border-line hover:border-brand-800/30"
              }`}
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
                <span className="block font-semibold text-ink">{actionCopy[a].label}</span>
                <span className="block text-muted">{actionCopy[a].description}</span>
              </span>
            </label>
          ))}
        </div>
        {errors.action ? <p id={`${uid}-action-error`} className="mt-2 text-sm font-medium text-red-700">{errors.action}</p> : null}
      </fieldset>

      <TextAreaField
        id={`${uid}-note`}
        label="Message to the buyer"
        optional={!selected?.noteRequired}
        hint="Shown to the buyer in their account and sent by email. Keep it factual."
        value={note}
        maxLength={2000}
        onChange={(e) => setNote(e.target.value)}
        error={errors.note}
      />

      <ActionButton variant={selected?.variant ?? "primary"} busy={busy} busyLabel="Saving…" className="w-full">
        {selected?.button ?? "Save decision"}
      </ActionButton>
    </form>
  );
}

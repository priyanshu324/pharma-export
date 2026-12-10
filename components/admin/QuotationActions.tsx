"use client";

import { useRouter } from "next/navigation";
import { useId, useState, type FormEvent } from "react";
import { PencilLine } from "lucide-react";

import { ActionButton, FormAlert } from "@/components/auth/ui";
import { TextAreaField } from "@/components/forms/fields";
import { ApiError, api } from "@/lib/auth/client";

type Result = { tone: "success" | "error"; text: string } | undefined;
const message = (e: unknown, fallback: string) => (e instanceof ApiError ? e.message : fallback);

/** Approve (which sends the quotation to the buyer) or return it to the preparer. */
export function ApprovalPanel({ quotationId, total }: { quotationId: string; total: string }) {
  const router = useRouter();
  const uid = useId();
  const [mode, setMode] = useState<"approve" | "return">("approve");
  const [note, setNote] = useState("");
  const [error, setError] = useState<string>();
  const [result, setResult] = useState<Result>();
  const [busy, setBusy] = useState(false);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    if (mode === "return" && note.trim().length < 10) {
      setError("Explain what needs to change (at least 10 characters).");
      return;
    }
    setError(undefined);
    setBusy(true);
    try {
      await api(`/api/admin/quotations/${quotationId}/${mode}`, { method: "POST", json: { note: note.trim() || null } });
      setResult({ tone: "success", text: mode === "approve" ? "Approved and sent to the buyer." : "Returned to the preparer." });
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
      <fieldset>
        <legend className="sr-only">Approval decision</legend>
        <div className="grid grid-cols-2 gap-2">
          {(["approve", "return"] as const).map((m) => (
            <label
              key={m}
              className={`flex cursor-pointer items-center justify-center gap-2 rounded-xl border p-3 text-sm font-semibold ${mode === m ? "border-accent-500 bg-accent-100/40 text-ink" : "border-line text-muted hover:border-brand-800/30"}`}
            >
              <input type="radio" name={`${uid}-mode`} checked={mode === m} onChange={() => setMode(m)} className="h-4 w-4 accent-accent-600" />
              {m === "approve" ? "Approve and send" : "Return for changes"}
            </label>
          ))}
        </div>
      </fieldset>
      <TextAreaField
        id={`${uid}-note`}
        label={mode === "approve" ? "Approval note (internal)" : "What needs to change? (internal)"}
        optional={mode === "approve"}
        value={note}
        maxLength={2000}
        onChange={(e) => setNote(e.target.value)}
        error={error}
      />
      {mode === "approve" ? <p className="text-xs text-muted">The buyer receives the quotation ({total}) by email and in the portal as soon as you approve it.</p> : null}
      <ActionButton variant={mode === "approve" ? "primary" : "secondary"} busy={busy} busyLabel="Saving…" className="w-full">
        {mode === "approve" ? "Approve and send to buyer" : "Return to preparer"}
      </ActionButton>
    </form>
  );
}

/** Start a new revision of a sent quotation (the buyer keeps seeing the current one until the revision is approved). */
export function ReviseQuotation({ quotationId, version }: { quotationId: string; version: number }) {
  const router = useRouter();
  const [error, setError] = useState<string>();
  const [busy, setBusy] = useState(false);

  async function revise() {
    setBusy(true);
    setError(undefined);
    try {
      await api(`/api/admin/quotations/${quotationId}/revise`, { method: "POST", json: { version } });
      router.refresh();
    } catch (e) {
      setError(message(e, "The revision could not be started."));
      setBusy(false);
    }
  }

  return (
    <div className="space-y-3">
      {error ? <FormAlert tone="error" title={error} /> : null}
      <p className="text-sm text-muted">Creates a new draft revision. The buyer keeps seeing the current revision and cannot accept it until the new one is approved and sent.</p>
      <ActionButton type="button" variant="secondary" onClick={revise} busy={busy} busyLabel="Starting…" className="w-full">
        <PencilLine className="h-4 w-4" aria-hidden="true" /> Start a revision
      </ActionButton>
    </div>
  );
}

export function MessageBuyer({ quotationId }: { quotationId: string }) {
  const router = useRouter();
  const uid = useId();
  const [text, setText] = useState("");
  const [error, setError] = useState<string>();
  const [result, setResult] = useState<Result>();
  const [busy, setBusy] = useState(false);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    if (text.trim().length < 10) {
      setError("Write at least 10 characters.");
      return;
    }
    setError(undefined);
    setBusy(true);
    try {
      await api(`/api/admin/quotations/${quotationId}/messages`, { method: "POST", json: { message: text.trim() } });
      setText("");
      setResult({ tone: "success", text: "Message sent to the buyer." });
      router.refresh();
    } catch (e) {
      setResult({ tone: "error", text: message(e, "The message could not be sent.") });
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={onSubmit} noValidate className="space-y-3">
      {result ? <FormAlert tone={result.tone} title={result.text} /> : null}
      <TextAreaField
        id={`${uid}-msg`}
        label="Message to the buyer"
        hint="Shown in the portal and sent by email."
        value={text}
        maxLength={2000}
        onChange={(e) => setText(e.target.value)}
        error={error}
      />
      <ActionButton variant="secondary" busy={busy} busyLabel="Sending…">Send message</ActionButton>
    </form>
  );
}

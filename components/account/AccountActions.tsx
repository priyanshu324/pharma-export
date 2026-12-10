"use client";

import { LogOut, Monitor, Upload } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";

import { ActionButton, FormAlert } from "@/components/auth/ui";
import { SelectField, TextAreaField } from "@/components/forms/fields";
import { ApiError, api } from "@/lib/auth/client";
import { authRoutes, uploadRules, verificationDocumentTypes } from "@/lib/auth/options";
import type { SessionInfo } from "@/lib/auth/types";

const dateTime = new Intl.DateTimeFormat("en-GB", { dateStyle: "medium", timeStyle: "short" });

export function SignOutButton({ className = "" }: { className?: string }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  async function signOut() {
    setBusy(true);
    await api("/api/auth/logout", { method: "POST" }).catch(() => undefined);
    router.replace(authRoutes.login);
    router.refresh();
  }
  return (
    <button
      type="button"
      onClick={signOut}
      disabled={busy}
      className={`inline-flex h-10 items-center gap-2 rounded-xl border border-brand-800/25 bg-white px-4 text-sm font-semibold text-brand-800 transition-colors hover:border-brand-800 hover:bg-brand-50 disabled:opacity-70 ${className}`}
    >
      <LogOut className="h-4 w-4" aria-hidden="true" />
      {busy ? "Signing out…" : "Sign out"}
    </button>
  );
}

function describeAgent(agent: string | null): string {
  if (!agent) return "Unknown device";
  const browser = /Edg\//.test(agent) ? "Edge" : /Chrome\//.test(agent) ? "Chrome" : /Firefox\//.test(agent) ? "Firefox" : /Safari\//.test(agent) ? "Safari" : "Browser";
  const os = /Windows/.test(agent) ? "Windows" : /Android/.test(agent) ? "Android" : /iPhone|iPad/.test(agent) ? "iOS" : /Mac OS X/.test(agent) ? "macOS" : /Linux/.test(agent) ? "Linux" : "";
  return os ? `${browser} on ${os}` : browser;
}

export function SessionsPanel() {
  const router = useRouter();
  const [sessions, setSessions] = useState<SessionInfo[] | null>(null);
  const [problem, setProblem] = useState<string>();
  const [busyId, setBusyId] = useState<string>();

  useEffect(() => {
    let active = true;
    api<{ items: SessionInfo[] }>("/api/auth/sessions")
      .then((r) => active && setSessions(r.items))
      .catch((e) => active && setProblem(e instanceof ApiError ? e.message : "Could not load your sessions."));
    return () => {
      active = false;
    };
  }, []);

  async function revoke(session: SessionInfo) {
    setBusyId(session.id);
    try {
      await api(`/api/auth/sessions/${session.id}`, { method: "DELETE" });
      if (session.current) {
        router.replace(authRoutes.login);
        router.refresh();
        return;
      }
      setSessions((all) => all?.filter((s) => s.id !== session.id) ?? null);
    } catch (e) {
      setProblem(e instanceof ApiError ? e.message : "Could not sign out that device.");
    } finally {
      setBusyId(undefined);
    }
  }

  async function revokeAll() {
    setBusyId("all");
    await api("/api/auth/logout-all", { method: "POST" }).catch(() => undefined);
    router.replace(authRoutes.login);
    router.refresh();
  }

  return (
    <div className="space-y-4">
      {problem ? <FormAlert tone="error" title={problem} /> : null}
      {sessions === null && !problem ? <p className="text-sm text-muted" role="status">Loading your devices…</p> : null}
      {sessions?.length ? (
        <ul className="divide-y divide-line rounded-2xl border border-line">
          {sessions.map((s) => (
            <li key={s.id} className="flex flex-col gap-3 p-4 sm:flex-row sm:items-center sm:justify-between">
              <div className="flex min-w-0 items-start gap-3">
                <Monitor className="mt-0.5 h-5 w-5 shrink-0 text-brand-800" aria-hidden="true" />
                <div className="min-w-0 text-sm">
                  <p className="font-semibold text-ink">
                    {describeAgent(s.user_agent)}
                    {s.current ? <span className="ml-2 rounded-full bg-accent-100 px-2 py-0.5 text-xs font-semibold text-accent-700">This device</span> : null}
                  </p>
                  <p className="text-muted">
                    Signed in {dateTime.format(new Date(s.created_at))} · last active {dateTime.format(new Date(s.last_seen_at))}
                    {s.ip ? ` · ${s.ip}` : ""}
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => revoke(s)}
                disabled={busyId !== undefined}
                className="self-start rounded-lg px-3 py-1.5 text-sm font-semibold text-red-800 hover:bg-red-50 disabled:opacity-60 sm:self-auto"
              >
                {busyId === s.id ? "Signing out…" : "Sign out"}
                <span className="sr-only"> {s.current ? "this device" : describeAgent(s.user_agent)}</span>
              </button>
            </li>
          ))}
        </ul>
      ) : null}
      <ActionButton type="button" variant="danger" onClick={revokeAll} busy={busyId === "all"} busyLabel="Signing out…">
        Sign out of all devices
      </ActionButton>
    </div>
  );
}

export function DocumentUpload() {
  const router = useRouter();
  const [file, setFile] = useState<File | null>(null);
  const [type, setType] = useState("");
  const [errors, setErrors] = useState<{ file?: string; type?: string }>({});
  const [result, setResult] = useState<{ tone: "success" | "error"; text: string }>();
  const [busy, setBusy] = useState(false);

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const formElement = event.currentTarget;
    const found = {
      file: !file
        ? "Choose a file."
        : !uploadRules.types.includes(file.type)
          ? "Upload a PDF, JPEG or PNG file."
          : file.size > uploadRules.maxBytes
            ? "The file is larger than 10 MB."
            : undefined,
      type: type ? undefined : "Choose the document type.",
    };
    setErrors(found);
    if (found.file || found.type || !file) return;
    const form = new FormData();
    form.append("documents", file, file.name);
    form.append("document_types", type);
    setBusy(true);
    try {
      await api("/api/buyer/organization/documents", { method: "POST", form });
      setResult({ tone: "success", text: `${file.name} was uploaded.` });
      setFile(null);
      setType("");
      formElement.reset();
      router.refresh();
    } catch (e) {
      setResult({ tone: "error", text: e instanceof ApiError ? e.message : "The upload failed." });
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={onSubmit} noValidate className="space-y-4">
      {result ? <FormAlert tone={result.tone} title={result.text} /> : null}
      <div className="grid gap-4 sm:grid-cols-2">
        <div>
          <label htmlFor="upload-file" className="block text-sm font-semibold text-brand-900">File</label>
          <input
            id="upload-file"
            type="file"
            accept={uploadRules.accept}
            onChange={(e) => setFile(e.target.files?.[0] ?? null)}
            aria-invalid={errors.file ? true : undefined}
            aria-describedby={errors.file ? "upload-file-error" : "upload-file-hint"}
            className="mt-2 block w-full rounded-xl border border-line bg-white text-sm text-ink file:mr-3 file:h-12 file:cursor-pointer file:border-0 file:bg-mist file:px-4 file:font-semibold file:text-brand-800"
          />
          <p id="upload-file-hint" className="mt-1 text-xs text-muted">PDF, JPEG or PNG, up to 10 MB.</p>
          {errors.file ? <p id="upload-file-error" className="mt-1 text-sm font-medium text-red-700">{errors.file}</p> : null}
        </div>
        <SelectField id="upload-type" label="Document type" value={type} onChange={(e) => setType(e.target.value)} error={errors.type}>
          <option value="">Choose…</option>
          {Object.entries(verificationDocumentTypes).map(([value, label]) => (
            <option key={value} value={value}>{label}</option>
          ))}
        </SelectField>
      </div>
      <ActionButton variant="secondary" busy={busy} busyLabel="Uploading…">
        <Upload className="h-4 w-4" aria-hidden="true" />
        Upload document
      </ActionButton>
    </form>
  );
}

export function ResubmitPanel() {
  const router = useRouter();
  const [note, setNote] = useState("");
  const [problem, setProblem] = useState<string>();
  const [busy, setBusy] = useState(false);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setProblem(undefined);
    try {
      await api("/api/buyer/organization/resubmit", { method: "POST", json: { note: note.trim() || null } });
      router.refresh();
    } catch (e) {
      setProblem(e instanceof ApiError ? e.message : "Could not resubmit your application.");
      setBusy(false);
    }
  }

  return (
    <form onSubmit={onSubmit} noValidate className="space-y-4">
      {problem ? <FormAlert tone="error" title={problem} /> : null}
      <TextAreaField
        id="resubmit-note"
        label="Message to our compliance team"
        optional
        hint="Tell us what you have added or changed."
        value={note}
        maxLength={2000}
        onChange={(e) => setNote(e.target.value)}
      />
      <ActionButton busy={busy} busyLabel="Sending…">Resubmit for verification</ActionButton>
    </form>
  );
}

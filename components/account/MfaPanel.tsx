"use client";

import { Check, Copy, Download, ExternalLink, ShieldCheck } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import { ActionButton, FormAlert, PasswordField } from "@/components/auth/ui";
import { TextField } from "@/components/forms/fields";
import { ApiError, api } from "@/lib/auth/client";
import type { MfaSummary } from "@/lib/auth/types";

const dateFmt = new Intl.DateTimeFormat("en-GB", { dateStyle: "medium" });

type Step = { kind: "idle" } | { kind: "scan"; secret: string; uri: string } | { kind: "codes"; codes: string[] };

function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<{ message: string; fields: Record<string, string> } | null>(null);
  async function run<T>(fn: () => Promise<T>): Promise<T | null> {
    setBusy(true);
    setError(null);
    try {
      return await fn();
    } catch (e) {
      setError(e instanceof ApiError ? { message: e.message, fields: e.fields } : { message: "Something went wrong. Please try again.", fields: {} });
      return null;
    } finally {
      setBusy(false);
    }
  }
  return { busy, error, run };
}

function RecoveryCodes({ codes, onDone }: { codes: string[]; onDone: () => void }) {
  const [saved, setSaved] = useState(false);
  const [copied, setCopied] = useState(false);
  const text = `Recovery codes for two-step sign-in. Each code works once.\n\n${codes.join("\n")}\n`;
  function download() {
    const url = URL.createObjectURL(new Blob([text], { type: "text/plain" }));
    const a = Object.assign(document.createElement("a"), { href: url, download: "recovery-codes.txt" });
    a.click();
    URL.revokeObjectURL(url);
  }
  return (
    <div className="space-y-4">
      <FormAlert tone="info" title="Save your recovery codes now">
        Each code signs you in once if you lose your phone. They are shown only this time. Keep them somewhere safe and private, such as a password manager.
      </FormAlert>
      <ol className="grid grid-cols-2 gap-2 rounded-2xl border border-line bg-surface p-4 font-mono text-sm text-ink sm:grid-cols-5">
        {codes.map((c) => <li key={c}>{c}</li>)}
      </ol>
      <div className="flex flex-wrap gap-3">
        <button type="button" onClick={download} className="inline-flex h-10 items-center gap-2 rounded-xl border border-line px-4 text-sm font-semibold text-brand-800 hover:bg-mist">
          <Download className="h-4 w-4" aria-hidden="true" />Download as a text file
        </button>
        <button type="button" onClick={() => navigator.clipboard.writeText(text).then(() => setCopied(true))}
          className="inline-flex h-10 items-center gap-2 rounded-xl border border-line px-4 text-sm font-semibold text-brand-800 hover:bg-mist">
          {copied ? <Check className="h-4 w-4" aria-hidden="true" /> : <Copy className="h-4 w-4" aria-hidden="true" />}{copied ? "Copied" : "Copy"}
        </button>
      </div>
      <label className="flex items-start gap-3 text-sm text-ink">
        <input type="checkbox" checked={saved} onChange={(e) => setSaved(e.target.checked)} className="mt-0.5 h-4 w-4 accent-accent-600" />
        I have saved these recovery codes.
      </label>
      <ActionButton type="button" disabled={!saved} onClick={onDone}>Done</ActionButton>
    </div>
  );
}

/** Set up, manage or (when allowed) switch off two-step sign-in with an authenticator app. */
export function MfaPanel({ mfa }: { mfa: MfaSummary }) {
  const router = useRouter();
  const [step, setStep] = useState<Step>({ kind: "idle" });
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [manage, setManage] = useState<"codes" | "disable" | null>(null);
  const { busy, error, run } = useAction();

  const finish = () => {
    setStep({ kind: "idle" });
    setManage(null);
    setPassword("");
    setCode("");
    router.refresh();
  };

  async function start(event: FormEvent) {
    event.preventDefault();
    const r = await run(() => api<{ secret: string; otpauth_uri: string }>("/api/auth/mfa/setup", { method: "POST", json: { password } }));
    if (r) {
      setPassword("");
      setStep({ kind: "scan", secret: r.secret, uri: r.otpauth_uri });
    }
  }

  async function enable(event: FormEvent) {
    event.preventDefault();
    const r = await run(() => api<{ recovery_codes: string[] }>("/api/auth/mfa/enable", { method: "POST", json: { code: code.trim() } }));
    if (r) {
      setCode("");
      setStep({ kind: "codes", codes: r.recovery_codes });
    }
  }

  async function confirmed(event: FormEvent) {
    event.preventDefault();
    const path = manage === "codes" ? "/api/auth/mfa/recovery-codes" : "/api/auth/mfa/disable";
    const r = await run(() => api<{ recovery_codes?: string[] }>(path, { method: "POST", json: { password, code: code.trim() } }));
    if (!r) return;
    if (r.recovery_codes) {
      setPassword("");
      setCode("");
      setStep({ kind: "codes", codes: r.recovery_codes });
    } else {
      finish();
    }
  }

  const alert = error ? <FormAlert tone="error" title={error.message} /> : null;

  if (step.kind === "codes") return <RecoveryCodes codes={step.codes} onDone={finish} />;

  if (step.kind === "scan") {
    const grouped = step.secret.match(/.{1,4}/g)?.join(" ") ?? step.secret;
    return (
      <form onSubmit={enable} noValidate className="space-y-4">
        {alert}
        <ol className="list-decimal space-y-3 pl-5 text-sm text-ink">
          <li>
            Open an authenticator app on your phone (for example Microsoft Authenticator, Google Authenticator or a password manager with one-time codes)
            and add an account with this setup key:
            <code className="mt-2 block select-all break-all rounded-xl border border-line bg-surface px-3 py-2 font-mono text-base tracking-wider text-brand-900">{grouped}</code>
            <a href={step.uri} className="mt-2 inline-flex items-center gap-1.5 font-semibold text-brand-800 underline-offset-2 hover:underline">
              On this phone? Open it in your authenticator app <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
            </a>
          </li>
          <li>Enter the 6-digit code the app shows for this account.</li>
        </ol>
        <TextField id="mfa-enable-code" label="6-digit code" inputMode="numeric" autoComplete="one-time-code" maxLength={8}
          value={code} onChange={(e) => setCode(e.target.value)} error={error?.fields.code} />
        <div className="flex flex-wrap gap-3">
          <ActionButton busy={busy} busyLabel="Checking…">Turn on two-step sign-in</ActionButton>
          <ActionButton type="button" variant="secondary" onClick={() => setStep({ kind: "idle" })}>Cancel</ActionButton>
        </div>
      </form>
    );
  }

  if (!mfa.enabled) {
    return (
      <form onSubmit={start} noValidate className="space-y-4">
        {alert}
        <p className="text-sm text-ink">
          Two-step sign-in asks for a code from an app on your phone after your password, so a stolen password alone cannot open your account.
          {mfa.required ? " It is required for staff accounts." : ""}
        </p>
        <PasswordField id="mfa-start-password" label="Confirm your password" value={password} onChange={setPassword} error={error?.fields.password} autoComplete="current-password" />
        <ActionButton busy={busy} busyLabel="Starting…">Set up two-step sign-in</ActionButton>
      </form>
    );
  }

  return (
    <div className="space-y-4">
      <p className="flex items-start gap-2 text-sm text-ink">
        <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-accent-600" aria-hidden="true" />
        <span>
          On{mfa.enabled_at ? ` since ${dateFmt.format(new Date(mfa.enabled_at))}` : ""}. You have{" "}
          <strong className={mfa.recovery_codes_left <= 3 ? "text-red-800" : ""}>{mfa.recovery_codes_left} recovery code{mfa.recovery_codes_left === 1 ? "" : "s"}</strong> left.
          {mfa.recovery_codes_left <= 3 ? " Create new ones soon." : ""}
        </span>
      </p>
      <div className="flex flex-wrap gap-3">
        <ActionButton type="button" variant="secondary" onClick={() => setManage(manage === "codes" ? null : "codes")}>New recovery codes</ActionButton>
        {!mfa.required ? (
          <ActionButton type="button" variant="danger" onClick={() => setManage(manage === "disable" ? null : "disable")}>Turn off</ActionButton>
        ) : null}
      </div>
      {mfa.required ? (
        <p className="text-xs text-muted">Required for staff accounts. If you change phones, sign in with a recovery code and set it up again, or ask a super administrator to reset it.</p>
      ) : null}
      {manage ? (
        <form onSubmit={confirmed} noValidate className="space-y-4 rounded-2xl border border-line p-4">
          {alert}
          <p className="text-sm text-ink">{manage === "codes" ? "Your current recovery codes stop working." : "Your account will be protected by your password only."}</p>
          <PasswordField id="mfa-manage-password" label="Your password" value={password} onChange={setPassword} error={error?.fields.password} autoComplete="current-password" />
          <TextField id="mfa-manage-code" label="Current code from your app" inputMode="numeric" autoComplete="one-time-code" maxLength={20}
            value={code} onChange={(e) => setCode(e.target.value)} error={error?.fields.code} />
          <ActionButton busy={busy} variant={manage === "disable" ? "danger" : "primary"}>{manage === "codes" ? "Create new codes" : "Turn off two-step sign-in"}</ActionButton>
        </form>
      ) : null}
    </div>
  );
}

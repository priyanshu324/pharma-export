"use client";

import Link from "next/link";
import { useEffect, useRef, useState, type FormEvent } from "react";

import { TextField } from "@/components/forms/fields";
import { ApiError, api, tokenFromHash } from "@/lib/auth/client";
import { authRoutes, roleLabels } from "@/lib/auth/options";
import type { Role } from "@/lib/auth/types";
import { ActionButton, FormAlert, PasswordField, emailPattern, passwordHint, passwordProblem } from "./ui";

/** Removes the one-time token from the address bar and browser history once it has been read. */
function readAndClearToken(): string | null {
  const token = tokenFromHash();
  if (token) window.history.replaceState(null, "", window.location.pathname);
  return token;
}

export function ForgotPasswordForm() {
  const [email, setEmail] = useState("");
  const [error, setError] = useState<string>();
  const [problem, setProblem] = useState<string>();
  const [sent, setSent] = useState(false);
  const [busy, setBusy] = useState(false);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    if (!emailPattern.test(email.trim())) {
      setError("Enter the email address you registered with.");
      document.getElementById("forgot-email")?.focus();
      return;
    }
    setError(undefined);
    setBusy(true);
    try {
      await api("/api/auth/forgot-password", { method: "POST", json: { email: email.trim() } });
      setSent(true);
    } catch (err) {
      setProblem(err instanceof ApiError ? err.message : "Something went wrong. Please try again.");
    } finally {
      setBusy(false);
    }
  }

  if (sent) {
    return (
      <FormAlert tone="success" title="Check your inbox">
        <p>
          If an account exists for <strong>{email.trim()}</strong>, we have sent a link to reset the password. It expires in 60 minutes
          and works once.
        </p>
        <p className="mt-3">
          <Link href={authRoutes.login} className="font-semibold text-brand-800 underline underline-offset-2">Back to sign in</Link>
        </p>
      </FormAlert>
    );
  }

  return (
    <form onSubmit={onSubmit} noValidate className="space-y-5">
      {problem ? <FormAlert tone="error" title={problem} /> : null}
      <TextField
        id="forgot-email"
        label="Business email"
        type="email"
        inputMode="email"
        autoComplete="email"
        value={email}
        onChange={(e) => setEmail(e.target.value)}
        error={error}
        maxLength={254}
      />
      <ActionButton busy={busy} busyLabel="Sending…" className="w-full sm:w-auto">
        Send reset link
      </ActionButton>
    </form>
  );
}

export function ResetPasswordForm() {
  const [token, setToken] = useState<string | null | undefined>(undefined);
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [errors, setErrors] = useState<{ password?: string; confirm?: string }>({});
  const [problem, setProblem] = useState<{ code: string; message: string }>();
  const [done, setDone] = useState(false);
  const [busy, setBusy] = useState(false);
  const started = useRef(false);

  useEffect(() => {
    // Read once: the fragment is cleared after reading, so a repeated effect (React development mode) would find nothing.
    if (started.current) return;
    started.current = true;
    // The token lives in the URL fragment, which only the browser can read.
    setToken(readAndClearToken());
  }, []);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    const found = {
      password: passwordProblem(password),
      confirm: confirm === password ? undefined : "The passwords do not match.",
    };
    setErrors(found);
    if (found.password || found.confirm) {
      document.getElementById(found.password ? "reset-password" : "reset-confirm")?.focus();
      return;
    }
    setBusy(true);
    setProblem(undefined);
    try {
      await api("/api/auth/reset-password", { method: "POST", json: { token, password } });
      setDone(true);
    } catch (err) {
      if (err instanceof ApiError && err.fields.password) setErrors({ password: err.fields.password });
      else setProblem(err instanceof ApiError ? { code: err.code, message: err.message } : { code: "error", message: "Something went wrong." });
    } finally {
      setBusy(false);
    }
  }

  if (token === undefined) return <p className="text-sm text-muted" role="status">Checking your link…</p>;

  if (done) {
    return (
      <FormAlert tone="success" title="Your password has been changed">
        <p>For your security, every device that was signed in has been signed out.</p>
        <p className="mt-3">
          <Link href={authRoutes.login} className="font-semibold text-brand-800 underline underline-offset-2">Sign in with your new password</Link>
        </p>
      </FormAlert>
    );
  }

  if (!token || problem?.code === "invalid_token") {
    return (
      <FormAlert tone="error" title="This link is invalid or has expired">
        <p>Password links work once and expire after 60 minutes.</p>
        <p className="mt-3">
          <Link href={authRoutes.forgotPassword} className="font-semibold text-red-900 underline underline-offset-2">Request a new link</Link>
        </p>
      </FormAlert>
    );
  }

  return (
    <form onSubmit={onSubmit} noValidate className="space-y-5">
      {problem ? <FormAlert tone="error" title={problem.message} /> : null}
      <PasswordField id="reset-password" label="New password" value={password} onChange={setPassword} error={errors.password} hint={passwordHint} autoComplete="new-password" />
      <PasswordField id="reset-confirm" label="Repeat new password" value={confirm} onChange={setConfirm} error={errors.confirm} autoComplete="new-password" />
      <ActionButton busy={busy} busyLabel="Saving…" className="w-full sm:w-auto">
        Save new password
      </ActionButton>
    </form>
  );
}

type Invitation = { full_name: string; email: string; role: Role };

/** Staff invitation: shows who was invited, then the invitee chooses their own password. */
export function AcceptInvitationForm() {
  const [token, setToken] = useState<string | null | undefined>(undefined);
  const [invitation, setInvitation] = useState<Invitation | null | undefined>(undefined);
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [errors, setErrors] = useState<{ password?: string; confirm?: string }>({});
  const [problem, setProblem] = useState<string>();
  const [done, setDone] = useState(false);
  const [busy, setBusy] = useState(false);
  const started = useRef(false);

  useEffect(() => {
    // Read once: the fragment is cleared after reading, so a repeated effect (React development mode) would find nothing.
    if (started.current) return;
    started.current = true;
    // The token lives in the URL fragment, which only the browser can read.
    const found = readAndClearToken();
    setToken(found);
    if (!found) return;
    api<{ invitation: Invitation }>("/api/auth/invitation", { method: "POST", json: { token: found } })
      .then((r) => setInvitation(r.invitation))
      .catch(() => setInvitation(null));
  }, []);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    const found = {
      password: passwordProblem(password),
      confirm: confirm === password ? undefined : "The passwords do not match.",
    };
    setErrors(found);
    if (found.password || found.confirm) {
      document.getElementById(found.password ? "invite-password" : "invite-confirm")?.focus();
      return;
    }
    setBusy(true);
    setProblem(undefined);
    try {
      await api("/api/auth/accept-invitation", { method: "POST", json: { token, password } });
      setDone(true);
    } catch (err) {
      if (err instanceof ApiError && err.fields.password) setErrors({ password: err.fields.password });
      else if (err instanceof ApiError && err.code === "invalid_token") setInvitation(null);
      else setProblem(err instanceof ApiError ? err.message : "Something went wrong.");
    } finally {
      setBusy(false);
    }
  }

  if (token === undefined || (token && invitation === undefined)) return <p className="text-sm text-muted" role="status">Checking your invitation…</p>;

  if (done) {
    return (
      <FormAlert tone="success" title="Your account is ready">
        <p>Sign in with your email address and the password you chose. You will be asked to set up two-step sign-in.</p>
        <p className="mt-3">
          <Link href={authRoutes.login} className="font-semibold text-brand-800 underline underline-offset-2">Sign in</Link>
        </p>
      </FormAlert>
    );
  }

  if (!token || !invitation) {
    return (
      <FormAlert tone="error" title="This invitation link is invalid or has expired">
        <p>Invitation links work once and expire after a limited time. They stop working when a new one is sent.</p>
        <p className="mt-3">Ask the administrator who invited you to send a new invitation.</p>
      </FormAlert>
    );
  }

  return (
    <form onSubmit={onSubmit} noValidate className="space-y-5">
      <p className="text-sm text-ink">
        Welcome, <span className="font-semibold">{invitation.full_name}</span>. You are joining as{" "}
        <span className="font-semibold">{roleLabels[invitation.role] ?? invitation.role}</span> with the email address{" "}
        <span className="font-semibold">{invitation.email}</span>. Choose your password.
      </p>
      {problem ? <FormAlert tone="error" title={problem} /> : null}
      <PasswordField id="invite-password" label="Password" value={password} onChange={setPassword} error={errors.password} hint={passwordHint} autoComplete="new-password" />
      <PasswordField id="invite-confirm" label="Repeat password" value={confirm} onChange={setConfirm} error={errors.confirm} autoComplete="new-password" />
      <ActionButton busy={busy} busyLabel="Saving…" className="w-full sm:w-auto">
        Accept invitation
      </ActionButton>
    </form>
  );
}

type VerifyState = { kind: "checking" } | { kind: "verified" } | { kind: "failed"; message: string };

export function VerifyEmail() {
  const [state, setState] = useState<VerifyState>({ kind: "checking" });
  const started = useRef(false);
  const [email, setEmail] = useState("");
  const [resent, setResent] = useState(false);

  useEffect(() => {
    if (started.current) return; // the link is single-use: never submit it twice
    started.current = true;
    const token = readAndClearToken();
    if (!token) {
      // eslint-disable-next-line react-hooks/set-state-in-effect
      setState({ kind: "failed", message: "This confirmation link is incomplete." });
      return;
    }
    api("/api/auth/verify-email", { method: "POST", json: { token } })
      .then(() => setState({ kind: "verified" }))
      .catch((err) => setState({ kind: "failed", message: err instanceof ApiError ? err.message : "We could not confirm your email." }));
  }, []);

  async function resend(event: FormEvent) {
    event.preventDefault();
    if (!emailPattern.test(email.trim())) return;
    await api("/api/auth/resend-verification", { method: "POST", json: { email: email.trim() } }).catch(() => undefined);
    setResent(true);
  }

  if (state.kind === "checking") return <p role="status" className="text-sm text-muted">Confirming your email address…</p>;

  if (state.kind === "verified") {
    return (
      <FormAlert tone="success" title="Email address confirmed">
        <p>Thank you. Our compliance team will now review your company details. You can sign in to follow the status.</p>
        <p className="mt-3">
          <Link href={authRoutes.login} className="font-semibold text-emerald-900 underline underline-offset-2">Sign in</Link>
        </p>
      </FormAlert>
    );
  }

  return (
    <div className="space-y-6">
      <FormAlert tone="error" title={state.message} />
      {resent ? (
        <FormAlert tone="info" title="Check your inbox">If the account exists and is unconfirmed, a new link is on its way.</FormAlert>
      ) : (
        <form onSubmit={resend} noValidate className="space-y-4">
          <TextField id="verify-email" label="Send a new link to" type="email" autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} maxLength={254} />
          <ActionButton variant="secondary">Send a new confirmation link</ActionButton>
        </form>
      )}
    </div>
  );
}

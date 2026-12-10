"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";

import { TextField } from "@/components/forms/fields";
import { ApiError, api } from "@/lib/auth/client";
import { authRoutes, safeNextPath } from "@/lib/auth/options";
import type { Me } from "@/lib/auth/types";
import { ActionButton, FormAlert, PasswordField, emailPattern } from "./ui";

type Problem = { code: string; message: string } | null;

export function LoginForm() {
  const router = useRouter();
  const params = useSearchParams();
  const next = params.get("next");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [errors, setErrors] = useState<{ email?: string; password?: string }>({});
  const [problem, setProblem] = useState<Problem>(null);
  const [busy, setBusy] = useState(false);
  const [resent, setResent] = useState(false);
  // Second step for accounts with two-step sign-in: a code from the authenticator app or a recovery code.
  const [stage, setStage] = useState<"password" | "code">("password");
  const [code, setCode] = useState("");

  useEffect(() => {
    if (problem) document.getElementById("login-alert")?.focus();
  }, [problem]);

  useEffect(() => {
    if (stage === "code") document.getElementById("login-code")?.focus();
  }, [stage]);

  function signedIn(me: Me) {
    const fallback = me.user.is_staff ? authRoutes.admin : me.catalogue_access ? authRoutes.dashboard : authRoutes.account;
    router.replace(me.mfa?.setup_required ? `${authRoutes.account}?mfa=setup#mfa` : safeNextPath(next, fallback));
    router.refresh();
  }

  async function onCode(event: FormEvent) {
    event.preventDefault();
    if (code.trim().length < 6) {
      setProblem({ code: "invalid_code", message: "Enter the 6-digit code from your authenticator app, or a recovery code." });
      return;
    }
    setBusy(true);
    setProblem(null);
    try {
      signedIn(await api<Me>("/api/auth/login/mfa", { method: "POST", json: { code: code.trim() } }));
    } catch (error) {
      setCode("");
      const p = error instanceof ApiError ? { code: error.code, message: error.message } : { code: "error", message: "Sign-in failed. Please try again." };
      if (p.code === "mfa_expired") setStage("password");
      setProblem(p);
      setBusy(false);
    }
  }

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    const found = {
      email: emailPattern.test(email.trim()) ? undefined : "Enter the email address you registered with.",
      password: password ? undefined : "Enter your password.",
    };
    setErrors(found);
    if (found.email || found.password) {
      document.getElementById(found.email ? "login-email" : "login-password")?.focus();
      return;
    }
    setBusy(true);
    setProblem(null);
    setResent(false);
    try {
      const result = await api<Me | { mfa_required: true }>("/api/auth/login", { method: "POST", json: { email: email.trim(), password } });
      if ("mfa_required" in result) {
        setPassword("");
        setStage("code");
        setBusy(false);
        return;
      }
      signedIn(result);
    } catch (error) {
      setPassword("");
      setProblem(error instanceof ApiError ? { code: error.code, message: error.message } : { code: "error", message: "Sign-in failed. Please try again." });
      setBusy(false);
    }
  }

  async function resend() {
    try {
      await api("/api/auth/resend-verification", { method: "POST", json: { email: email.trim() } });
      setResent(true);
    } catch (error) {
      setProblem({ code: "error", message: error instanceof ApiError ? error.message : "Could not send the link." });
    }
  }

  if (stage === "code") {
    return (
      <form onSubmit={onCode} noValidate className="space-y-5" aria-describedby={problem ? "login-alert" : undefined}>
        {problem ? <FormAlert id="login-alert" tone="error" title={problem.message} /> : null}
        <p className="text-sm text-ink">Open the authenticator app on your phone and enter the current code for this account.</p>
        <TextField
          id="login-code"
          label="6-digit code"
          inputMode="numeric"
          autoComplete="one-time-code"
          value={code}
          onChange={(e) => setCode(e.target.value)}
          maxLength={20}
          hint="Lost your phone? Enter one of your recovery codes instead."
        />
        <div className="flex flex-col-reverse items-start gap-4 sm:flex-row sm:items-center sm:justify-between">
          <button type="button" onClick={() => { setStage("password"); setProblem(null); setCode(""); }}
            className="text-sm font-semibold text-brand-800 underline-offset-2 hover:underline">
            Use a different account
          </button>
          <ActionButton busy={busy} busyLabel="Checking…" className="w-full sm:w-auto">
            Verify and sign in
          </ActionButton>
        </div>
      </form>
    );
  }

  return (
    <form onSubmit={onSubmit} noValidate className="space-y-5" aria-describedby={problem ? "login-alert" : undefined}>
      {problem ? (
        <FormAlert id="login-alert" tone={problem.code === "email_unverified" ? "info" : "error"} title={problem.message}>
          {problem.code === "email_unverified" ? (
            resent ? (
              <p>If the account exists and is unconfirmed, a new link is on its way. Check your inbox and spam folder.</p>
            ) : (
              <button type="button" onClick={resend} className="font-semibold text-brand-800 underline underline-offset-2 hover:text-brand-950">
                Send me a new confirmation link
              </button>
            )
          ) : null}
        </FormAlert>
      ) : null}

      <TextField
        id="login-email"
        label="Business email"
        type="email"
        inputMode="email"
        autoComplete="username"
        value={email}
        onChange={(e) => setEmail(e.target.value)}
        error={errors.email}
        maxLength={254}
      />
      <PasswordField id="login-password" label="Password" value={password} onChange={setPassword} error={errors.password} autoComplete="current-password" />

      <div className="flex flex-col-reverse items-start gap-4 sm:flex-row sm:items-center sm:justify-between">
        <Link href={authRoutes.forgotPassword} className="text-sm font-semibold text-brand-800 underline-offset-2 hover:underline">
          Forgot your password?
        </Link>
        <ActionButton busy={busy} busyLabel="Signing in…" className="w-full sm:w-auto">
          Sign in
        </ActionButton>
      </div>
    </form>
  );
}

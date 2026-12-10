"use client";

import { CircleAlert, CircleCheck, Eye, EyeOff, Info, LoaderCircle } from "lucide-react";
import { useState, type ReactNode } from "react";

import { TextField } from "@/components/forms/fields";

type AlertTone = "error" | "success" | "info";

const alertTones: Record<AlertTone, { box: string; Icon: typeof Info }> = {
  error: { box: "border-red-200 bg-red-50 text-red-900", Icon: CircleAlert },
  success: { box: "border-emerald-200 bg-emerald-50 text-emerald-950", Icon: CircleCheck },
  info: { box: "border-brand-800/15 bg-brand-50 text-brand-900", Icon: Info },
};

/** Announced form-level message. Errors use role="alert"; others are polite status updates. */
export function FormAlert({ tone, title, children, id }: { tone: AlertTone; title?: string; children?: ReactNode; id?: string }) {
  const { box, Icon } = alertTones[tone];
  return (
    <div
      id={id}
      tabIndex={-1}
      role={tone === "error" ? "alert" : "status"}
      className={`flex gap-3 rounded-2xl border px-4 py-3.5 text-sm leading-relaxed focus:outline-none sm:px-5 ${box}`}
    >
      <Icon className="mt-0.5 h-5 w-5 shrink-0" aria-hidden="true" />
      <div className="min-w-0">
        {title ? <p className="font-semibold">{title}</p> : null}
        {children ? <div className={title ? "mt-0.5" : ""}>{children}</div> : null}
      </div>
    </div>
  );
}

type ButtonProps = {
  busy?: boolean;
  busyLabel?: string;
  children: ReactNode;
  variant?: "primary" | "secondary" | "danger";
  type?: "submit" | "button";
  onClick?: () => void;
  disabled?: boolean;
  className?: string;
};

const buttonVariants = {
  primary: "bg-accent-600 text-white shadow-[0_6px_16px_-6px_rgb(11_127_138/0.55)] hover:bg-accent-700",
  secondary: "border border-brand-800/25 bg-white text-brand-800 hover:border-brand-800 hover:bg-brand-50",
  danger: "border border-red-700/30 bg-white text-red-800 hover:border-red-700 hover:bg-red-50",
};

export function ActionButton({ busy, busyLabel = "Please wait…", children, variant = "primary", type = "submit", onClick, disabled, className = "" }: ButtonProps) {
  return (
    <button
      type={type}
      onClick={onClick}
      disabled={busy || disabled}
      aria-busy={busy || undefined}
      className={`inline-flex h-12 items-center justify-center gap-2 rounded-xl px-6 text-base font-semibold transition-colors duration-200 disabled:cursor-not-allowed disabled:opacity-70 ${buttonVariants[variant]} ${className}`}
    >
      {busy ? (
        <>
          <LoaderCircle className="h-4 w-4 animate-spin motion-reduce:animate-none" aria-hidden="true" />
          {busyLabel}
        </>
      ) : (
        children
      )}
    </button>
  );
}

type PasswordFieldProps = {
  id: string;
  label: string;
  value: string;
  onChange: (value: string) => void;
  error?: string;
  hint?: ReactNode;
  autoComplete: "current-password" | "new-password";
};

export function PasswordField({ id, label, value, onChange, error, hint, autoComplete }: PasswordFieldProps) {
  const [visible, setVisible] = useState(false);
  return (
    <TextField
      id={id}
      label={label}
      type={visible ? "text" : "password"}
      value={value}
      onChange={(e) => onChange(e.target.value)}
      error={error}
      hint={hint}
      autoComplete={autoComplete}
      maxLength={128}
      spellCheck={false}
      trailing={
        <button
          type="button"
          onClick={() => setVisible((v) => !v)}
          aria-label={visible ? "Hide password" : "Show password"}
          aria-pressed={visible}
          aria-controls={id}
          className="inline-flex h-10 w-10 items-center justify-center rounded-lg text-muted transition-colors hover:bg-mist hover:text-brand-800"
        >
          {visible ? <EyeOff className="h-5 w-5" aria-hidden="true" /> : <Eye className="h-5 w-5" aria-hidden="true" />}
        </button>
      }
    />
  );
}

export const passwordHint = "At least 12 characters. A short phrase of unrelated words works well. Avoid your name or email.";

/** Mirrors backend/app/security/passwords.py so most problems are caught before submitting. */
export function passwordProblem(password: string, email = "", fullName = ""): string | undefined {
  if (password.length < 12) return "Use at least 12 characters.";
  if (password.length > 128) return "Use at most 128 characters.";
  if (new Set(password).size <= 3) return "This password is too simple.";
  const local = email.split("@")[0]?.toLowerCase() ?? "";
  if (local.length >= 4 && password.toLowerCase().includes(local)) return "Do not include your email address in the password.";
  if (fullName.toLowerCase().split(/\s+/).some((part) => part.length >= 4 && password.toLowerCase().includes(part)))
    return "Do not include your name in the password.";
  return undefined;
}

export const emailPattern = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;

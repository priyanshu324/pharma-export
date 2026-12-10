"use client";

import { CircleAlert, CircleCheck, Info, LoaderCircle, Pencil, RotateCcw, Send } from "lucide-react";
import type { MouseEvent } from "react";

import type { FormStatus } from "./useEnquiryForm";

/**
 * Honeypot: an input people never see or reach with the keyboard. Automated form fillers tend to fill
 * every field, and the API rejects submissions where this one is not empty.
 */
export function HoneypotField({ idPrefix }: { idPrefix: string }) {
  return (
    <div aria-hidden="true" className="absolute -left-[10000px] top-auto h-px w-px overflow-hidden">
      <label htmlFor={`${idPrefix}-website`}>Leave this field empty</label>
      <input id={`${idPrefix}-website`} name="website" type="text" tabIndex={-1} autoComplete="off" defaultValue="" />
    </div>
  );
}

/** Shown above each enquiry form: where the details go and what happens next. */
export function EnquiryNote({ id }: { id: string }) {
  return (
    <div id={id} role="note" className="flex gap-3 rounded-2xl border border-accent-500/30 bg-accent-100/60 px-4 py-3.5 text-sm leading-relaxed text-brand-950 sm:px-5">
      <Info className="mt-0.5 h-5 w-5 shrink-0 text-accent-700" aria-hidden="true" />
      <p>Your enquiry goes straight to our sales team, who reply by email. We use these details only to answer it.</p>
    </div>
  );
}

type ErrorSummaryProps = {
  /** Element id; the form hook focuses it after a failed submit. */
  id: string;
  errors: { id: string; message: string }[];
};

/** Focused after a failed submit; each item moves focus to the field it describes. */
export function ErrorSummary({ id, errors }: ErrorSummaryProps) {
  const focusField = (event: MouseEvent<HTMLAnchorElement>, id: string) => {
    event.preventDefault();
    const element = document.getElementById(id);
    element?.focus();
    element?.scrollIntoView({ block: "center" });
  };

  return (
    <div
      id={id}
      tabIndex={-1}
      aria-labelledby={`${id}-title`}
      className="rounded-2xl border border-red-200 bg-red-50 p-5 focus:outline-none focus-visible:ring-4 focus-visible:ring-red-600/20"
    >
      <h2 id={`${id}-title`} className="flex items-center gap-2 font-semibold text-red-800">
        <CircleAlert className="h-5 w-5" aria-hidden="true" />
        Please correct {errors.length === 1 ? "1 field" : `${errors.length} fields`} before continuing
      </h2>
      <ul className="mt-3 list-disc space-y-1 pl-6 text-sm text-red-800">
        {errors.map((error) => (
          <li key={error.id}>
            <a href={`#${error.id}`} onClick={(event) => focusField(event, error.id)} className="underline underline-offset-2 hover:text-red-950">
              {error.message}
            </a>
          </li>
        ))}
      </ul>
    </div>
  );
}

export function SubmitButton({ status, label }: { status: FormStatus; label: string }) {
  const submitting = status === "submitting";
  return (
    <button
      type="submit"
      disabled={submitting}
      className="inline-flex h-12 w-full items-center justify-center gap-2 rounded-xl bg-accent-600 px-6 text-base font-semibold text-white shadow-[0_6px_16px_-6px_rgb(11_127_138/0.55)] transition-colors duration-200 hover:bg-accent-700 disabled:cursor-progress disabled:opacity-80 sm:w-auto"
    >
      {submitting ? (
        <>
          <LoaderCircle className="h-4 w-4 animate-spin motion-reduce:animate-none" aria-hidden="true" />
          Sending…
        </>
      ) : (
        <>
          {label}
          <Send className="h-4 w-4" aria-hidden="true" />
        </>
      )}
    </button>
  );
}

type SubmissionResultProps = {
  status: Extract<FormStatus, "sent" | "error">;
  /** Our reference for a sent enquiry. */
  reference?: string;
  /** The same answers had already been received; nothing new was stored. */
  duplicate?: boolean;
  /** Why sending failed (from the server where possible). */
  errorMessage?: string;
  summary: { label: string; value: string }[];
  onEdit: () => void;
  onReset: () => void;
  /** Heading id; the form hook focuses it so the outcome is announced. */
  titleId: string;
};

/** Outcome panel: a confirmation with our reference, or the reason the enquiry was not sent. */
export function SubmissionResult({ status, reference, duplicate, errorMessage, summary, onEdit, onReset, titleId }: SubmissionResultProps) {
  if (status === "error") {
    return (
      <div className="rounded-3xl border border-red-200 bg-red-50 p-6 sm:p-8">
        <h2 id={titleId} tabIndex={-1} className="text-xl font-bold text-red-900 focus:outline-none">
          Your enquiry was not sent
        </h2>
        <p className="mt-2 text-red-900/80">{errorMessage} Your details are still in the form.</p>
        <button
          type="button"
          onClick={onEdit}
          className="mt-6 inline-flex h-11 items-center gap-2 rounded-xl bg-red-700 px-5 font-semibold text-white hover:bg-red-800"
        >
          <Pencil className="h-4 w-4" aria-hidden="true" />
          Back to the form
        </button>
      </div>
    );
  }

  return (
    <div className="rounded-3xl border border-line bg-white p-6 shadow-[var(--shadow-card)] sm:p-8">
      <span className="inline-flex items-center gap-2 rounded-full bg-accent-100 px-3 py-1 text-xs font-semibold uppercase tracking-[0.12em] text-accent-700">
        <CircleCheck className="h-3.5 w-3.5" aria-hidden="true" />
        {duplicate ? "Already received" : "Enquiry sent"}
      </span>
      <h2 id={titleId} tabIndex={-1} className="mt-4 text-2xl font-bold tracking-tight text-brand-900 focus:outline-none">
        {duplicate ? "We already have this enquiry" : "Thank you. Our team has your enquiry"}
      </h2>
      <p className="mt-3 leading-relaxed text-muted">
        {duplicate ? "It was received earlier, so it was not sent again. " : null}
        We will reply by email. Your reference is <span className="font-semibold text-brand-900">{reference}</span>;
        please quote it if you contact us about this enquiry.
      </p>

      <dl className="mt-6 divide-y divide-line rounded-2xl border border-line bg-surface">
        {summary.map((item) => (
          <div key={item.label} className="grid gap-1 px-4 py-3 sm:grid-cols-3 sm:gap-4">
            <dt className="text-sm font-semibold text-brand-900">{item.label}</dt>
            <dd className="whitespace-pre-line break-words text-sm text-ink sm:col-span-2">{item.value || "—"}</dd>
          </div>
        ))}
      </dl>

      <div className="mt-6">
        <button
          type="button"
          onClick={onReset}
          className="inline-flex h-11 items-center justify-center gap-2 rounded-xl border border-brand-800/25 bg-white px-5 font-semibold text-brand-800 transition-colors hover:border-brand-800 hover:bg-brand-50"
        >
          <RotateCcw className="h-4 w-4" aria-hidden="true" />
          Send another enquiry
        </button>
      </div>
    </div>
  );
}

/** Loading state while a form reads its URL prefill (Suspense fallback). */
export function FormSkeleton() {
  return (
    <div aria-busy="true" className="space-y-6 rounded-3xl border border-line bg-white p-6 sm:p-8">
      <span className="sr-only">Loading form…</span>
      <div className="h-14 animate-pulse rounded-2xl bg-mist motion-reduce:animate-none" />
      {[0, 1, 2, 3].map((row) => (
        <div key={row} className="space-y-2">
          <div className="h-4 w-32 animate-pulse rounded bg-mist motion-reduce:animate-none" />
          <div className="h-12 animate-pulse rounded-xl bg-mist motion-reduce:animate-none" />
        </div>
      ))}
      <div className="h-12 w-44 animate-pulse rounded-xl bg-mist motion-reduce:animate-none" />
    </div>
  );
}

"use client";

import { useEffect, useRef, useState, type ChangeEvent, type FormEvent } from "react";

import { ApiError } from "@/lib/auth/client";
import { newClientToken, submitEnquiry, type EnquiryPayload, type EnquiryReceipt } from "@/lib/enquiry";
import { compactErrors, type FormErrors, type FormValues } from "@/lib/validation";

export type FormStatus = "editing" | "submitting" | "sent" | "error";

type Options<T extends FormValues> = {
  /** Prefix for field ids, so the error summary can link to each field. */
  idPrefix: string;
  initialValues: T;
  validate: (values: T) => FormErrors<T>;
  /** The request body for POST /api/enquiries, built from the checked values. */
  toPayload: (values: T) => EnquiryPayload;
  /** API field name -> form field, so errors found by the server appear next to the right field. */
  serverFields: Record<string, keyof T>;
};

const FALLBACK_ERROR = "Your enquiry could not be sent. Please try again in a moment.";

/**
 * Shared state for the public enquiry forms:
 * - errors show after a field is left, or for every field after a submit attempt;
 * - a failed submit moves focus to the error summary, including errors the server found;
 * - while sending, the submit button is disabled, and the same answers always go with the same
 *   idempotency key, so a double click or a retry never stores the enquiry twice;
 * - only a receipt from the server (the enquiry is stored) shows the confirmation; any other outcome
 *   shows the reason and keeps the entered values. Focus moves to the outcome so screen-reader
 *   users hear it.
 */
export function useEnquiryForm<T extends FormValues>({ idPrefix, initialValues, validate, toPayload, serverFields }: Options<T>) {
  const [values, setValues] = useState<T>(initialValues);
  const [touched, setTouched] = useState<Partial<Record<keyof T, boolean>>>({});
  const [failedAttempts, setFailedAttempts] = useState(0);
  const [status, setStatus] = useState<FormStatus>("editing");
  const [receipt, setReceipt] = useState<EnquiryReceipt | null>(null);
  const [errorMessage, setErrorMessage] = useState<string>(FALLBACK_ERROR);
  const [serverErrors, setServerErrors] = useState<FormErrors<T>>({});
  // One key per distinct set of answers; changed answers get a new key (only read in event handlers).
  const attempt = useRef<{ answers: string; token: string } | null>(null);
  // Set synchronously, so a second click before React re-renders the disabled button is ignored.
  const inFlight = useRef(false);
  // Focus targets are located by id inside effects (no refs exposed during render).
  const summaryId = `${idPrefix}-error-summary`;
  const resultId = `${idPrefix}-result-title`;

  const errors = compactErrors<T>({ ...validate(values), ...serverErrors });
  const fieldId = (name: keyof T) => `${idPrefix}-${String(name)}`;
  const errorList = (Object.keys(errors) as (keyof T)[]).map((name) => ({
    id: fieldId(name),
    message: errors[name] as string,
  }));

  useEffect(() => {
    if (failedAttempts > 0) document.getElementById(summaryId)?.focus();
  }, [failedAttempts, summaryId]);

  useEffect(() => {
    if (status === "sent" || status === "error") document.getElementById(resultId)?.focus();
  }, [status, resultId]);

  const set = (name: keyof T, value: string) => {
    setValues((prev) => ({ ...prev, [name]: value }));
    setServerErrors((prev) => (prev[name] ? { ...prev, [name]: undefined } : prev));
  };

  /** Props for one field: id, name, value, change/blur handlers and its visible error. */
  const field = (name: keyof T) => ({
    id: fieldId(name),
    name: String(name),
    value: values[name],
    onChange: (event: ChangeEvent<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>) =>
      set(name, event.target.value),
    onBlur: () => setTouched((prev) => ({ ...prev, [name]: true })),
    error: failedAttempts > 0 || touched[name] ? errors[name] : undefined,
  });

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (status === "submitting" || inFlight.current) return;
    if (errorList.length > 0) {
      setFailedAttempts((count) => count + 1);
      return;
    }
    const honeypot = event.currentTarget.elements.namedItem("website");
    const payload = toPayload(values);
    const answers = JSON.stringify(payload);
    if (attempt.current?.answers !== answers) attempt.current = { answers, token: newClientToken() };
    inFlight.current = true;
    setStatus("submitting");
    try {
      setReceipt(
        await submitEnquiry({
          ...payload,
          client_token: attempt.current.token,
          website: honeypot instanceof HTMLInputElement ? honeypot.value : "",
        }),
      );
      setStatus("sent");
    } catch (error) {
      if (error instanceof ApiError && error.status === 422 && Object.keys(error.fields).length > 0) {
        const mapped: FormErrors<T> = {};
        for (const [key, message] of Object.entries(error.fields)) {
          const target = serverFields[key.split(".")[0]];
          if (target) mapped[target] = message;
        }
        if (Object.keys(mapped).length > 0) {
          // Back to the form with the server's reasons next to the fields.
          setServerErrors(mapped);
          setStatus("editing");
          setFailedAttempts((count) => count + 1);
          return;
        }
      }
      // Anything else (rate limit, rejected, network, server error): say why, keep the values.
      setErrorMessage(error instanceof ApiError ? error.message : FALLBACK_ERROR);
      setStatus("error");
    } finally {
      inFlight.current = false;
    }
  };

  return {
    values,
    set,
    field,
    errorList,
    showErrorSummary: failedAttempts > 0 && errorList.length > 0,
    summaryId,
    resultId,
    status,
    receipt,
    errorMessage,
    handleSubmit,
    /** Return to the form with the entered values intact. */
    edit: () => setStatus("editing"),
    /** Clear the form and start again. */
    reset: () => {
      setValues(initialValues);
      setTouched({});
      setFailedAttempts(0);
      setServerErrors({});
      setReceipt(null);
      attempt.current = null;
      setStatus("editing");
    },
  };
}

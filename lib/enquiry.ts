/**
 * Enquiry submission from the public contact and quote forms.
 *
 * Sends the enquiry to `POST /api/enquiries` (same origin; the website forwards it to the API), which
 * checks it again, stores it and notifies the sales team. Visitors need no account. The API answers
 * only after the enquiry is stored, so a receipt always means it was saved. Nothing is emailed back to
 * the address entered in the form.
 */

import { api } from "@/lib/auth/client";

export type EnquiryKind = "quote" | "contact" | "business";

/** Body of POST /api/enquiries. Keys match backend/app/models.py `EnquiryIn`. */
export type EnquiryPayload = {
  kind: EnquiryKind;
  name: string;
  email: string;
  phone?: string;
  company?: string;
  country?: string;
  enquiry_type?: string;
  product_interests?: string[];
  quantity?: string;
  message: string;
  /** Idempotency key for one set of answers: resending the same answers returns the stored enquiry. */
  client_token?: string;
  /** Honeypot field, hidden from people; anything typed into it marks the submission as automated. */
  website?: string;
};

export type EnquiryReceipt = {
  /** Our reference, for example ENQ-2026-00042. */
  reference: string;
  /** True when the same answers had already been received; nothing new was stored. */
  duplicate: boolean;
  message: string;
};

export function submitEnquiry(payload: EnquiryPayload): Promise<EnquiryReceipt> {
  return api<EnquiryReceipt>("/api/enquiries", { method: "POST", json: payload });
}

/** A random idempotency key (UUID v4 where available). */
export function newClientToken(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") return crypto.randomUUID();
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  return Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
}

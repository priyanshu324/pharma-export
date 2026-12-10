/**
 * Labels for the Phase 8 vocabularies in backend/app/domain.py (keys must match the backend).
 * Wording is careful: an "approved" eligibility is a record of a human compliance decision, never a
 * claim that a product is legally approved for export or import.
 */

import type { Tone } from "@/lib/rfq/labels";
import { manufacturerDocLabels } from "@/lib/ops/labels";
import { rfqDocumentLabels } from "@/lib/rfq/labels";

export const eligibilityLabels: Record<string, string> = {
  not_reviewed: "Not reviewed",
  information_required: "Information required",
  under_review: "Under review",
  approved: "Approved by compliance",
  restricted: "Restricted",
  rejected: "Rejected",
  expired: "Expired",
};

export const eligibilityTone = (s: string): Tone =>
  s === "approved" ? "success" : s === "rejected" ? "danger" : s === "restricted" || s === "information_required" || s === "expired" ? "action" : s === "under_review" ? "info" : "muted";

/** Statuses a reviewer can choose; not reviewed and expired are set by the system. */
export const decisionLabels: Record<string, string> = {
  under_review: "Under review",
  information_required: "Information required",
  approved: "Approve for this country",
  restricted: "Restricted",
  rejected: "Rejected",
};

export const registrationLabels: Record<string, string> = {
  unknown: "Unknown",
  not_required: "Not required",
  not_registered: "Not registered",
  application_pending: "Application pending",
  registered: "Registered",
};

export const profileLabels: Record<string, string> = { unverified: "Not verified", verified: "Verified", needs_review: "Needs review" };
export const profileTone = (s: string): Tone => (s === "verified" ? "success" : s === "needs_review" ? "danger" : "action");

export const roleLabels: Record<string, string> = { export_origin: "Export origin", destination: "Destination" };

export const scopeLabels: Record<string, string> = {
  product: "Product",
  manufacturer: "Manufacturer",
  buyer: "Buyer company",
  shipment: "Shipment",
};

export const ownerLabels: Record<string, string> = {
  manufacturer: "Manufacturer",
  product: "Product",
  batch: "Batch",
  buyer: "Buyer company",
  order: "Sales order",
  shipment: "Shipment",
  payment: "Payment",
};

export const documentStateLabels: Record<string, string> = {
  verified: "Verified",
  pending: "Awaiting verification",
  rejected: "Rejected",
  expired: "Expired",
  expiring: "Expiring soon",
  missing: "Not on file",
  attached: "Attached, not registered",
  not_applicable: "Not needed",
  superseded: "Superseded",
  withdrawn: "Withdrawn",
};

export const documentStateTone = (s: string): Tone =>
  s === "verified" ? "success" : s === "rejected" || s === "expired" || s === "missing" ? "danger" : s === "not_applicable" ? "muted" : "action";

export const documentStatusLabels: Record<string, string> = { active: "Current", superseded: "Superseded", withdrawn: "Withdrawn", all: "All versions" };

export const issuerLabels: Record<string, string> = {
  exporter: "Prepared by us (exporter)",
  issuing_body: "Issued by an external body",
  manufacturer: "Issued by the manufacturer",
  insurer: "Issued by the insurer",
  carrier: "Issued by the carrier",
  other: "Other",
};

const extraDocLabels: Record<string, string> = {
  product_registration: "Product registration certificate",
  marketing_authorisation: "Marketing authorisation",
  label_artwork: "Label artwork",
  batch_release_record: "Batch release record",
  importer_licence: "Importer licence",
  wholesale_licence: "Wholesale licence",
  company_registration: "Company registration",
  tax_registration: "Tax registration",
  purchase_order: "Purchase order",
  proforma_invoice: "Proforma invoice",
  sales_contract: "Sales contract",
  payment_proof: "Payment proof",
};

export function docTypeLabel(type: string): string {
  return extraDocLabels[type] ?? rfqDocumentLabels[type] ?? manufacturerDocLabels[type] ?? type.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());
}

export const docTypeOptions = (types: string[]) => types.map((value) => ({ value, label: docTypeLabel(value) }));

const actionLabels: Record<string, string> = {
  "country_profile.created": "Profile created",
  "country_profile.updated": "Profile details changed",
  "country_profile.requirement_added": "Required document added",
  "country_profile.requirement_removed": "Required document removed",
  "country_profile.restriction_added": "Restriction added",
  "country_profile.restriction_removed": "Restriction removed",
  "country_profile.source_added": "Source reference added",
  "country_profile.source_removed": "Source reference removed",
  "country_profile.reviewed": "Profile reviewed",
  "eligibility.opened": "Review opened",
  "eligibility.expired": "Approval expired",
  "document.uploaded": "Uploaded",
  "document.version_added": "New version uploaded",
  "document.superseded": "Superseded by a new version",
  "document.verified": "Verified",
  "document.rejected": "Rejected in verification",
  "document.withdrawn": "Withdrawn",
  "document.downloaded": "Downloaded",
};

export function actionLabel(action: string): string {
  if (actionLabels[action]) return actionLabels[action];
  if (action.startsWith("eligibility.")) return `Decision: ${eligibilityLabels[action.slice(12)] ?? action.slice(12)}`;
  return action;
}

export function fileSize(bytes: number): string {
  return bytes >= 1024 * 1024 ? `${(bytes / 1024 / 1024).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

export type HistoryEntry = {
  action: string; actor: string | null; at: string; reason: string | null; changed: string[];
  before: Record<string, unknown> | null; after: Record<string, unknown> | null; version?: number;
};

export type ControlledDocument = {
  id: string; owner: { type: string; id: string; label: string | null }; document_type: string; title: string;
  reference_number: string | null; issued_by: string | null; issue_date: string | null; expiry_date: string | null;
  expired: boolean; days_to_expiry: number | null; version: number; status: string; state: string;
  filename: string; content_type: string; size: number; uploaded_at: string;
  lineage_id?: string; supersedes?: string | null; sha256?: string; buyer_visible?: boolean; uploaded_by?: string | null;
  verification?: { status: string; by: string | null; at: string | null; note: string | null };
  withdrawn?: { by: string | null; at: string | null; reason: string } | null; retention_until?: string;
};

export type RequirementCheck = {
  country: string; country_code: string; requirement_id: string; scope: string; document_type: string; mandatory: boolean;
  note: string | null; state: string; document: { id: string; version: number; title: string; expiry_date: string | null } | null;
};

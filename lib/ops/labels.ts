/** Labels and tones for orders, payments, shipments and inventory. Keys mirror backend/app/domain.py. */

import type { Tone } from "@/lib/rfq/labels";

export const orderStatusLabels: Record<string, string> = {
  pending_sales_review: "Sales review",
  pending_compliance_review: "Compliance review",
  pending_inventory_confirmation: "Inventory confirmation",
  pending_finance_review: "Finance review",
  pending_final_approval: "Final approval",
  approved: "Approved",
  in_fulfilment: "In fulfilment",
  shipped: "Shipped",
  delivered: "Delivered",
  rejected: "Rejected",
  cancelled: "Cancelled",
};

/** What a buyer sees while the order goes through internal approvals. */
export function buyerOrderStatus(status: string): string {
  return status.startsWith("pending_") ? "Being confirmed" : (orderStatusLabels[status] ?? status);
}

export function orderTone(status: string): Tone {
  if (status.startsWith("pending_")) return "action";
  if (status === "approved" || status === "in_fulfilment" || status === "shipped") return "info";
  if (status === "delivered") return "success";
  if (status === "rejected") return "danger";
  return "muted";
}

export const approvalSteps = [
  { key: "sales", label: "Sales review" },
  { key: "compliance", label: "Compliance review" },
  { key: "inventory", label: "Inventory confirmation" },
  { key: "finance", label: "Finance review" },
  { key: "final", label: "Final approval" },
] as const;

export const paymentStatusLabels: Record<string, string> = {
  pending_verification: "Awaiting verification",
  verified: "Verified",
  rejected: "Not confirmed",
  // A payment voided while awaiting verification (recorded in error or a duplicate); it is kept, but counts for nothing.
  cancelled: "Voided",
};
export const paymentTone = (s: string): Tone => (s === "verified" ? "success" : s === "rejected" ? "danger" : s === "cancelled" ? "muted" : "action");
export const paymentSummaryLabels: Record<string, string> = { paid: "Paid", partially_paid: "Partially paid", unpaid: "Unpaid" };
export const paymentMethodLabels: Record<string, string> = {
  bank_transfer: "Bank transfer",
  letter_of_credit: "Letter of credit",
  cheque: "Cheque",
  other: "Other",
};

export const shipmentStatusLabels: Record<string, string> = {
  pending: "Pending",
  preparing: "Preparing",
  ready_for_dispatch: "Ready for dispatch",
  dispatched: "Dispatched",
  in_transit: "In transit",
  delivered: "Delivered",
  delayed: "Delayed",
  cancelled: "Cancelled",
};
export const shipmentTone = (s: string): Tone =>
  s === "delivered" ? "success" : s === "delayed" ? "danger" : s === "cancelled" ? "muted" : s === "pending" || s === "preparing" ? "action" : "info";
export const shippingMethodLabels: Record<string, string> = { air: "Air freight", sea: "Sea freight", road: "Road", courier: "Courier" };

export const batchStatusLabels: Record<string, string> = { quarantine: "Quarantine", released: "Released", blocked: "Blocked", depleted: "Depleted" };
export const batchTone = (s: string): Tone => (s === "released" ? "success" : s === "blocked" ? "danger" : s === "quarantine" ? "action" : "muted");
export const qualityLabels: Record<string, string> = { pending: "Quality pending", approved: "Quality approved", rejected: "Quality rejected" };
export const movementLabels: Record<string, string> = {
  receipt: "Receipt",
  transfer: "Transfer",
  adjustment: "Adjustment",
  reservation: "Reservation",
  reservation_release: "Reservation released",
  dispatch: "Dispatch",
};
export const adjustmentReasonLabels: Record<string, string> = {
  count_correction: "Count correction",
  damaged: "Damaged",
  expired_write_off: "Expired write-off",
  quality_rejection: "Quality rejection",
  sample: "Sample",
  other: "Other",
};
export const locationTypeLabels: Record<string, string> = {
  ambient: "Ambient",
  cool: "Cool (8-15 C)",
  cold_chain: "Cold chain (2-8 C)",
  quarantine: "Quarantine",
  dispatch: "Dispatch staging",
};
export const verificationLabels: Record<string, string> = { unverified: "Unverified", pending: "Verification pending", verified: "Verified", suspended: "Suspended" };
export const manufacturerDocLabels: Record<string, string> = {
  manufacturing_licence: "Manufacturing licence",
  gmp_certificate: "GMP certificate",
  product_permission: "Product permission",
  export_licence: "Export licence",
  other: "Other",
};

export const opts = (labels: Record<string, string>) => Object.entries(labels).map(([value, label]) => ({ value, label }));

/** Public website enquiries (backend ENQUIRY_KINDS, ENQUIRY_TYPES, ENQUIRY_STATUSES). */
export const enquiryKindLabels: Record<string, string> = {
  contact: "General contact",
  business: "Business enquiry",
  quote: "Quote request",
};

export const enquiryTypeLabels: Record<string, string> = {
  sourcing: "Product sourcing",
  documentation: "Export documentation",
  partnership: "Partnership or distribution",
  consultation: "Consultation request",
  other: "Other",
};

export const enquiryStatusLabels: Record<string, string> = {
  new: "New",
  pending: "Pending",
  in_progress: "In progress",
  contacted: "Contacted",
  qualified: "Qualified",
  converted: "Converted",
  rejected: "Rejected",
  closed: "Closed",
};

export function enquiryTone(status: string): Tone {
  if (status === "new" || status === "pending") return "action";
  if (status === "converted") return "success";
  if (status === "rejected") return "danger";
  if (status === "closed") return "muted";
  return "info";
}

export const enquiryPriorityLabels: Record<string, string> = {
  low: "Low",
  medium: "Medium",
  high: "High",
  urgent: "Urgent",
};

export function enquiryPriorityTone(priority: string): Tone {
  if (priority === "urgent") return "danger";
  if (priority === "high") return "action";
  if (priority === "medium") return "info";
  return "muted";
}

export const enquiryEventLabels: Record<string, string> = {
  received: "Received from the website",
  created: "Created in back office",
  edited: "Details edited",
  status_changed: "Status changed",
  priority_changed: "Priority changed",
  assigned: "Assignment changed",
  note_added: "Internal note added",
  archived: "Archived",
  restored: "Restored",
  deleted: "Deleted",
  attachment_uploaded: "Attachment uploaded",
  communication_logged: "Communication logged",
  undeleted: "Restored after deletion",
};

export const enquiryChannelLabels: Record<string, string> = {
  email: "Email", phone: "Phone call", meeting: "Meeting", video_call: "Video call", messaging: "Messaging", other: "Other",
};

export const enquiryDirectionLabels: Record<string, string> = { outbound: "We contacted them", inbound: "They contacted us" };

export const enquiryAttachmentLabels: Record<string, string> = {
  enquiry_attachment: "Enquiry attachment",
  product_list: "Product list",
  specification: "Product specification",
  other: "Other",
};

export const enquiryNotificationLabels: Record<string, string> = {
  pending: "Being sent",
  sent: "Staff notified",
  partial: "Notification partly failed",
  failed: "Notification failed",
  not_applicable: "Manual entry (no website alert)",
};

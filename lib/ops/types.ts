/** Shapes returned by the order, payment, shipment and inventory endpoints. Money is a decimal string. */

import type { BuyerSnapshot, ProductSnapshot, RfqDocument } from "@/lib/rfq/types";

export type Paged<T> = { items: T[]; total: number; page: number; page_size: number; pages?: number; status_counts?: Record<string, number> };

export type PaymentSummary = {
  total: string; verified: string; pending: string; outstanding: string; unreported: string;
  status: "paid" | "partially_paid" | "unpaid"; prepayment_required: string | null; prepayment_met: boolean;
  /** The order's contractual payment schedule, copied from the accepted quotation (default 70/30). Null for a legacy
   *  order, where finance set the amount required before dispatch. Only verified payments count. */
  schedule?: PaymentSchedule | null;
};

export type PaymentSchedule = {
  policy: string; terms: string; basis: "percent" | "fixed";
  advance_description: string | null; balance_description: string | null;
  /** Null for a fixed-amount split. */
  advance_percent: number | null; advance_amount: string; advance_due: string; advance_outstanding: string; advance_met: boolean;
  balance_percent: number | null; balance_amount: string; balance_due: string; balance_outstanding: string;
  balance_status: "not_yet_due" | "due" | "paid";
};

export type Allocation = { batch_number: string; expiry_date: string; quantity: number; batch_id?: string; location_id?: string };

export type Order = {
  id: string; reference: string; status: string; currency: string; buyer: BuyerSnapshot;
  quotation: { id: string; reference: string | null; revision: number | null }; buyer_po_reference: string | null;
  lines: { product_id: string; product: ProductSnapshot; quantity: number; unit: string; packaging: string; unit_price: string; line_total: string; allocations: Allocation[] }[];
  charges: { label: string; amount: string }[]; subtotal: string; charges_total: string; total: string;
  payment_terms: string | null; incoterm: string | null; incoterm_place: string | null; delivery_estimate: string | null;
  destination_country: string; delivery_location: string | null;
  approvals: Record<string, { at: string; by?: string | null; note?: string | null } | null>;
  payments: PaymentSummary;
  shipments: { id: string; reference: string; status: string; eta: string | null }[];
  history: { status: string; step: string | null; at: string; note: string | null; actor?: string | null }[];
  created_at: string; updated_at: string;
  // staff only
  version?: number; created_by?: string | null; allowed_actions?: string[]; you_approved_a_step?: boolean;
  /** Phase 8: every reason the compliance or final approval, or dispatch, is blocked. */
  compliance_blocks?: string[];
  payment_records?: Payment[]; audit?: { action: string; actor: string | null; at: string }[];
};

export type OrderRow = { id: string; reference: string; status: string; currency: string; total: string; created_at: string; updated_at: string;
  buyer?: string; waiting_for?: string | null; payment_status?: string; line_count?: number; quotation_reference?: string | null; destination_country?: string };

export type Payment = {
  id: string; reference: string; order: { id: string; reference: string | null; status?: string; total?: string }; amount: string; currency: string; payment_date: string;
  method: string; transaction_reference: string; status: string; source: "buyer" | "staff"; note: string | null; verified_at: string | null;
  received_on: string | null; rejection_reason: string | null; documents: RfqDocument[]; created_at: string;
  recorded_by?: string | null; verification?: { by: string | null; bank_reference: string; note: string | null } | null; rejected_by?: string | null;
  buyer?: string | null; can_verify?: boolean;
  /** P4 four-eyes: whether this person may mark it as not received, and why they may not review it (e.g. they recorded it). */
  can_reject?: boolean; review_blocked?: string | null;
  /** Voided while awaiting verification (status "cancelled"); the record itself is kept. */
  voided_at?: string | null; void_reason?: string | null; voided_by?: string | null; rejected_at?: string | null; updated_at?: string;
  // payment detail only
  can_void?: boolean; void_blocked?: string | null;
  /** P5-D: other pending or verified payments quoting the same transaction reference (a warning for the verifier). */
  duplicate_warnings?: { kind: "same_transaction_reference"; payment_id: string; payment: string; status: string; order: string | null; same_order: boolean; transaction_reference: string }[];
  /** P6: `refund_status` marks an entry that records a refund step (the payment itself stays verified). */
  history?: { status: string; note: string | null; actor: string | null; at: string; refund_status?: string | null }[];
  /** P6: refunds against this verified payment; what can still be refunded; what has been paid back. */
  refunds?: Refund[];
  refund_eligible?: string;
  refunded?: string;
  can_refund?: boolean;
  order_payments?: PaymentSummary;
  /** How this payment counts against the order's payment schedule ("if_verified": as it would once verified). */
  schedule_position?: { basis: "verified" | "if_verified" | "not_counted"; advance_portion: string; balance_portion: string } | null;
  audit?: { action: string; actor: string | null; at: string; reason: string | null }[];
};

/** P6: a refund of a verified payment (four eyes: requested, then approved or rejected by someone else, then paid). */
export type Refund = {
  id: string; reference: string; order_id: string; payment_id: string; payment_reference: string;
  amount: string; currency: string; reason: string;
  status: "requested" | "approved" | "rejected" | "cancelled" | "paid";
  requested_by: string | null; requested_by_id: string; requested_at: string;
  decided_by: string | null; decided_at: string | null; decision_note: string | null; version: number;
  paid: { by: string | null; at: string; bank_reference: string; paid_on: string; note: string | null } | null;
  history: { status: string; note: string | null; actor: string | null; at: string }[];
};

export type Shipment = {
  id: string; reference: string; status: string; order: { id: string; reference: string | null }; destination: { country: string; location: string | null };
  shipping_method: string | null; carrier: string | null; tracking_reference: string | null; dispatch_date: string | null; eta: string | null;
  delivered_at: string | null; delay_reason: string | null;
  lines: { product: ProductSnapshot; batch_number: string; expiry_date: string | null; quantity: number; unit: string }[];
  events: { status: string; at: string; note: string | null; location: string | null; actor?: string | null }[];
  documents: RfqDocument[]; created_at: string; updated_at: string;
  version?: number; next_statuses?: string[]; can_edit?: boolean; payment?: PaymentSummary | null; missing_documents?: string[];
  buyer?: string | null;
};

export type BatchRow = {
  id: string; batch_number: string; product: { id: string; name: string | null; strength: string | null }; manufacturing_date: string; expiry_date: string;
  unit: string; status: string; quality_status: string | null; managed: boolean; received_quantity: number | null; on_hand: number | null;
  reserved: number | null; available: number; dispatched: number | null; expired: boolean; days_to_expiry: number; country_restrictions: string[]; is_demo: boolean;
};

export type Movement = {
  id: string; seq: number; type: string; quantity: number; delta_on_hand: number; delta_reserved: number;
  balance_after: { on_hand: number; reserved: number; available: number }; location: string | null; to_location: string | null;
  reason: string | null; note: string | null; reference: { type: string | null; id: string | null; label: string | null } | null;
  actor: string | null; created_at: string; batch?: { id: string; batch_number: string | null; unit: string | null }; product?: { name: string | null; strength: string | null };
};

export type BatchDetail = BatchRow & {
  manufacturer: { id: string; name: string } | null; storage_conditions: string; packaging: string; quality_note: string | null;
  supplier_reference: string | null; received_at: string | null; ledger_seq: number | null;
  stock: { location_id: string; location: string | null; location_type: string | null; on_hand: number; reserved: number; available: number }[];
  reservations: { id: string; quantity: number; purpose: string; reference: string | null; order: { id: string; reference: string | null } | null; location: string | null; created_at: string }[];
  movements: Movement[]; events: { action: string; actor: string | null; at: string; note: string | null }[];
  discrepancies: string[][]; allowed_actions: string[];
};

export type Warehouse = {
  id: string; code: string; name: string; country: string; address: string | null; licence_reference: string | null; status: string; is_demo: boolean;
  locations: { id: string; code: string; type: string; description: string | null; temperature_range: string | null; status: string; on_hand: number; reserved: number }[];
};

export type EnquiryStatus = "new" | "pending" | "in_progress" | "contacted" | "qualified" | "converted" | "rejected" | "closed";
export type EnquiryPriority = "low" | "medium" | "high" | "urgent";

/** A website or staff-created enquiry in the admin list (GET /api/admin/enquiries). */
export type EnquirySummary = {
  id: string;
  reference: string;
  kind: "contact" | "business" | "quote";
  status: EnquiryStatus;
  priority: EnquiryPriority;
  name: string;
  contact_person: string | null;
  email: string;
  phone: string | null;
  company: string | null;
  country: string | null;
  enquiry_type: string | null;
  subject: string | null;
  assigned_to: { id: string; name: string } | null;
  archived: boolean;
  /** Set only on soft-deleted enquiries (listed with archived=deleted). */
  deleted_at: string | null;
  delete_reason: string | null;
  notification_status: "pending" | "sent" | "partial" | "failed" | "not_applicable";
  created_at: string;
  updated_at: string;
};

export type EnquiryListResponse = Paged<EnquirySummary> & {
  summary: {
    total: number;
    active: number;
    archived: number;
    /** Soft-deleted enquiries; null when the viewer may not restore them. */
    deleted: number | null;
  } & Record<EnquiryStatus, number>;
  countries: string[];
};

/** One enquiry with staff-only detail (GET /api/admin/enquiries/{id}). */
export type EnquiryDetail = EnquirySummary & {
  city: string | null;
  address: string | null;
  source_page: string | null;
  product_interests: string[];
  quantity: string | null;
  message: string;
  follow_up_date: string | null;
  attachments: RfqDocument[];
  notes: { text: string; by: string | null; at: string }[];
  notes_hidden: boolean;
  /** Calls, emails and meetings with the enquirer (hidden with the notes). */
  communications: { channel: string; direction: "outbound" | "inbound"; summary: string; occurred_on: string; by: string | null; at: string }[];
  history: { event: string; detail: string | null; by: string | null; at: string }[];
  notification: { status: EnquirySummary["notification_status"]; in_app: number; emails_sent: number; emails_failed: number; error: string | null; at: string | null };
  archived_at: string | null;
  archived_by: { id: string; name: string } | null;
  archive_reason: string | null;
  restored_at: string | null;
  restored_by: { id: string; name: string } | null;
  restore_reason: string | null;
  created_by: { id: string; name: string } | null;
  updated_by: { id: string; name: string } | null;
  allowed_transitions: EnquiryStatus[];
  version: number;
};

export type EnquiryPermissionsMatrix = {
  permissions: { key: string; label: string }[];
  actor_permissions: string[];
  roles: { role: string; permissions: string[]; locked: string[] }[];
};

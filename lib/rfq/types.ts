/** Shapes returned by the RFQ and quotation endpoints (backend/app/rfqs.py, backend/app/quotations.py). Money is always a decimal string. */

export type RfqStatus = "submitted" | "under_review" | "info_requested" | "approved" | "rejected" | "quoted" | "closed" | "cancelled";
export type QuotationStatus = "draft" | "pending_approval" | "sent" | "viewed" | "negotiation" | "accepted" | "rejected" | "expired" | "withdrawn";
export type ResponseStatus =
  | "awaiting_review"
  | "under_review"
  | "information_requested"
  | "preparing_quotation"
  | "rejected"
  | "cancelled"
  | `quotation_${QuotationStatus}`;

export type ProductSnapshot = { slug?: string | null; name: string; generic_name: string; strength: string; dosage_form: string };

export type RfqFormProduct = {
  id: string;
  slug: string;
  name: string;
  generic_name: string;
  strength: string;
  dosage_form: string;
  packaging_options: string[];
  default_unit: string;
  batches_available: boolean;
};

export type RfqFormOptions = {
  destination: string;
  your_market: string | null;
  markets: string[];
  units: string[];
  incoterms: string[];
  document_types: string[];
  can_submit: boolean;
  products: RfqFormProduct[];
};

export type RfqDocument = { id: string; filename: string; document_type: string; content_type: string; size: number; uploaded_at: string };
export type Message = { side: "buyer" | "staff"; body: string; at: string; author?: string | null };
export type RfqItem = { product_id: string; product: ProductSnapshot; quantity: number; unit: string; packaging: string; notes: string | null };

export type BuyerRfqSummary = {
  id: string;
  reference: string;
  status: RfqStatus;
  response_status: ResponseStatus;
  submitted_at: string | null;
  updated_at: string;
  destination_country: string;
  item_count: number;
  items: { name: string; strength: string; quantity: number; unit: string }[];
  quotation: { id: string; reference: string; status: QuotationStatus } | null;
};

export type BuyerRfqList = {
  items: BuyerRfqSummary[];
  total: number;
  page: number;
  page_size: number;
  pages: number;
  status_counts: Partial<Record<RfqStatus, number>>;
  can_submit: boolean;
};

export type BuyerRfqDetail = Omit<BuyerRfqSummary, "items"> & {
  buyer_reference: string | null;
  delivery_location: string;
  required_by: string | null;
  preferred_incoterm: string | null;
  delivery_requirements: string | null;
  items: RfqItem[];
  documents: RfqDocument[];
  messages: Message[];
  history: { status: RfqStatus; note: string | null; at: string }[];
  allowed_actions: ("respond" | "cancel")[];
};

export type QuotationLine = {
  product_id: string;
  product: ProductSnapshot;
  quantity: number;
  unit: string;
  packaging: string;
  unit_price: string | null;
  line_total: string | null;
  batch_number: string | null;
  batch_id?: string | null;
  notes: string | null;
};

/** Structured payment terms: an advance verified before dispatch and a balance after delivery. Percentages are null for a fixed split. */
export type PaymentPlan = {
  policy: "standard_70_30" | "custom";
  basis: "percent" | "fixed";
  currency: string;
  advance_percent: number | null;
  balance_percent: number | null;
  advance_amount: string;
  balance_amount: string;
  advance_due: "before_dispatch";
  balance_due: "after_delivery";
  advance_description: string | null;
  balance_description: string | null;
  terms: string;
};

export type QuotationContent = {
  lines: QuotationLine[];
  charges: { label: string; amount: string }[];
  subtotal: string;
  charges_total: string;
  total: string;
  incoterm: string | null;
  incoterm_place: string | null;
  /** Generated from payment_plan (P5-A); free text only on quotations sent before P5. */
  payment_terms: string | null;
  /** Structured payment terms (P5-A); null on quotations prepared before P5. */
  payment_plan: PaymentPlan | null;
  delivery_estimate: string | null;
  validity_days: number;
  terms: string;
  notes: string | null;
};

export type BuyerSnapshot = {
  legal_name: string;
  country: string;
  address: string;
  registration_number: string;
  tax_id: string | null;
  contact_name: string | null;
  contact_email: string | null;
};

export type BuyerResponse = { decision: "accepted" | "rejected"; note: string | null; purchase_order_reference: string | null; at: string } | null;

export type BuyerQuotation = {
  id: string;
  reference: string;
  revision: number;
  status: QuotationStatus;
  revision_in_progress: boolean;
  currency: string;
  issuer: { name: string };
  buyer: BuyerSnapshot;
  content: QuotationContent;
  sent_at: string;
  valid_until: string;
  rfq: { id: string; reference: string | null; buyer_reference: string | null };
  messages: Message[];
  buyer_response: BuyerResponse;
  /** When the quotation was withdrawn (the buyer can no longer accept it). */
  withdrawn_at?: string | null;
  history: { status: QuotationStatus; revision: number | null; at: string }[];
  allowed_actions: ("accept" | "reject" | "negotiate")[];
};

export type BuyerQuotationSummary = {
  id: string;
  reference: string;
  revision: number;
  rfq_reference: string | null;
  status: QuotationStatus;
  currency: string;
  total: string;
  line_count: number;
  sent_at: string;
  valid_until: string;
};

export type BuyerQuotationList = { items: BuyerQuotationSummary[]; total: number; page: number; page_size: number; pages: number };

// ---------------------------------------------------------------- staff

export type InventoryCheck = {
  product_id: string;
  name: string;
  strength: string;
  requested: number;
  unit: string;
  product_active: boolean;
  eligible_for_destination: boolean;
  eligible_countries: string[];
  inventory: {
    available_same_unit: number;
    sufficient: boolean | null;
    batches: { id: string; batch_number: string; expiry_date: string; quantity_available: number; unit: string; packaging: string }[];
  };
};

export type RfqChecks = {
  buyer: { verification_status: string | null; approved: boolean };
  country: { destination: string; buyer_country: string | null; destination_is_export_market: boolean; matches_buyer_country: boolean };
  items: InventoryCheck[];
  all_products_eligible: boolean;
  all_in_stock: boolean;
};

export type AdminRfqAction = "note" | "assign" | "start_review" | "approve" | "request_info" | "reject" | "create_quotation";

export type AdminRfqDetail = {
  id: string;
  reference: string;
  status: RfqStatus;
  outcome: string | null;
  buyer: {
    id: string;
    legal_name: string;
    country: string;
    verification_status: string;
    registration_number?: string;
    tax_id?: string | null;
    address?: string;
    business_category?: string;
    importer_licence?: { number: string; issuing_authority: string | null; expiry_date: string | null } | null;
    approved_at?: string | null;
    requested_by?: { full_name: string; email: string; phone: string | null } | null;
    rfq_count?: number;
  } | null;
  buyer_reference: string | null;
  destination_country: string;
  delivery_location: string;
  required_by: string | null;
  preferred_incoterm: string | null;
  delivery_requirements: string | null;
  items: RfqItem[];
  documents: RfqDocument[];
  checks: RfqChecks;
  assigned_to: { id: string; full_name: string | null } | null;
  assigned_at: string | null;
  messages: Message[];
  internal_notes: { author: string | null; body: string; at: string }[];
  history: { status: RfqStatus; note: string | null; at: string; actor: string | null }[];
  quotation: { id: string; reference: string; status: QuotationStatus; revision: number } | null;
  submitted_at: string | null;
  updated_at: string;
  allowed_actions: AdminRfqAction[];
  assignable_staff: { id: string; full_name: string; role: string }[];
};

export type AdminRfqRow = {
  id: string;
  reference: string;
  status: RfqStatus;
  buyer: { id: string; legal_name: string; country: string | null };
  destination_country: string;
  item_count: number;
  items: string[];
  assigned_to: string | null;
  quotation: { id: string; reference: string; status: QuotationStatus } | null;
  submitted_at: string | null;
  updated_at: string;
};

export type AdminRfqList = {
  items: AdminRfqRow[];
  total: number;
  page: number;
  page_size: number;
  status_counts: Partial<Record<RfqStatus, number>>;
  unassigned_open: number;
  assigned_to_me: number;
};

export type AdminQuotationAction = "edit" | "submit" | "revise" | "message" | "approve" | "return" | "withdraw";

export type BatchOption = { id: string; batch_number: string; expiry_date: string; quantity_available: number; unit: string };

export type AdminQuotation = {
  id: string;
  reference: string;
  rfq: { id: string; reference: string | null; destination_country: string | null };
  rfq_status: RfqStatus | null;
  organization_id: string;
  status: QuotationStatus;
  buyer_status: QuotationStatus | null;
  revision: number;
  version: number;
  currency: string;
  content: QuotationContent;
  buyer: BuyerSnapshot;
  published: { revision: number; sent_at: string; valid_until: string; content: QuotationContent } | null;
  valid_until: string | null;
  sent_at: string | null;
  viewed_at: string | null;
  prepared_by: string | null;
  submitted_by: string | null;
  submitted_at: string | null;
  approved_by: string | null;
  approved_at: string | null;
  approval_note: string | null;
  /** Set when staff withdrew the quotation (final; the reason is internal). */
  withdrawal?: { by: string | null; at: string; reason: string; revision: number } | null;
  messages: Message[];
  buyer_response: BuyerResponse;
  history: { status: QuotationStatus; note: string | null; revision: number | null; at: string; actor: string | null }[];
  problems: Record<string, string>;
  allowed_actions: AdminQuotationAction[];
  approval_blocked_reason: string | null;
  /** Phase 8: every reason approving this quotation is blocked by compliance checks. */
  compliance_blocks?: string[];
  batch_options?: Record<string, BatchOption[]>;
  requested?: { product_id: string; quantity: number; unit: string; packaging: string }[];
  created_at: string;
  updated_at: string;
};

export type AdminQuotationRow = {
  id: string;
  reference: string;
  rfq_reference: string | null;
  buyer: string;
  status: QuotationStatus;
  revision: number;
  currency: string;
  total: string;
  valid_until: string | null;
  prepared_by: string | null;
  updated_at: string;
};

export type AdminQuotationList = {
  items: AdminQuotationRow[];
  total: number;
  page: number;
  page_size: number;
  status_counts: Partial<Record<QuotationStatus, number>>;
};

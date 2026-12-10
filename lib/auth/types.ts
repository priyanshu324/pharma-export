/** Shapes returned by the FastAPI backend (backend/app). */

export type VerificationStatus = "pending" | "info_requested" | "approved" | "rejected" | "suspended";

export type Role =
  | "buyer"
  | "buyer_admin"
  | "sales_admin"
  | "compliance_admin"
  | "inventory_admin"
  | "finance_admin"
  | "operations_admin"
  | "super_admin";

export type Me = {
  user: {
    id: string;
    full_name: string;
    email: string;
    role: Role;
    is_staff: boolean;
    email_verified: boolean;
    permissions: string[];
    /** Admin panel: module -> allowed actions (from the backend matrix; empty for buyers). */
    capabilities?: Record<string, string[]>;
  };
  organization: {
    id: string;
    legal_name: string;
    verification_status: VerificationStatus;
    /** Message from the compliance team (information requests, rejection, suspension). */
    message: string | null;
  } | null;
  catalogue_access: boolean;
  session: { expires_at: string; idle_expires_at: string };
  /** Two-step sign-in (staff). Present on /api/auth/me and sign-in responses. */
  mfa?: MfaSummary | null;
};

export type MfaSummary = {
  available: boolean;
  enabled: boolean;
  required: boolean;
  /** Staff who must set it up before using the back office. */
  setup_required: boolean;
  recovery_codes_left: number;
  enabled_at: string | null;
};

export type Address = {
  line1: string;
  line2?: string | null;
  city: string;
  region?: string | null;
  postal_code?: string | null;
};

export type ImporterLicence = { number: string; issuing_authority: string | null; expiry_date: string | null } | null;

export type DocumentInfo = {
  id: string;
  filename: string;
  document_type: string;
  content_type: string;
  size: number;
  uploaded_at: string;
};

export type HistoryEntry = { status: VerificationStatus; note: string | null; at: string; actor?: string | null };

export type BuyerOrganization = {
  id: string;
  legal_name: string;
  verification_status: VerificationStatus;
  message: string | null;
  country: string;
  country_other: string | null;
  address: Address;
  registration_number: string;
  tax_id: string | null;
  importer_licence: ImporterLicence;
  business_category: string;
  product_interests: string[];
  submitted_at: string | null;
  decided_at: string | null;
  history: HistoryEntry[];
};

export type SessionInfo = {
  id: string;
  created_at: string;
  last_seen_at: string;
  ip: string | null;
  user_agent: string | null;
  current: boolean;
};

export type AdminBuyerRow = {
  id: string;
  legal_name: string;
  country: string;
  business_category: string;
  status: VerificationStatus;
  submitted_at: string | null;
  document_count: number;
  contact: { full_name: string; email: string; email_verified: boolean } | null;
};

export type AdminBuyerList = {
  items: AdminBuyerRow[];
  total: number;
  page: number;
  page_size: number;
  status_counts: Partial<Record<VerificationStatus, number>>;
};

export type AdminUser = {
  id: string;
  full_name: string;
  email: string;
  phone: string | null;
  role: Role;
  status: "active" | "disabled";
  email_verified: boolean;
  last_login_at: string | null;
  created_at: string | null;
};

export type AdminBuyerDetail = {
  organization: {
    id: string;
    legal_name: string;
    country: string;
    country_other: string | null;
    address: Address;
    registration_number: string;
    tax_id: string | null;
    importer_licence: ImporterLicence;
    business_category: string;
    product_interests: string[];
    status: VerificationStatus;
    note: string | null;
    submitted_at: string | null;
    decided_at: string | null;
    decided_by: string | null;
    history: HistoryEntry[];
    created_at: string;
  };
  users: AdminUser[];
  /** `null` when the viewer may not see buyer documents. */
  documents: DocumentInfo[] | null;
  allowed_actions: ("approve" | "reject" | "request_info" | "suspend" | "reinstate")[];
};

export type AuditEntry = {
  id: string;
  action: string;
  actor: { name: string | null; role: string } | null;
  target: { type: string; id: string | null } | null;
  ip: string | null;
  metadata: Record<string, unknown>;
  created_at: string;
};

export type ApiErrorBody = { error: { code: string; message: string; fields?: Record<string, string>; reasons?: string[] } };

// ---------------------------------------------------------------- Phase 4: private buyer portal

export type PortalProduct = {
  id: string;
  slug: string;
  name: string;
  generic_name: string;
  strength: string;
  dosage_form: string;
  category: "general" | "specialized";
  therapeutic_category: string;
  /** `null` when the manufacturer is disclosed on request only. */
  manufacturer: { id: string; name: string; country: string } | null;
  eligible_countries: string[];
  /** `null` for staff viewers. */
  eligible_for_you: boolean | null;
  batches_available: boolean;
  is_demo: boolean;
};

export type PortalBatchSummary = {
  id: string;
  batch_number: string;
  manufacturing_date: string;
  expiry_date: string;
  quantity_available: number;
  unit: string;
};

export type PortalProductDetail = PortalProduct & {
  description: string;
  packaging: string;
  storage: string;
  documentation: string[];
  batch_access: "granted" | "not_eligible";
  batches: PortalBatchSummary[];
};

export type PortalBatchDetail = PortalBatchSummary & {
  shelf_life_remaining_days: number;
  storage_conditions: string;
  packaging: string;
  documents: { type: string; availability: "available" | "on_request" | "pending" }[];
  is_demo: boolean;
  product: { id: string; name: string; generic_name: string; strength: string; dosage_form: string };
  checked_at: string;
};

export type ProductPage = { items: PortalProduct[]; total: number; page: number; page_size: number; pages: number; your_market: string | null };

export type CatalogueFacets = {
  categories: string[];
  therapeutic_categories: string[];
  dosage_forms: string[];
  strengths: string[];
  manufacturers: { id: string; name: string }[];
  countries: string[];
  your_market: string | null;
};

export type PortalNotification = {
  id: string;
  kind: string;
  level: "info" | "action" | "warning";
  title: string;
  body: string;
  link: string | null;
  read: boolean;
  created_at: string;
};

export type Dashboard = {
  organization: { legal_name: string; market: string | null; verification_status: VerificationStatus; approved_at: string | null };
  counts: {
    pending_rfqs: number;
    open_quotations: number;
    active_orders: number;
    shipments_in_progress: number;
    unread_notifications: number;
    eligible_products: number;
    products_with_batches: number;
  };
  pending_rfqs: { id: string; reference: string; status: string; response_status: string; item_count: number; submitted_at: string | null; updated_at: string }[];
  recent_quotations: { id: string; reference: string; status: string; revision: number; valid_until: string | null; updated_at: string }[];
  active_orders: { id: string; reference: string; status: string; updated_at: string }[];
  shipment_updates: {
    id: string;
    reference: string;
    status: string;
    eta: string | null;
    last_event: { description: string; location: string | null; at: string } | null;
    updated_at: string;
  }[];
  notifications: PortalNotification[];
};

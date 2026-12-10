/**
 * Labels for the controlled vocabularies defined in backend/app/domain.py.
 * Keep the keys identical to the backend; the backend rejects anything else.
 */

import type { Role, VerificationStatus } from "./types";

export const authRoutes = {
  login: "/login",
  register: "/register",
  verifyEmail: "/verify-email",
  forgotPassword: "/forgot-password",
  resetPassword: "/reset-password",
  account: "/account",
  dashboard: "/portal/dashboard",
  catalogue: "/portal/catalogue",
  rfqNew: "/portal/rfq/new",
  rfqs: "/portal/rfqs",
  quotations: "/portal/quotations",
  orders: "/portal/orders",
  shipments: "/portal/shipments",
  payments: "/portal/payments",
  documents: "/portal/documents",
  admin: "/admin",
  adminDashboard: "/admin/dashboard",
  adminOrders: "/admin/orders",
  adminPayments: "/admin/payments",
  adminShipments: "/admin/shipments",
  adminInventory: "/admin/inventory",
  adminProducts: "/admin/products",
  adminManufacturers: "/admin/manufacturers",
  adminWarehouses: "/admin/warehouses",
  adminBuyers: "/admin/buyers",
  adminRfqs: "/admin/rfqs",
  adminQuotations: "/admin/quotations",
  adminCompliance: "/admin/compliance",
  adminEligibility: "/admin/compliance/eligibility",
  adminDocuments: "/admin/documents",
  adminStaff: "/admin/staff",
  adminStaffInvitations: "/admin/staff/invitations",
  adminStaffPrivileged: "/admin/staff/privileged",
  adminStaffAccessReview: "/admin/staff/access-review",
  adminAuditLogs: "/admin/audit-logs",
  acceptInvitation: "/accept-invitation",
  adminEnquiries: "/admin/enquiries",
  adminEnquiriesNew: "/admin/enquiries/new",
  adminEnquiriesPermissions: "/admin/enquiries/permissions",
} as const;

export const countries = [
  { value: "Nepal", label: "Nepal" },
  { value: "Kenya", label: "Kenya" },
  { value: "Other", label: "Another country" },
] as const;

export const businessCategories: Record<string, string> = {
  importer_distributor: "Pharmaceutical importer / distributor",
  wholesaler: "Wholesaler",
  hospital_institution: "Hospital or healthcare institution",
  pharmacy_chain: "Pharmacy chain",
  government_ngo_procurement: "Government or NGO procurement",
  other: "Other",
};

export const productInterests: Record<string, string> = {
  general_pharmaceuticals: "General pharmaceuticals",
  specialized_pharmaceuticals: "Specialized pharmaceuticals",
  analgesics_antipyretics: "Analgesics & antipyretics",
  anti_infectives: "Anti-infectives",
  antidiabetics: "Antidiabetics",
  cardiovascular: "Cardiovascular",
  gastrointestinal: "Gastrointestinal",
  respiratory_allergy: "Respiratory & allergy",
};

export const verificationDocumentTypes: Record<string, string> = {
  company_registration: "Company registration certificate",
  tax_registration: "Tax registration certificate",
  importer_licence: "Importer / drug import licence",
  other: "Other supporting document",
};

export const statusLabels: Record<VerificationStatus, string> = {
  pending: "Pending review",
  info_requested: "Information requested",
  approved: "Approved",
  rejected: "Not approved",
  suspended: "Suspended",
};

export const roleLabels: Record<Role, string> = {
  buyer: "Registered buyer",
  buyer_admin: "Buyer administrator",
  sales_admin: "Sales administrator",
  compliance_admin: "Compliance administrator",
  inventory_admin: "Inventory administrator",
  finance_admin: "Finance administrator",
  operations_admin: "Operations administrator",
  super_admin: "Super administrator",
};

/** Upload rules mirrored from the backend (backend/app/config.py). */
export const uploadRules = {
  maxBytes: 10 * 1024 * 1024,
  maxFiles: 6,
  accept: "application/pdf,image/png,image/jpeg,.pdf,.png,.jpg,.jpeg",
  types: ["application/pdf", "image/png", "image/jpeg"],
};

export const PASSWORD_MIN = 12;

/** Only same-site paths are allowed as post-login destinations (prevents open redirects). */
export function safeNextPath(value: string | null | undefined, fallback: string = authRoutes.account): string {
  if (!value || !value.startsWith("/") || value.startsWith("//") || value.startsWith("/\\")) return fallback;
  return value;
}

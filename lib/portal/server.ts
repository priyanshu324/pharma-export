/**
 * Server-side gate for the private buyer portal (Server Components only).
 * The backend decides access; this only translates its answer for the page.
 */

import { can, type AdminModule } from "@/lib/auth/capabilities";
import { authRoutes } from "@/lib/auth/options";
import { BackendError, backendGet, requireUser } from "@/lib/auth/server";
import type { Me } from "@/lib/auth/types";

export type PortalGate = { me: Me; denied: string | null };

export async function requirePortal(next: string): Promise<PortalGate> {
  const me = await requireUser({ next });
  try {
    await backendGet("/api/catalogue/access");
    return { me, denied: null };
  } catch (error) {
    if (error instanceof BackendError && error.status === 403) return { me, denied: error.message };
    throw error;
  }
}

/** Portal GET that turns "not found / not available" into null so pages can call notFound(). */
export async function portalGet<T>(path: string): Promise<T | null> {
  try {
    return await backendGet<T>(path);
  } catch (error) {
    if (error instanceof BackendError && error.status === 404) return null;
    throw error;
  }
}

export type Tab = { label: string; href: string; current?: boolean };

export function portalTabs(me: Me, current: "dashboard" | "catalogue" | "rfqs" | "quotations" | "orders" | "shipments" | "payments" | "documents" | "account" | "admin"): Tab[] {
  const tabs: (Tab & { key: string })[] = me.user.is_staff
    ? [
        { key: "admin", label: "Admin", href: authRoutes.admin },
        { key: "catalogue", label: "Private catalogue", href: authRoutes.catalogue },
        { key: "account", label: "Account", href: authRoutes.account },
      ]
    : [
        { key: "dashboard", label: "Dashboard", href: authRoutes.dashboard },
        { key: "catalogue", label: "Private catalogue", href: authRoutes.catalogue },
        ...(me.catalogue_access
          ? [
              { key: "rfqs", label: "My RFQs", href: authRoutes.rfqs },
              { key: "quotations", label: "Quotations", href: authRoutes.quotations },
              { key: "orders", label: "Orders", href: authRoutes.orders },
              { key: "shipments", label: "Shipments", href: authRoutes.shipments },
              { key: "payments", label: "Payments", href: authRoutes.payments },
              { key: "documents", label: "Documents", href: authRoutes.documents },
            ]
          : []),
        { key: "account", label: "Account", href: authRoutes.account },
      ];
  return tabs.map(({ key, ...tab }) => ({ ...tab, current: key === current }));
}

/** Admin-area tabs, shown only for sections the staff member's role can open (the server checks again). */
export type AdminSection =
  | "overview" | "enquiries" | "staff" | "audit" | "rfqs" | "quotations" | "buyers" | "orders" | "payments" | "shipments" | "inventory" | "products" | "manufacturers" | "warehouses" | "compliance" | "documents";

/** Tabs in display order, each shown when the staff member may view that module (backend capabilities). */
const ADMIN_TABS: { key: AdminSection; module: AdminModule; label: string; href: string }[] = [
  { key: "enquiries", module: "enquiries", label: "Enquiries", href: authRoutes.adminEnquiries },
  { key: "rfqs", module: "rfqs", label: "RFQs", href: authRoutes.adminRfqs },
  { key: "quotations", module: "quotations", label: "Quotations", href: authRoutes.adminQuotations },
  { key: "orders", module: "orders", label: "Orders", href: authRoutes.adminOrders },
  { key: "payments", module: "payments", label: "Payments", href: authRoutes.adminPayments },
  { key: "shipments", module: "shipments", label: "Shipments", href: authRoutes.adminShipments },
  { key: "inventory", module: "inventory", label: "Inventory", href: authRoutes.adminInventory },
  { key: "warehouses", module: "warehouses", label: "Warehouses", href: authRoutes.adminWarehouses },
  { key: "products", module: "products", label: "Products", href: authRoutes.adminProducts },
  { key: "manufacturers", module: "manufacturers", label: "Manufacturers", href: authRoutes.adminManufacturers },
  { key: "compliance", module: "compliance", label: "Compliance", href: authRoutes.adminCompliance },
  { key: "documents", module: "documents", label: "Documents", href: authRoutes.adminDocuments },
  { key: "buyers", module: "buyers", label: "Buyer verification", href: authRoutes.adminBuyers },
  { key: "staff", module: "staff", label: "Staff", href: authRoutes.adminStaff },
  { key: "audit", module: "audit", label: "Audit log", href: authRoutes.adminAuditLogs },
];

export function adminTabs(me: Me, current: AdminSection): Tab[] {
  const tabs: (Tab & { key: string })[] = [
    { key: "overview", label: "Dashboard", href: authRoutes.adminDashboard },
    ...ADMIN_TABS.filter((t) => can(me, t.module, "view")).map(({ key, label, href }) => ({ key, label, href })),
    { key: "account", label: "My account", href: authRoutes.account },
  ];
  return tabs.map(({ key, ...tab }) => ({ ...tab, current: key === current }));
}

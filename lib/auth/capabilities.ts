/**
 * Module/action capabilities for the admin panel, as reported by the backend on /api/auth/me
 * (backend/app/security/capabilities.py is the source). Used only to decide what to show:
 * every API call is authorised again by the backend, which answers 403 when it is not allowed.
 */

import type { Me } from "./types";

export type AdminModule =
  | "dashboard" | "enquiries" | "buyers" | "rfqs" | "quotations" | "orders" | "payments" | "shipments" | "inventory"
  | "products" | "manufacturers" | "warehouses" | "compliance" | "eligibility" | "documents" | "staff" | "audit";

export type AdminAction = "view" | "create" | "edit" | "archive" | "approve" | "export" | "manage";

export function can(me: Me, module: AdminModule, action: AdminAction = "view"): boolean {
  return me.user.capabilities?.[module]?.includes(action) ?? false;
}

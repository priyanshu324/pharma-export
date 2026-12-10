/** Labels for staff management and the audit log. Keys mirror backend/app/domain.py and backend/app/audit.py. */

import type { Tone } from "@/lib/rfq/labels";

export const departmentLabels: Record<string, string> = {
  sales: "Sales",
  compliance: "Compliance",
  inventory: "Inventory",
  finance: "Finance",
  operations: "Operations",
  management: "Management",
  other: "Other",
};

export const staffStatusLabels: Record<string, string> = { active: "Active", disabled: "Deactivated", invited: "Invited" };

export function staffStatusTone(status: string): Tone {
  return status === "active" ? "success" : status === "invited" ? "action" : "muted";
}

export const invitationLabels: Record<string, string> = {
  pending: "Invitation pending",
  expired: "Invitation expired",
  accepted: "Accepted",
  revoked: "Invitation revoked",
};

export function invitationTone(status: string | null): Tone {
  if (status === "pending") return "action";
  if (status === "expired" || status === "revoked") return "danger";
  return "muted";
}

export const moduleLabels: Record<string, string> = {
  authentication: "Authentication",
  staff: "Staff",
  buyers: "Buyers",
  enquiries: "Enquiries",
  products_inventory: "Products and inventory",
  commercial: "Commercial operations",
  compliance: "Compliance",
  documents: "Documents",
  audit: "Audit log",
  other: "Other",
};

export const outcomeLabels: Record<string, string> = { success: "Success", failure: "Failure", denied: "Denied" };

export function outcomeTone(outcome: string): Tone {
  return outcome === "success" ? "success" : outcome === "denied" ? "action" : "danger";
}

/** "staff.role_changed" -> "Staff: role changed". */
export function actionLabel(action: string): string {
  const [prefix, ...rest] = action.split(".");
  const what = rest.join(".").replace(/[._]/g, " ");
  const subject = prefix.replace(/_/g, " ");
  return `${subject.charAt(0).toUpperCase()}${subject.slice(1)}: ${what}`;
}

/** "rfqs:manage" -> "RFQs: manage". */
export function permissionLabel(permission: string): string {
  const [area, ...rest] = permission.split(":");
  const nice = area.replace(/_/g, " ").replace(/^rfqs$/, "RFQs");
  return `${nice.charAt(0).toUpperCase()}${nice.slice(1)}: ${rest.join(" ").replace(/_/g, " ")}`;
}

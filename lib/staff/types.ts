/** Staff accounts and audit events as the staff APIs return them (backend/app/routers/admin_staff.py, admin_audit.py). */

import type { Role } from "@/lib/auth/types";

export type InvitationStatus = "pending" | "expired" | "accepted" | "revoked";

export type StaffMember = {
  id: string;
  full_name: string;
  email: string;
  phone: string | null;
  department: string | null;
  role: Role;
  status: "active" | "disabled" | "invited";
  invitation_status: InvitationStatus | null;
  invitation: {
    invited_by: string | null;
    invited_at: string;
    expires_at: string;
    sent_count: number;
    last_sent_at: string | null;
    accepted_at: string | null;
    revoked_at: string | null;
  } | null;
  email_verified: boolean;
  mfa_enabled: boolean;
  last_login_at: string | null;
  created_at: string | null;
  updated_at: string | null;
};

export type StaffProfile = StaffMember & { permissions: string[]; is_self: boolean };

export type StaffActivity = { id: string; action: string; module: string; outcome: AuditOutcome; actor: string | null; by_this_user: boolean; created_at: string };

export type RoleMatrix = { roles: { role: Role; permissions: string[]; grantable: boolean }[]; departments: string[] };

export type AuditOutcome = "success" | "failure" | "denied";

export type AuditEvent = {
  id: string;
  created_at: string;
  action: string;
  module: string;
  outcome: AuditOutcome;
  actor: { id: string | null; name: string | null; role: string | null } | null;
  target: { type: string; id: string | null } | null;
  ip: string | null;
  request_id: string | null;
};

export type AuditEventDetail = AuditEvent & {
  target_label: string | null;
  user_agent: string | null;
  metadata: Record<string, unknown>;
  before: Record<string, unknown> | null;
  after: Record<string, unknown> | null;
  reason: string | null;
  related: { id: string; action: string; created_at: string }[];
};

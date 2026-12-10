import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";

import { Panel } from "@/components/account/PortalHeader";
import { ApiForm } from "@/components/admin/ApiForm";
import { AdminFrame } from "@/components/admin/Kit";
import { PageSkeleton } from "@/components/layout/PageSkeleton";
import { StatusPill } from "@/components/rfq/Display";
import { authRoutes, roleLabels } from "@/lib/auth/options";
import { backendGet, requireUser } from "@/lib/auth/server";
import type { Paged } from "@/lib/ops/types";
import { formatDateTime } from "@/lib/portal/labels";
import { departmentLabels, invitationLabels, invitationTone } from "@/lib/staff/labels";
import type { RoleMatrix, StaffMember } from "@/lib/staff/types";

export const metadata: Metadata = { title: "Staff invitations", robots: { index: false, follow: false } };

export default function StaffInvitationsPage() {
  return (
    <Suspense fallback={<PageSkeleton label="Loading invitations…" />}>
      <Invitations />
    </Suspense>
  );
}

async function Invitations() {
  const me = await requireUser({ next: authRoutes.adminStaffInvitations, staff: true, module: "staff" });
  const [data, matrix] = await Promise.all([
    backendGet<Paged<StaffMember>>("/api/admin/staff?status=invited&sort=created_at&order=desc&page_size=100"),
    backendGet<RoleMatrix>("/api/admin/staff/roles"),
  ]);
  if (!data || !matrix) return null;
  const grantable = matrix.roles.filter((r) => r.grantable);

  return (
    <AdminFrame me={me} section="staff" title="Staff invitations"
      header={<div className="mt-3 text-sm"><Link href={authRoutes.adminStaff} className="font-semibold text-brand-800 hover:underline">All staff</Link>{" · "}<Link href={authRoutes.adminStaffPrivileged} className="font-semibold text-brand-800 hover:underline">Super administrator requests</Link></div>}>
      <div className="grid gap-6 lg:grid-cols-5">
        <div className="lg:col-span-3">
          <h2 className="text-lg font-bold text-brand-900">Open and past invitations</h2>
          <p className="mt-1 text-sm text-muted">People invited who have not accepted yet. Invitation links work once and expire; sending a new link makes the old one stop working.</p>
          {data.items.length === 0 ? (
            <p className="mt-6 rounded-3xl border border-dashed border-line bg-white px-5 py-10 text-center text-sm text-muted">No open invitations. Invite someone with the form.</p>
          ) : (
            <ul className="mt-5 space-y-4">
              {data.items.map((s) => {
                const open = s.invitation_status === "pending" || s.invitation_status === "expired";
                return (
                  <li key={s.id} className="rounded-3xl border border-line bg-white p-5 shadow-[var(--shadow-card)]">
                    <div className="flex flex-wrap items-start justify-between gap-3">
                      <div className="min-w-0">
                        <Link href={`${authRoutes.adminStaff}/${s.id}`} className="font-semibold text-brand-800 hover:underline">{s.full_name}</Link>
                        <p className="break-words text-sm text-muted">{s.email} · {roleLabels[s.role]}{s.department ? ` · ${departmentLabels[s.department]}` : ""}</p>
                        {s.invitation ? (
                          <p className="mt-1 text-xs text-muted">
                            Invited {formatDateTime(s.invitation.invited_at)} · sent {s.invitation.sent_count} time{s.invitation.sent_count === 1 ? "" : "s"} ·{" "}
                            {s.invitation_status === "expired" ? "expired" : "expires"} {formatDateTime(s.invitation.expires_at)}
                          </p>
                        ) : null}
                      </div>
                      {s.invitation_status ? <StatusPill label={invitationLabels[s.invitation_status]} tone={invitationTone(s.invitation_status)} /> : null}
                    </div>
                    <div className="mt-4 grid gap-4 border-t border-line pt-4 sm:grid-cols-2">
                      <ApiForm endpoint={`/api/admin/staff/${s.id}/invitation/resend`} fields={[]} submitLabel="Send a new link" variant="secondary"
                        success="A new invitation link was sent." confirm={`Send a new invitation link to ${s.email}? Any earlier link stops working.`} />
                      {open ? (
                        <ApiForm endpoint={`/api/admin/staff/${s.id}/invitation/revoke`} submitLabel="Revoke invitation" variant="danger"
                          success="Invitation revoked." confirm={`Revoke the invitation for ${s.full_name}? Their link stops working at once.`}
                          fields={[{ name: "reason", label: "Reason", type: "textarea", optional: true, wide: true }]} />
                      ) : null}
                    </div>
                  </li>
                );
              })}
            </ul>
          )}
        </div>

        <div className="lg:col-span-2">
          <Panel title="Invite a staff member" id="invite"
            description="They receive a single-use link to choose their own password. No password is ever set or sent by an administrator.">
            <ApiForm endpoint="/api/admin/staff" submitLabel="Send invitation"
              success="Done. An invitation as super administrator is not sent yet: it waits for a second super administrator's approval under Super administrator requests."
              fields={[
                { name: "full_name", label: "Full name", wide: true },
                { name: "email", label: "Business email", wide: true },
                { name: "phone", label: "Phone number", optional: true, wide: true, hint: "Include the country code." },
                { name: "department", label: "Department", type: "select", optional: true, wide: true,
                  options: matrix.departments.map((d) => ({ value: d, label: departmentLabels[d] ?? d })) },
                { name: "role", label: "Role", type: "select", wide: true, hint: "Permissions come from the role; open a profile for the full list.",
                  options: grantable.map((r) => ({ value: r.role, label: roleLabels[r.role] })) },
              ]} />
          </Panel>
        </div>
      </div>
    </AdminFrame>
  );
}

import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { Suspense, type ReactNode } from "react";

import { Panel } from "@/components/account/PortalHeader";
import { ApiForm } from "@/components/admin/ApiForm";
import { AdminFrame } from "@/components/admin/Kit";
import { PageSkeleton } from "@/components/layout/PageSkeleton";
import { StatusPill } from "@/components/rfq/Display";
import { can } from "@/lib/auth/capabilities";
import { authRoutes, roleLabels } from "@/lib/auth/options";
import { BackendError, backendGet, requireUser } from "@/lib/auth/server";
import { formatDateTime } from "@/lib/portal/labels";
import {
  actionLabel, departmentLabels, invitationLabels, invitationTone, moduleLabels, outcomeLabels, outcomeTone, permissionLabel,
  staffStatusLabels, staffStatusTone,
} from "@/lib/staff/labels";
import type { RoleMatrix, StaffActivity, StaffProfile } from "@/lib/staff/types";

export const metadata: Metadata = { title: "Staff member", robots: { index: false, follow: false } };
export const instant = false;

export default function StaffProfilePage({ params }: PageProps<"/admin/staff/[id]">) {
  return (
    <Suspense fallback={<PageSkeleton label="Loading staff member…" />}>
      <Profile params={params} />
    </Suspense>
  );
}

async function Profile({ params }: { params: PageProps<"/admin/staff/[id]">["params"] }) {
  const { id } = await params;
  const me = await requireUser({ next: `${authRoutes.adminStaff}/${id}`, staff: true, module: "staff" });
  let s: StaffProfile;
  let activity: StaffActivity[];
  try {
    const data = await backendGet<{ user: StaffProfile; activity: StaffActivity[] }>(`/api/admin/staff/${encodeURIComponent(id)}`);
    if (!data) notFound();
    s = data.user;
    activity = data.activity;
  } catch (error) {
    if (error instanceof BackendError && error.status === 404) notFound();
    throw error;
  }
  const matrix = await backendGet<RoleMatrix>("/api/admin/staff/roles");
  const canSeeAudit = can(me, "audit", "view");
  const invitationOpen = s.status === "invited";
  const version = s.updated_at ?? "";

  const facts: [string, ReactNode][] = [
    ["Email", <a key="e" href={`mailto:${s.email}`} className="font-semibold text-brand-800 hover:underline">{s.email}</a>],
    ["Phone", s.phone ?? "—"],
    ["Department", s.department ? departmentLabels[s.department] : "—"],
    ["Role", roleLabels[s.role] ?? s.role],
    ["Account status", staffStatusLabels[s.status]],
    ["Invitation", s.invitation_status ? invitationLabels[s.invitation_status] : "Created directly (not invited)"],
    ["Two-step sign-in", s.mfa_enabled ? "Set up" : "Not set up"],
    ["Last sign-in", s.last_login_at ? formatDateTime(s.last_login_at) : "Never"],
    ["Account created", s.created_at ? formatDateTime(s.created_at) : "—"],
  ];

  return (
    <AdminFrame me={me} section="staff" title={s.full_name}
      header={
        <div className="mt-3 flex flex-wrap items-center gap-3 text-sm">
          <StatusPill label={staffStatusLabels[s.status]} tone={staffStatusTone(s.status)} />
          {s.invitation_status && s.invitation_status !== "accepted" ? (
            <StatusPill label={invitationLabels[s.invitation_status]} tone={invitationTone(s.invitation_status)} />
          ) : null}
          <span className="text-muted">{roleLabels[s.role]}</span>
          <Link href={authRoutes.adminStaff} className="font-semibold text-brand-800 hover:underline">All staff</Link>
        </div>
      }>
      <div className="grid gap-6 lg:grid-cols-3">
        <div className="space-y-6 lg:col-span-2">
          <Panel title="Employee information" id="staff-info">
            <dl className="grid gap-x-6 gap-y-3 text-sm sm:grid-cols-2">
              {facts.map(([label, value]) => (
                <div key={label}>
                  <dt className="font-semibold text-brand-900">{label}</dt>
                  <dd className="break-words text-ink">{value}</dd>
                </div>
              ))}
            </dl>
            {s.invitation ? (
              <p className="mt-4 text-xs text-muted">
                Invited {formatDateTime(s.invitation.invited_at)}{s.invitation.invited_by ? ` by ${s.invitation.invited_by}` : ""} · link sent{" "}
                {s.invitation.sent_count} time{s.invitation.sent_count === 1 ? "" : "s"}
                {s.invitation.accepted_at ? ` · accepted ${formatDateTime(s.invitation.accepted_at)}` : ` · link expires ${formatDateTime(s.invitation.expires_at)}`}
              </p>
            ) : null}
          </Panel>

          <Panel title="Role and permissions" id="staff-permissions"
            description="Permissions come from the role and are checked by the server on every request. There are no individual grants.">
            <ul className="grid gap-x-6 gap-y-1 text-sm text-ink sm:grid-cols-2">
              {s.permissions.map((p) => <li key={p}>{permissionLabel(p)}</li>)}
            </ul>
          </Panel>

          <Panel title="Activity history" id="staff-activity" description="The latest 50 audit events by or about this person.">
            {activity.length === 0 ? <p className="text-sm text-muted">No activity recorded yet.</p> : (
              <div className="overflow-x-auto">
                <table className="w-full min-w-[560px] text-left text-sm">
                  <caption className="sr-only">Activity history</caption>
                  <thead className="text-xs font-semibold uppercase tracking-wider text-muted">
                    <tr><th scope="col" className="py-2 pr-4">When</th><th scope="col" className="py-2 pr-4">Event</th><th scope="col" className="py-2 pr-4">By</th><th scope="col" className="py-2">Outcome</th></tr>
                  </thead>
                  <tbody className="divide-y divide-line">
                    {activity.map((a) => (
                      <tr key={a.id}>
                        <td className="whitespace-nowrap py-2 pr-4 text-muted">{formatDateTime(a.created_at)}</td>
                        <td className="py-2 pr-4">
                          {canSeeAudit ? <Link href={`${authRoutes.adminAuditLogs}/${a.id}`} className="font-semibold text-brand-800 hover:underline">{actionLabel(a.action)}</Link> : actionLabel(a.action)}
                          <span className="block text-xs text-muted">{moduleLabels[a.module] ?? a.module}</span>
                        </td>
                        <td className="py-2 pr-4">{a.by_this_user ? "This person" : a.actor ?? "System"}</td>
                        <td className="py-2"><StatusPill label={outcomeLabels[a.outcome]} tone={outcomeTone(a.outcome)} /></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Panel>
        </div>

        <div className="space-y-6">
          <Panel title="Edit details" id="staff-edit">
            <ApiForm key={`details-${version}`} endpoint={`/api/admin/staff/${s.id}`} method="PATCH" submitLabel="Save details" success="Details saved."
              fields={[
                { name: "full_name", label: "Full name", defaultValue: s.full_name, wide: true },
                { name: "phone", label: "Phone number", optional: true, defaultValue: s.phone ?? "", wide: true },
                { name: "department", label: "Department", type: "select", optional: true, defaultValue: s.department ?? "", wide: true,
                  options: (matrix?.departments ?? []).map((d) => ({ value: d, label: departmentLabels[d] ?? d })) },
              ]} />
          </Panel>

          <Panel title="Change role" id="staff-role">
            {s.is_self ? <p className="text-sm text-muted">You cannot change your own role. Another super administrator has to do it.</p> : (
              <ApiForm key={`role-${version}`} endpoint={`/api/admin/staff/${s.id}/role`} submitLabel="Change role"
                success="Done. Making someone a super administrator is not applied yet: it waits for a second super administrator's approval under Super administrator requests."
                confirm={`Change the role of ${s.full_name}? Their permissions change at once and they are signed out.`}
                fields={[
                  { name: "role", label: "New role", type: "select", wide: true, defaultValue: s.role,
                    options: (matrix?.roles ?? []).filter((r) => r.grantable).map((r) => ({ value: r.role, label: roleLabels[r.role] })) },
                  { name: "reason", label: "Reason", type: "textarea", optional: true, wide: true, hint: "Recorded in the audit log." },
                ]} />
            )}
          </Panel>

          <Panel title="Account status" id="staff-status">
            {s.is_self ? <p className="text-sm text-muted">You cannot deactivate your own account.</p>
              : invitationOpen ? <p className="text-sm text-muted">This person has not accepted the invitation yet. Manage it below or on the <Link href={authRoutes.adminStaffInvitations} className="font-semibold text-brand-800 hover:underline">invitations page</Link>.</p>
              : s.status === "active" ? (
                <ApiForm key={`status-${version}`} endpoint={`/api/admin/staff/${s.id}/status`} extra={{ status: "disabled" }} variant="danger"
                  submitLabel="Deactivate account" success="Account deactivated."
                  confirm={`Deactivate ${s.full_name}? They are signed out everywhere and cannot sign in until reactivated.`}
                  fields={[{ name: "reason", label: "Reason", type: "textarea", optional: true, wide: true }]} />
              ) : (
                <ApiForm key={`status-${version}`} endpoint={`/api/admin/staff/${s.id}/status`} extra={{ status: "active" }}
                  submitLabel="Reactivate account" success="Account reactivated."
                  confirm={`Reactivate ${s.full_name}? They can sign in again with their existing password.`}
                  fields={[{ name: "reason", label: "Reason", type: "textarea", optional: true, wide: true }]} />
              )}
          </Panel>

          {invitationOpen ? (
            <Panel title="Invitation" id="staff-invitation">
              <div className="space-y-4">
                <ApiForm key={`resend-${version}`} endpoint={`/api/admin/staff/${s.id}/invitation/resend`} fields={[]} variant="secondary"
                  submitLabel="Send a new link" success="A new invitation link was sent." confirm={`Send a new invitation link to ${s.email}? Any earlier link stops working.`} />
                {s.invitation_status === "pending" || s.invitation_status === "expired" ? (
                  <ApiForm key={`revoke-${version}`} endpoint={`/api/admin/staff/${s.id}/invitation/revoke`} variant="danger" submitLabel="Revoke invitation"
                    success="Invitation revoked." confirm={`Revoke the invitation for ${s.full_name}? Their link stops working at once.`}
                    fields={[{ name: "reason", label: "Reason", type: "textarea", optional: true, wide: true }]} />
                ) : null}
              </div>
            </Panel>
          ) : null}

          {!s.is_self && s.mfa_enabled ? (
            <Panel title="Two-step sign-in" id="staff-mfa" description="For someone who lost their phone and recovery codes. Check who they are first.">
              <ApiForm key={`mfa-${version}`} endpoint={`/api/admin/staff/${s.id}/mfa/reset`} variant="danger" submitLabel="Reset two-step sign-in"
                success="Two-step sign-in reset." confirm={`Reset two-step sign-in for ${s.full_name}? They are signed out and set it up again at their next sign-in.`}
                fields={[{ name: "note", label: "How you confirmed who they are", type: "textarea", wide: true, hint: "At least 10 characters." }]} />
            </Panel>
          ) : null}
        </div>
      </div>
    </AdminFrame>
  );
}

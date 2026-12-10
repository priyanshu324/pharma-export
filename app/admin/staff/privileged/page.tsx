import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";

import { ApiForm } from "@/components/admin/ApiForm";
import { AdminFrame } from "@/components/admin/Kit";
import { PageSkeleton } from "@/components/layout/PageSkeleton";
import { StatusPill } from "@/components/rfq/Display";
import { authRoutes, roleLabels } from "@/lib/auth/options";
import { backendGet, requireUser } from "@/lib/auth/server";
import { formatDateTime } from "@/lib/portal/labels";
import type { Role } from "@/lib/auth/types";
import type { Tone } from "@/lib/rfq/labels";

export const metadata: Metadata = { title: "Super administrator requests", robots: { index: false, follow: false } };

type PrivilegedRequest = {
  id: string;
  kind: "invite" | "elevate";
  status: "pending" | "approved" | "rejected" | "cancelled" | "failed" | "expired";
  account: string | null;
  full_name: string | null;
  current_role: Role | null;
  target_user_id: string | null;
  reason: string | null;
  requested_by: string | null;
  requested_by_id: string;
  requested_at: string;
  expires_at: string;
  decided_by: string | null;
  decided_at: string | null;
  decision_note: string | null;
};

const STATUS_LABELS: Record<PrivilegedRequest["status"], string> = {
  pending: "Awaiting approval", approved: "Approved", rejected: "Rejected", cancelled: "Cancelled", failed: "Could not be applied", expired: "Expired",
};
const STATUS_TONE: Record<PrivilegedRequest["status"], Tone> = {
  pending: "action", approved: "success", rejected: "danger", cancelled: "muted", failed: "danger", expired: "muted",
};

export default function PrivilegedRequestsPage() {
  return (
    <Suspense fallback={<PageSkeleton label="Loading requests…" />}>
      <Requests />
    </Suspense>
  );
}

async function Requests() {
  const me = await requireUser({ next: authRoutes.adminStaffPrivileged, staff: true, module: "staff" });
  const data = await backendGet<{ items: PrivilegedRequest[]; can_decide: boolean; me: string }>("/api/admin/staff/privileged-requests");
  if (!data) return null;

  return (
    <AdminFrame me={me} section="staff" title="Super administrator requests"
      header={<div className="mt-3 text-sm"><Link href={authRoutes.adminStaff} className="font-semibold text-brand-800 hover:underline">All staff</Link></div>}>
      <p className="max-w-3xl text-sm text-muted">
        Inviting a super administrator, or giving an existing account the super administrator role, takes effect only when a second
        super administrator approves it. The person who asked can never approve their own request. Requests expire after seven days.
      </p>
      {data.items.length === 0 ? (
        <p className="mt-6 rounded-3xl border border-dashed border-line bg-white px-5 py-10 text-center text-sm text-muted">No requests yet.</p>
      ) : (
        <ul className="mt-5 space-y-4">
          {data.items.map((r) => {
            const mine = r.requested_by_id === data.me;
            return (
              <li key={r.id} className="rounded-3xl border border-line bg-white p-5 shadow-[var(--shadow-card)]">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="min-w-0">
                    <p className="font-semibold text-brand-900">
                      {r.kind === "invite" ? "Invite as super administrator" : "Make super administrator"}:{" "}
                      {r.target_user_id ? (
                        <Link href={`${authRoutes.adminStaff}/${r.target_user_id}`} className="text-brand-800 hover:underline">{r.full_name ?? r.account}</Link>
                      ) : (r.full_name ?? r.account)}
                    </p>
                    <p className="break-words text-sm text-muted">
                      {r.account}{r.current_role ? ` · now ${roleLabels[r.current_role] ?? r.current_role}` : ""}
                    </p>
                    <p className="mt-1 text-xs text-muted">
                      Asked by {r.requested_by ?? "unknown"} on {formatDateTime(r.requested_at)}
                      {r.status === "pending" ? ` · expires ${formatDateTime(r.expires_at)}` : ""}
                    </p>
                    {r.reason ? <p className="mt-2 text-sm">Reason: {r.reason}</p> : null}
                    {r.decided_by ? (
                      <p className="mt-2 text-sm">{STATUS_LABELS[r.status]} by {r.decided_by} on {formatDateTime(r.decided_at)}{r.decision_note ? `: ${r.decision_note}` : ""}</p>
                    ) : null}
                  </div>
                  <StatusPill label={STATUS_LABELS[r.status]} tone={STATUS_TONE[r.status]} />
                </div>
                {r.status === "pending" ? (
                  <div className="mt-4 grid gap-4 border-t border-line pt-4 sm:grid-cols-2">
                    {data.can_decide && !mine ? (
                      <ApiForm endpoint={`/api/admin/staff/privileged-requests/${r.id}/decision`} submitLabel="Record decision" success="Decision recorded."
                        confirm="Record this decision? Approving gives the account every permission in the system."
                        fields={[
                          { name: "decision", label: "Decision", type: "select", wide: true,
                            options: [{ value: "approve", label: "Approve" }, { value: "reject", label: "Reject" }] },
                          { name: "note", label: "Note", type: "textarea", wide: true, hint: "Why, and on what evidence (at least 5 characters)." },
                        ]} />
                    ) : (
                      <p className="text-sm text-muted">{mine ? "You asked for this, so another super administrator has to decide it." : "Only a super administrator can decide this request."}</p>
                    )}
                    {mine ? (
                      <ApiForm endpoint={`/api/admin/staff/privileged-requests/${r.id}/cancel`} fields={[]} submitLabel="Cancel request" variant="secondary"
                        success="Request cancelled." confirm="Cancel this request?" />
                    ) : null}
                  </div>
                ) : null}
              </li>
            );
          })}
        </ul>
      )}
    </AdminFrame>
  );
}

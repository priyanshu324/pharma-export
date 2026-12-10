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
import type { Role } from "@/lib/auth/types";
import { formatDateTime } from "@/lib/portal/labels";
import { staffStatusLabels, staffStatusTone } from "@/lib/staff/labels";

export const metadata: Metadata = { title: "Staff access review", robots: { index: false, follow: false } };

type ReviewRow = {
  id: string;
  full_name: string;
  email: string;
  role: Role;
  status: string;
  department: string | null;
  mfa_enabled: boolean;
  last_login_at: string | null;
  privileged: boolean;
  permissions: number;
  flags: string[];
};
type Review = {
  items: ReviewRow[];
  summary: { staff: number; super_admins: number; flagged: number };
  last_review: { at: string; by: string | null; note: string; flagged: number } | null;
  review_days: number;
};

export default function AccessReviewPage() {
  return (
    <Suspense fallback={<PageSkeleton label="Loading the access review…" />}>
      <AccessReview />
    </Suspense>
  );
}

async function AccessReview() {
  const me = await requireUser({ next: authRoutes.adminStaffAccessReview, staff: true, module: "staff" });
  const data = await backendGet<Review>("/api/admin/staff/access-review");
  if (!data) return null;

  return (
    <AdminFrame me={me} section="staff" title="Staff access review"
      header={
        <div className="mt-3 flex flex-wrap gap-4 text-sm">
          <Link href={authRoutes.adminStaff} className="font-semibold text-brand-800 hover:underline">All staff</Link>
          <a href="/api/admin/staff/access-review?format=csv" className="font-semibold text-brand-800 hover:underline">Download CSV</a>
        </div>
      }>
      <p className="max-w-3xl text-sm text-muted">
        Every staff account with its role, two-step sign-in and last sign-in. Accounts are flagged when two-step sign-in is not set up,
        when there has been no sign-in for {data.review_days} days or more, or when an invitation has expired. Change roles and deactivate
        accounts from each profile; recording the review keeps who reviewed, when, and what was flagged.
      </p>
      <p className="mt-3 text-sm">
        {data.summary.staff} staff accounts · {data.summary.super_admins} active super administrators · {data.summary.flagged} flagged.{" "}
        {data.last_review
          ? `Last reviewed ${formatDateTime(data.last_review.at)} by ${data.last_review.by ?? "unknown"} (${data.last_review.flagged} flagged then).`
          : "No review recorded yet."}
      </p>
      <div className="mt-5 overflow-x-auto rounded-3xl border border-line bg-white">
        <table className="min-w-full text-left text-sm">
          <thead className="border-b border-line text-xs uppercase text-muted">
            <tr>
              <th scope="col" className="px-4 py-3">Name</th>
              <th scope="col" className="px-4 py-3">Role</th>
              <th scope="col" className="px-4 py-3">Status</th>
              <th scope="col" className="px-4 py-3">Two-step</th>
              <th scope="col" className="px-4 py-3">Last sign-in</th>
              <th scope="col" className="px-4 py-3">Flags</th>
            </tr>
          </thead>
          <tbody>
            {data.items.map((x) => (
              <tr key={x.id} className="border-b border-line align-top last:border-0">
                <td className="px-4 py-3">
                  <Link href={`${authRoutes.adminStaff}/${x.id}`} className="font-semibold text-brand-800 hover:underline">{x.full_name}</Link>
                  <div className="break-all text-xs text-muted">{x.email}</div>
                </td>
                <td className="px-4 py-3">{roleLabels[x.role] ?? x.role}<div className="text-xs text-muted">{x.permissions} permissions</div></td>
                <td className="px-4 py-3"><StatusPill label={staffStatusLabels[x.status] ?? x.status} tone={staffStatusTone(x.status)} /></td>
                <td className="px-4 py-3">{x.mfa_enabled ? "Set up" : "Not set up"}</td>
                <td className="px-4 py-3">{x.last_login_at ? formatDateTime(x.last_login_at) : "Never"}</td>
                <td className="px-4 py-3">{x.flags.length ? x.flags.join("; ") : "None"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="mt-6 max-w-xl">
        <Panel title="Record this review" id="record-review" description="Note what you checked and any follow-up. The list as it stands now is stored with it.">
          <ApiForm endpoint="/api/admin/staff/access-review" submitLabel="Record review" success="Review recorded."
            fields={[{ name: "note", label: "Review note", type: "textarea", wide: true, hint: "At least 10 characters." }]} />
        </Panel>
      </div>
    </AdminFrame>
  );
}

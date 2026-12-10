import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";

import { AdminFrame, FilterChips, Pager, RowLink, SimpleTable, pageOf, pick } from "@/components/admin/Kit";
import { PageSkeleton } from "@/components/layout/PageSkeleton";
import { StatusPill } from "@/components/rfq/Display";
import { authRoutes, roleLabels } from "@/lib/auth/options";
import { backendGet, requireUser } from "@/lib/auth/server";
import type { Role } from "@/lib/auth/types";
import type { Paged } from "@/lib/ops/types";
import { formatDateTime } from "@/lib/portal/labels";
import { departmentLabels, invitationLabels, invitationTone, staffStatusLabels, staffStatusTone } from "@/lib/staff/labels";
import type { StaffMember } from "@/lib/staff/types";

export const metadata: Metadata = { title: "Staff", robots: { index: false, follow: false } };

const STAFF_ROLES: Role[] = ["super_admin", "sales_admin", "compliance_admin", "inventory_admin", "finance_admin", "operations_admin"];
const SORTS: Record<string, string> = { name: "Name", role: "Role", department: "Department", last_login_at: "Last sign-in", created_at: "Created" };

export default function AdminStaffPage({ searchParams }: PageProps<"/admin/staff">) {
  return (
    <Suspense fallback={<PageSkeleton label="Loading staff…" />}>
      <Staff searchParams={searchParams} />
    </Suspense>
  );
}

async function Staff({ searchParams }: { searchParams: PageProps<"/admin/staff">["searchParams"] }) {
  const me = await requireUser({ next: authRoutes.adminStaff, staff: true, module: "staff" });
  const params = await searchParams;
  const status = Object.hasOwn(staffStatusLabels, pick(params.status)) ? pick(params.status) : "";
  const role = STAFF_ROLES.includes(pick(params.role) as Role) ? pick(params.role) : "";
  const department = Object.hasOwn(departmentLabels, pick(params.department)) ? pick(params.department) : "";
  const sort = Object.hasOwn(SORTS, pick(params.sort)) ? pick(params.sort) : "name";
  const order = pick(params.order) === "desc" ? "desc" : "asc";
  const q = pick(params.q).slice(0, 100);
  const page = pageOf(params.page);
  const filters = Object.fromEntries(Object.entries({ status, role, department, q }).filter(([, v]) => v));
  const view = { ...filters, ...(sort !== "name" ? { sort } : {}), ...(order !== "asc" ? { order } : {}) };
  const data = await backendGet<Paged<StaffMember>>(`/api/admin/staff?${new URLSearchParams({ ...filters, sort, order, page: String(page) })}`);
  if (!data) return null;
  const counts = data.status_counts ?? {};
  const href = (extra: Record<string, string>) => `${authRoutes.adminStaff}?${new URLSearchParams(Object.fromEntries(Object.entries({ ...view, ...extra }).filter(([, v]) => v)))}`;
  const sortLink = (key: string) => href({ sort: key, order: sort === key && order === "asc" ? "desc" : "asc", page: "" });

  return (
    <AdminFrame me={me} section="staff" title="Staff"
      header={
        <div className="mt-3 flex flex-wrap gap-4 text-sm">
          <Link href={`${authRoutes.adminStaffInvitations}#invite`} className="font-semibold text-brand-800 hover:underline">Invite a staff member</Link>
          <Link href={authRoutes.adminStaffInvitations} className="font-semibold text-brand-800 hover:underline">Invitations</Link>
          <Link href={authRoutes.adminStaffPrivileged} className="font-semibold text-brand-800 hover:underline">Super administrator requests</Link>
          <Link href={authRoutes.adminStaffAccessReview} className="font-semibold text-brand-800 hover:underline">Access review</Link>
        </div>
      }>
      <p className="mb-5 max-w-3xl text-sm text-muted">
        Everyone with access to the back office. Permissions come from the role; open a profile to change details, role or account
        status. Changes sign the person out and are recorded in the audit log.
      </p>

      <div className="space-y-3">
        <FilterChips base={authRoutes.adminStaff} param="status" current={status} extra={{ role, department, q }}
          options={[{ value: "", label: "All", count: Object.values(counts).reduce((a, b) => a + b, 0) },
            ...Object.entries(staffStatusLabels).map(([value, label]) => ({ value, label, count: counts[value] ?? 0 }))]} />
        <FilterChips base={authRoutes.adminStaff} param="role" current={role} extra={{ status, department, q }}
          options={[{ value: "", label: "Any role" }, ...STAFF_ROLES.map((r) => ({ value: r, label: roleLabels[r] }))]} />
        <FilterChips base={authRoutes.adminStaff} param="department" current={department} extra={{ status, role, q }}
          options={[{ value: "", label: "Any department" }, ...Object.entries(departmentLabels).map(([value, label]) => ({ value, label }))]} />
        <form action={authRoutes.adminStaff} className="flex max-w-md gap-2">
          {Object.entries({ status, role, department }).filter(([, v]) => v).map(([k, v]) => <input key={k} type="hidden" name={k} value={v} />)}
          <label htmlFor="staff-q" className="sr-only">Search staff</label>
          <input id="staff-q" name="q" defaultValue={q} placeholder="Name, email or phone" maxLength={100}
            className="h-10 min-w-0 flex-1 rounded-xl border border-line bg-white px-3 text-sm text-ink" />
          <button type="submit" className="h-10 rounded-xl bg-brand-800 px-4 text-sm font-semibold text-white hover:bg-brand-900">Search</button>
        </form>
        <p className="text-sm text-muted">
          Sort by{" "}
          {Object.entries(SORTS).map(([key, label], i) => (
            <span key={key}>
              {i ? " · " : ""}
              <Link href={sortLink(key)} aria-current={sort === key ? "true" : undefined}
                className={`font-semibold hover:underline ${sort === key ? "text-brand-900 underline" : "text-brand-800"}`}>
                {label}{sort === key ? (order === "asc" ? " ↑" : " ↓") : ""}
              </Link>
            </span>
          ))}
        </p>
      </div>

      <div className="mt-6">
        <SimpleTable rows={data.items} caption="Staff members" empty="No staff members match." minWidth={900}
          columns={[
            { header: "Name", cell: (s) => <RowLink href={`${authRoutes.adminStaff}/${s.id}`} sub={s.email}>{s.full_name}</RowLink> },
            { header: "Phone", cell: (s) => s.phone ?? <span className="text-muted">—</span> },
            { header: "Role", cell: (s) => roleLabels[s.role] ?? s.role },
            { header: "Department", cell: (s) => (s.department ? departmentLabels[s.department] : <span className="text-muted">—</span>) },
            {
              header: "Status",
              cell: (s) => (
                <div className="flex flex-col items-start gap-1">
                  <StatusPill label={staffStatusLabels[s.status]} tone={staffStatusTone(s.status)} />
                  {s.invitation_status && s.invitation_status !== "accepted" ? (
                    <StatusPill label={invitationLabels[s.invitation_status]} tone={invitationTone(s.invitation_status)} />
                  ) : null}
                </div>
              ),
            },
            { header: "Last sign-in", cell: (s) => (s.last_login_at ? formatDateTime(s.last_login_at) : <span className="text-muted">Never</span>) },
            { header: "Created", align: "right", cell: (s) => (s.created_at ? formatDateTime(s.created_at) : "—") },
          ]} />
      </div>
      <Pager page={page} pages={Math.max(1, Math.ceil(data.total / data.page_size))} href={(p) => href({ page: String(p) })} />
    </AdminFrame>
  );
}

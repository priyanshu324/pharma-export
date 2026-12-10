import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";

import { ApiForm } from "@/components/admin/ApiForm";
import { AdminFrame, FilterChips, Pager, RowLink, SimpleTable, Stat, pageOf, pick } from "@/components/admin/Kit";
import { ExportLink } from "@/components/admin/Manage";
import { PageSkeleton } from "@/components/layout/PageSkeleton";
import { StatusPill } from "@/components/rfq/Display";
import { authRoutes } from "@/lib/auth/options";
import { backendGet, requireUser } from "@/lib/auth/server";
import {
  enquiryKindLabels,
  enquiryNotificationLabels,
  enquiryPriorityLabels,
  enquiryPriorityTone,
  enquiryStatusLabels,
  enquiryTone,
  enquiryTypeLabels,
} from "@/lib/ops/labels";
import type { EnquiryListResponse } from "@/lib/ops/types";
import { formatDateTime } from "@/lib/portal/labels";

export const metadata: Metadata = { title: "Enquiries", robots: { index: false, follow: false } };

const DATE_RE = /^\d{4}-\d{2}-\d{2}$/;
const OID_RE = /^[0-9a-f]{24}$/;
const SORTS: Record<string, string> = {
  created_at: "Submission date",
  updated_at: "Last updated",
  priority: "Priority",
  status: "Status",
  name: "Customer name",
  company: "Company",
  country: "Country",
  reference: "Enquiry ID",
};
const control = "h-10 w-full rounded-xl border border-line bg-white px-3 text-sm text-ink";

export default function AdminEnquiriesPage({ searchParams }: PageProps<"/admin/enquiries">) {
  return (
    <Suspense fallback={<PageSkeleton label="Loading enquiries…" />}>
      <Enquiries searchParams={searchParams} />
    </Suspense>
  );
}

async function Enquiries({ searchParams }: { searchParams: PageProps<"/admin/enquiries">["searchParams"] }) {
  const me = await requireUser({ next: authRoutes.adminEnquiries, staff: true, permissions: ["enquiries:view"], module: "enquiries" });
  const perms = new Set(me.user.permissions);
  const canCreate = perms.has("enquiries:create");
  const canEdit = perms.has("enquiries:edit");
  const canPermissions = perms.has("enquiries:manage_permissions");
  const canRestore = perms.has("enquiries:restore");

  const params = await searchParams;
  const status = Object.hasOwn(enquiryStatusLabels, pick(params.status)) ? pick(params.status) : "";
  const kind = Object.hasOwn(enquiryKindLabels, pick(params.kind)) ? pick(params.kind) : "";
  const priority = Object.hasOwn(enquiryPriorityLabels, pick(params.priority)) ? pick(params.priority) : "";
  const country = pick(params.country).trim().slice(0, 80);
  const rawAssigned = pick(params.assigned);
  const assigned = rawAssigned === "me" || rawAssigned === "unassigned" || OID_RE.test(rawAssigned) ? rawAssigned : "";
  const from = DATE_RE.test(pick(params.from)) ? pick(params.from) : "";
  const to = DATE_RE.test(pick(params.to)) ? pick(params.to) : "";
  const rawArchived = pick(params.archived);
  const archived = rawArchived === "archived" || rawArchived === "all" || (rawArchived === "deleted" && canRestore) ? rawArchived : "active";
  const deletedView = archived === "deleted";
  const sort = Object.hasOwn(SORTS, pick(params.sort)) ? pick(params.sort) : "created_at";
  const order = pick(params.order) === "asc" ? "asc" : "desc";
  const q = pick(params.q).slice(0, 100);
  const page = pageOf(params.page);
  const rawSize = Number.parseInt(pick(params.page_size), 10);
  const pageSize = [25, 50, 100].includes(rawSize) ? rawSize : 25;

  const filters = Object.fromEntries(
    Object.entries({
      status,
      kind,
      priority,
      country,
      assigned,
      from,
      to,
      archived: archived !== "active" ? archived : "",
      q,
      sort: sort !== "created_at" ? sort : "",
      order: order !== "desc" ? order : "",
      page_size: pageSize !== 25 ? String(pageSize) : "",
    }).filter(([, v]) => v),
  );
  const apiQuery = new URLSearchParams({ ...filters, archived, sort, order, page: String(page), page_size: String(pageSize) });

  const [data, peopleData] = await Promise.all([
    backendGet<EnquiryListResponse>(`/api/admin/enquiries?${apiQuery}`),
    backendGet<{ items: { id: string; name: string; role: string }[] }>("/api/admin/enquiries/assignees"),
  ]);
  if (!data) return null;

  const people = peopleData?.items ?? [];
  const counts = data.status_counts ?? {};
  const summary = data.summary;
  const href = (extra: Record<string, string>) => {
    const merged = { ...filters, ...extra };
    const clean = Object.fromEntries(Object.entries(merged).filter(([, v]) => v));
    const qs = new URLSearchParams(clean).toString();
    return qs ? `${authRoutes.adminEnquiries}?${qs}` : authRoutes.adminEnquiries;
  };
  const exportHref = `/api/admin/exports/enquiries?${apiQuery}`;
  const hasFilters = Object.keys(filters).length > 0;

  return (
    <AdminFrame
      me={me}
      section="enquiries"
      title={deletedView ? "Deleted enquiries" : archived === "archived" ? "Archived enquiries" : "Enquiry management"}
      header={
        <div className="mt-3 flex flex-wrap items-center gap-3 text-sm">
          {canCreate ? (
            <Link
              href={authRoutes.adminEnquiriesNew}
              className="inline-flex h-10 items-center rounded-xl bg-brand-800 px-4 font-semibold text-white hover:bg-brand-900"
            >
              New enquiry
            </Link>
          ) : null}
          {deletedView ? null : <ExportLink me={me} module="enquiries" href={exportHref} label="Export CSV" />}
          {canPermissions ? (
            <Link
              href={authRoutes.adminEnquiriesPermissions}
              className="inline-flex h-10 items-center rounded-xl border border-brand-800/25 bg-white px-4 font-semibold text-brand-800 hover:border-brand-800"
            >
              Enquiry permissions
            </Link>
          ) : null}
        </div>
      }
    >
      <p className="mb-5 max-w-3xl text-sm text-muted">
        Incoming website enquiries and staff-logged leads. Internal notes, assignments, priority, and history are never exposed to visitors or buyers.
      </p>

      {/* Dashboard summary KPI cards */}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5 xl:grid-cols-9">
        <Stat label="Total Enquiries" value={summary.total} href={href({ status: "", archived: "all", page: "" })} />
        <Stat label="New" value={summary.new ?? 0} href={href({ status: "new", archived: "", page: "" })} tone={summary.new ? "warn" : undefined} />
        <Stat label="Pending" value={summary.pending ?? 0} href={href({ status: "pending", archived: "", page: "" })} />
        <Stat label="In Progress" value={summary.in_progress ?? 0} href={href({ status: "in_progress", archived: "", page: "" })} />
        <Stat label="Contacted" value={summary.contacted ?? 0} href={href({ status: "contacted", archived: "", page: "" })} />
        <Stat label="Qualified" value={summary.qualified ?? 0} href={href({ status: "qualified", archived: "", page: "" })} />
        <Stat label="Converted" value={summary.converted ?? 0} href={href({ status: "converted", archived: "", page: "" })} />
        <Stat label="Rejected" value={summary.rejected ?? 0} href={href({ status: "rejected", archived: "", page: "" })} />
        <Stat label="Archived" value={summary.archived} href={href({ status: "", archived: "archived", page: "" })} />
      </div>

      {/* View mode & status chips */}
      <div className="mt-6 space-y-3">
        <FilterChips
          base={authRoutes.adminEnquiries}
          param="archived"
          current={archived === "active" ? "" : archived}
          extra={{ ...filters, archived: "", page: "" }}
          options={[
            { value: "", label: "Active enquiries", count: summary.active },
            { value: "archived", label: "Archived enquiries", count: summary.archived },
            { value: "all", label: "All (incl. archived)", count: summary.total },
            ...(canRestore && summary.deleted !== null ? [{ value: "deleted", label: "Deleted", count: summary.deleted }] : []),
          ]}
        />
        <FilterChips
          base={authRoutes.adminEnquiries}
          param="status"
          current={status}
          extra={{ ...filters, status: "", page: "" }}
          options={[
            { value: "", label: "All statuses", count: Object.values(counts).reduce((a, b) => a + b, 0) },
            ...Object.entries(enquiryStatusLabels).map(([value, label]) => ({ value, label, count: counts[value] ?? 0 })),
          ]}
        />
      </div>

      {/* Multi-criteria filter & sort bar */}
      <form
        action={authRoutes.adminEnquiries}
        method="get"
        className="mt-4 grid gap-3 rounded-3xl border border-line bg-white p-5 shadow-[var(--shadow-card)] sm:grid-cols-2 lg:grid-cols-4"
      >
        {status ? <input type="hidden" name="status" value={status} /> : null}
        {archived !== "active" ? <input type="hidden" name="archived" value={archived} /> : null}
        <label className="text-sm font-semibold text-brand-900 sm:col-span-2">
          Search
          <input
            name="q"
            defaultValue={q}
            placeholder="Enquiry ID, customer, contact, company, email, phone or subject"
            maxLength={100}
            className={`mt-1 ${control}`}
          />
        </label>
        <label className="text-sm font-semibold text-brand-900">
          Priority
          <select name="priority" defaultValue={priority} className={`mt-1 ${control}`}>
            <option value="">Any priority</option>
            {Object.entries(enquiryPriorityLabels).map(([value, label]) => (
              <option key={value} value={value}>{label}</option>
            ))}
          </select>
        </label>
        <label className="text-sm font-semibold text-brand-900">
          Channel
          <select name="kind" defaultValue={kind} className={`mt-1 ${control}`}>
            <option value="">Any channel</option>
            {Object.entries(enquiryKindLabels).map(([value, label]) => (
              <option key={value} value={value}>{label}</option>
            ))}
          </select>
        </label>
        <label className="text-sm font-semibold text-brand-900">
          Country
          <select name="country" defaultValue={country} className={`mt-1 ${control}`}>
            <option value="">All countries</option>
            {data.countries.map((c) => (
              <option key={c} value={c}>{c}</option>
            ))}
          </select>
        </label>
        <label className="text-sm font-semibold text-brand-900">
          Assigned staff
          <select name="assigned" defaultValue={assigned} className={`mt-1 ${control}`}>
            <option value="">Anyone</option>
            <option value="me">Assigned to me</option>
            <option value="unassigned">Unassigned</option>
            {people.map((p) => (
              <option key={p.id} value={p.id}>{p.name}</option>
            ))}
          </select>
        </label>
        <label className="text-sm font-semibold text-brand-900">
          From date
          <input type="date" name="from" defaultValue={from} className={`mt-1 ${control}`} />
        </label>
        <label className="text-sm font-semibold text-brand-900">
          To date
          <input type="date" name="to" defaultValue={to} className={`mt-1 ${control}`} />
        </label>
        <label className="text-sm font-semibold text-brand-900">
          Sort by
          <select name="sort" defaultValue={sort} className={`mt-1 ${control}`}>
            {Object.entries(SORTS).map(([value, label]) => (
              <option key={value} value={value}>{label}</option>
            ))}
          </select>
        </label>
        <label className="text-sm font-semibold text-brand-900">
          Order
          <select name="order" defaultValue={order} className={`mt-1 ${control}`}>
            <option value="desc">Descending</option>
            <option value="asc">Ascending</option>
          </select>
        </label>
        <label className="text-sm font-semibold text-brand-900">
          Rows per page
          <select name="page_size" defaultValue={String(pageSize)} className={`mt-1 ${control}`}>
            <option value="25">25</option>
            <option value="50">50</option>
            <option value="100">100</option>
          </select>
        </label>
        <div className="flex flex-wrap items-end gap-2 sm:col-span-2 lg:col-span-4">
          <button type="submit" className="h-10 rounded-xl bg-brand-800 px-4 text-sm font-semibold text-white hover:bg-brand-900">
            Apply filters
          </button>
          {hasFilters ? (
            <Link href={authRoutes.adminEnquiries} className="inline-flex h-10 items-center rounded-xl px-4 text-sm font-semibold text-brand-800 hover:bg-mist">
              Clear all
            </Link>
          ) : null}
        </div>
      </form>

      <p className="mt-5 text-sm text-muted" aria-live="polite">
        {data.total.toLocaleString("en")} enquir{data.total === 1 ? "y" : "ies"} shown.
      </p>

      <div className="mt-3">
        <SimpleTable
          rows={data.items}
          caption="Website and back-office enquiries"
          empty="No enquiries match this view."
          minWidth={1360}
          columns={[
            {
              header: "Enquiry ID",
              cell: (e) => (
                deletedView ? (
                  <>
                    <span className="font-semibold text-ink">{e.reference}</span>
                    <span className="block text-xs text-muted">Deleted {e.deleted_at ? formatDateTime(e.deleted_at) : ""}</span>
                    {e.delete_reason ? <span className="block max-w-56 text-xs text-muted">{e.delete_reason}</span> : null}
                  </>
                ) : (
                  <RowLink href={`${authRoutes.adminEnquiries}/${e.id}`} sub={e.archived ? "Archived" : undefined}>
                    {e.reference}
                  </RowLink>
                )
              ),
            },
            { header: "Customer Name", cell: (e) => <span className="font-semibold text-ink">{e.name}</span> },
            { header: "Company Name", cell: (e) => e.company ?? <span className="text-muted">—</span> },
            { header: "Contact Person", cell: (e) => e.contact_person ?? <span className="text-muted">—</span> },
            { header: "Email", cell: (e) => <span className="break-all">{e.email}</span> },
            { header: "Phone", cell: (e) => e.phone ?? <span className="text-muted">—</span> },
            { header: "Country", cell: (e) => e.country ?? <span className="text-muted">—</span> },
            {
              header: "Enquiry Type",
              cell: (e) => (
                <>
                  <span>{enquiryKindLabels[e.kind] ?? e.kind}</span>
                  {e.enquiry_type ? <span className="block text-xs text-muted">{enquiryTypeLabels[e.enquiry_type] ?? e.enquiry_type}</span> : null}
                </>
              ),
            },
            { header: "Subject", cell: (e) => e.subject ?? <span className="text-muted">—</span> },
            { header: "Submission Date", cell: (e) => <span className="whitespace-nowrap">{formatDateTime(e.created_at)}</span> },
            { header: "Assigned Staff", cell: (e) => e.assigned_to?.name ?? <span className="text-muted">Unassigned</span> },
            {
              header: "Status",
              cell: (e) => (
                <>
                  <StatusPill label={enquiryStatusLabels[e.status] ?? e.status} tone={enquiryTone(e.status)} />
                  {e.notification_status === "failed" || e.notification_status === "partial" ? (
                    <p className="mt-1 text-xs font-semibold text-red-800">{enquiryNotificationLabels[e.notification_status]}</p>
                  ) : null}
                </>
              ),
            },
            {
              header: "Priority",
              cell: (e) => <StatusPill label={enquiryPriorityLabels[e.priority] ?? e.priority} tone={enquiryPriorityTone(e.priority)} />,
            },
            { header: "Last Updated", cell: (e) => <span className="whitespace-nowrap">{formatDateTime(e.updated_at)}</span> },
            {
              header: "Actions",
              align: "right",
              cell: (e) => deletedView ? (
                <div className="min-w-64 text-left">
                  <ApiForm endpoint={`/api/admin/enquiries/${e.id}/undelete`} submitLabel="Restore" success="Restored." variant="secondary"
                    confirm={`Restore enquiry ${e.reference}? It returns to the queue it was deleted from.`}
                    fields={[{ name: "reason", label: "Reason (kept in the audit log)", type: "textarea", wide: true }]} />
                </div>
              ) : (
                <div className="inline-flex items-center gap-3 whitespace-nowrap">
                  <Link href={`${authRoutes.adminEnquiries}/${e.id}`} className="font-semibold text-brand-800 hover:underline">
                    View
                  </Link>
                  {canEdit && !e.archived ? (
                    <Link href={`${authRoutes.adminEnquiries}/${e.id}#enquiry-edit`} className="font-semibold text-brand-800 hover:underline">
                      Edit
                    </Link>
                  ) : null}
                </div>
              ),
            },
          ]}
        />
      </div>
      <Pager page={page} pages={Math.max(1, Math.ceil(data.total / data.page_size))} href={(p) => href({ page: String(p) })} />
    </AdminFrame>
  );
}

import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";

import { ExportLink } from "@/components/admin/Manage";
import { AdminFrame, Pager, RowLink, SimpleTable, pageOf, pick } from "@/components/admin/Kit";
import { PageSkeleton } from "@/components/layout/PageSkeleton";
import { StatusPill } from "@/components/rfq/Display";
import { authRoutes, roleLabels } from "@/lib/auth/options";
import { backendGet, requireUser } from "@/lib/auth/server";
import type { Role } from "@/lib/auth/types";
import type { Paged } from "@/lib/ops/types";
import { formatDateTime } from "@/lib/portal/labels";
import { actionLabel, moduleLabels, outcomeLabels, outcomeTone } from "@/lib/staff/labels";
import type { AuditEvent } from "@/lib/staff/types";

export const metadata: Metadata = { title: "Audit log", robots: { index: false, follow: false } };

const ROLES = Object.keys(roleLabels) as Role[];
const DATE = /^\d{4}-\d{2}-\d{2}$/;
const control = "h-10 w-full rounded-xl border border-line bg-white px-3 text-sm text-ink";

export default function AuditLogPage({ searchParams }: PageProps<"/admin/audit-logs">) {
  return (
    <Suspense fallback={<PageSkeleton label="Loading the audit log…" />}>
      <AuditLog searchParams={searchParams} />
    </Suspense>
  );
}

async function AuditLog({ searchParams }: { searchParams: PageProps<"/admin/audit-logs">["searchParams"] }) {
  const me = await requireUser({ next: authRoutes.adminAuditLogs, staff: true, module: "audit" });
  const params = await searchParams;
  const filters = Object.fromEntries(Object.entries({
    from: DATE.test(pick(params.from)) ? pick(params.from) : "",
    to: DATE.test(pick(params.to)) ? pick(params.to) : "",
    module: Object.hasOwn(moduleLabels, pick(params.module)) ? pick(params.module) : "",
    outcome: Object.hasOwn(outcomeLabels, pick(params.outcome)) ? pick(params.outcome) : "",
    role: ROLES.includes(pick(params.role) as Role) ? pick(params.role) : "",
    action: /^[a-z_.]{1,80}$/.test(pick(params.action)) ? pick(params.action) : "",
    actor: /^[0-9a-f]{24}$/.test(pick(params.actor)) ? pick(params.actor) : "",
    q: pick(params.q).slice(0, 100),
  }).filter(([, v]) => v));
  const page = pageOf(params.page);
  const query = new URLSearchParams({ ...filters, page: String(page) });
  const data = await backendGet<Paged<AuditEvent>>(`/api/admin/audit-logs?${query}`);
  if (!data) return null;
  const exportHref = `/api/admin/audit-logs/export?${new URLSearchParams(filters)}`;
  const href = (p: number) => `${authRoutes.adminAuditLogs}?${new URLSearchParams({ ...filters, page: String(p) })}`;
  const filtered = Object.keys(filters).length > 0;

  return (
    <AdminFrame me={me} section="audit" title="Audit log">
      <p className="mb-5 max-w-3xl text-sm text-muted">
        A read-only record of sign-ins, staff changes and business actions, newest first. Nobody can edit or delete entries from the
        application. Times are shown in your time zone and stored in UTC.
      </p>

      <form action={authRoutes.adminAuditLogs} className="grid gap-3 rounded-3xl border border-line bg-white p-5 shadow-[var(--shadow-card)] sm:grid-cols-2 lg:grid-cols-4">
        {filters.actor ? <input type="hidden" name="actor" value={filters.actor} /> : null}
        <label className="text-sm font-semibold text-brand-900">From<input type="date" name="from" defaultValue={filters.from} className={`mt-1 ${control}`} /></label>
        <label className="text-sm font-semibold text-brand-900">To<input type="date" name="to" defaultValue={filters.to} className={`mt-1 ${control}`} /></label>
        <label className="text-sm font-semibold text-brand-900">Module
          <select name="module" defaultValue={filters.module ?? ""} className={`mt-1 ${control}`}>
            <option value="">Any module</option>
            {Object.entries(moduleLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select>
        </label>
        <label className="text-sm font-semibold text-brand-900">Outcome
          <select name="outcome" defaultValue={filters.outcome ?? ""} className={`mt-1 ${control}`}>
            <option value="">Any outcome</option>
            {Object.entries(outcomeLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select>
        </label>
        <label className="text-sm font-semibold text-brand-900">User role
          <select name="role" defaultValue={filters.role ?? ""} className={`mt-1 ${control}`}>
            <option value="">Any role</option>
            {ROLES.map((r) => <option key={r} value={r}>{roleLabels[r]}</option>)}
          </select>
        </label>
        <label className="text-sm font-semibold text-brand-900">Action
          <input name="action" defaultValue={filters.action} placeholder="e.g. staff or staff.role_changed" maxLength={80} pattern="[a-z_.]+" className={`mt-1 ${control}`} />
        </label>
        <label className="text-sm font-semibold text-brand-900 sm:col-span-2">Record, user or reference
          <input name="q" defaultValue={filters.q} placeholder="SO-2026-00001, ENQ-2026-00004, an email, an event or request id" maxLength={100} className={`mt-1 ${control}`} />
        </label>
        <div className="flex flex-wrap items-end gap-2 sm:col-span-2 lg:col-span-4">
          <button type="submit" className="h-10 rounded-xl bg-brand-800 px-4 text-sm font-semibold text-white hover:bg-brand-900">Apply filters</button>
          {filtered ? <Link href={authRoutes.adminAuditLogs} className="inline-flex h-10 items-center rounded-xl px-4 text-sm font-semibold text-brand-800 hover:bg-mist">Clear</Link> : null}
          <span className="ml-auto"><ExportLink me={me} module="audit" href={exportHref} label="Export CSV (up to 5,000 rows)" /></span>
        </div>
      </form>

      <p className="mt-5 text-sm text-muted" aria-live="polite">{data.total.toLocaleString("en")} event{data.total === 1 ? "" : "s"}{filtered ? " match these filters" : ""}.</p>
      <div className="mt-3">
        <SimpleTable rows={data.items} caption="Audit events" empty="No events match these filters." minWidth={960}
          columns={[
            { header: "Event", cell: (e) => <RowLink href={`${authRoutes.adminAuditLogs}/${e.id}`} sub={`#${e.id.slice(-8)}`}>{actionLabel(e.action)}</RowLink> },
            { header: "When", cell: (e) => <span className="whitespace-nowrap">{formatDateTime(e.created_at)}</span> },
            {
              header: "User",
              cell: (e) => e.actor ? (
                <>
                  <p className="font-semibold text-ink">{e.actor.name ?? "Unknown user"}</p>
                  <p className="text-xs text-muted">{e.actor.role ? roleLabels[e.actor.role as Role] ?? e.actor.role : ""}</p>
                </>
              ) : <span className="text-muted">Visitor or system</span>,
            },
            { header: "Module", cell: (e) => moduleLabels[e.module] ?? e.module },
            { header: "Record", cell: (e) => e.target ? <span className="text-xs">{e.target.type}{e.target.id ? ` · ${e.target.id.slice(-8)}` : ""}</span> : <span className="text-muted">—</span> },
            { header: "Outcome", cell: (e) => <StatusPill label={outcomeLabels[e.outcome]} tone={outcomeTone(e.outcome)} /> },
            { header: "IP address", cell: (e) => <span className="text-xs text-muted">{e.ip ?? "—"}</span> },
          ]} />
      </div>
      <Pager page={page} pages={Math.max(1, Math.ceil(data.total / data.page_size))} href={href} />
    </AdminFrame>
  );
}

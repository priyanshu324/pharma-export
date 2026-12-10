import type { Metadata } from "next";
import Link from "next/link";
import { Search } from "lucide-react";
import { Suspense } from "react";

import { PortalHeader } from "@/components/account/PortalHeader";
import { StatusPill } from "@/components/rfq/Display";
import { PageSkeleton } from "@/components/layout/PageSkeleton";
import { Container } from "@/components/ui/Container";
import { authRoutes } from "@/lib/auth/options";
import { backendGet, requireUser } from "@/lib/auth/server";
import { rfqSearch, readRefine, refineEntries } from "@/lib/ops/search";
import { ExportLink, exportHref } from "@/components/admin/Manage";
import { ListRefine } from "@/components/ops/ListRefine";
import { formatDate } from "@/lib/portal/labels";
import { adminTabs } from "@/lib/portal/server";
import { quotationStatusLabels, rfqStatusLabels, rfqTones } from "@/lib/rfq/labels";
import type { AdminRfqList, RfqStatus } from "@/lib/rfq/types";

export const metadata: Metadata = { title: "RFQs", robots: { index: false, follow: false } };

const statuses: RfqStatus[] = ["submitted", "under_review", "info_requested", "approved", "quoted", "closed", "rejected", "cancelled"];

export default function AdminRfqsPage({ searchParams }: PageProps<"/admin/rfqs">) {
  return (
    <Suspense fallback={<PageSkeleton label="Loading RFQs…" />}>
      <AdminRfqs searchParams={searchParams} />
    </Suspense>
  );
}

async function AdminRfqs({ searchParams }: { searchParams: PageProps<"/admin/rfqs">["searchParams"] }) {
  const me = await requireUser({ next: authRoutes.adminRfqs, staff: true, module: "rfqs" });
  const params = await searchParams;
  const pick = (v: string | string[] | undefined) => (Array.isArray(v) ? v[0] : v) ?? "";
  const status = (statuses as string[]).includes(pick(params.status)) ? (pick(params.status) as RfqStatus) : "";
  const assigned = ["me", "unassigned"].includes(pick(params.assigned)) ? pick(params.assigned) : "";
  const q = pick(params.q).slice(0, 100);
  const refine = readRefine(params, rfqSearch);
  const extra = refineEntries(refine);
  const page = Math.max(1, Math.min(1000, Number.parseInt(pick(params.page), 10) || 1));

  const query = new URLSearchParams({ page: String(page), page_size: "20" });
  if (status) query.set("status", status);
  if (assigned) query.set("assigned", assigned);
  if (q.trim()) query.set("q", q.trim());
  for (const [k, v] of Object.entries(extra)) query.set(k, v);
  const data = await backendGet<AdminRfqList>(`/api/admin/rfqs?${query}`);
  if (!data) return null;
  const pages = Math.max(1, Math.ceil(data.total / data.page_size));
  const all = Object.values(data.status_counts).reduce((a, b) => a + (b ?? 0), 0);

  const href = (over: Record<string, string>) => {
    const next = new URLSearchParams({ ...(status ? { status } : {}), ...(assigned ? { assigned } : {}), ...(q ? { q } : {}), ...extra, ...over });
    for (const [k, v] of [...next.entries()]) if (!v) next.delete(k);
    return next.toString() ? `${authRoutes.adminRfqs}?${next}` : authRoutes.adminRfqs;
  };
  const chip = (current: boolean) =>
    `inline-flex h-9 items-center gap-1.5 whitespace-nowrap rounded-full px-3.5 text-sm font-semibold ring-1 ring-inset transition-colors ${
      current ? "bg-brand-800 text-white ring-brand-800" : "bg-white text-ink ring-line hover:ring-brand-800/40"
    }`;

  return (
    <>
      <PortalHeader me={me} eyebrow="Admin" title="Requests for quotation" tabs={adminTabs(me, "rfqs")}>
        <p className="mt-3 text-sm text-muted">
          {data.unassigned_open} waiting for assignment · {data.assigned_to_me} open and assigned to you
        </p>
      </PortalHeader>
      <Container className="py-10 sm:py-14">
        <div className="mb-4 flex justify-end">
          <ExportLink me={me} module="rfqs" href={exportHref("/api/admin/exports/rfqs", { status, assigned, q, ...extra })} />
        </div>
        <div className="mb-5">
          <ListRefine action={authRoutes.adminRfqs} spec={rfqSearch} refine={refine} keep={{ status, assigned, q }} />
        </div>
        <div className="flex flex-col gap-4 xl:flex-row xl:items-center xl:justify-between">
          <nav aria-label="Filter by status" className="-mx-1 overflow-x-auto px-1 pb-1">
            <ul className="flex gap-1.5">
              <li>
                <Link href={href({ status: "", page: "" })} aria-current={!status ? "page" : undefined} className={chip(!status)}>
                  All <span className={!status ? "text-white/75" : "text-muted"}>{all}</span>
                </Link>
              </li>
              {statuses.map((s) => (
                <li key={s}>
                  <Link href={href({ status: s, page: "" })} aria-current={status === s ? "page" : undefined} className={chip(status === s)}>
                    {rfqStatusLabels[s]} <span className={status === s ? "text-white/75" : "text-muted"}>{data.status_counts[s] ?? 0}</span>
                  </Link>
                </li>
              ))}
            </ul>
          </nav>
          <form role="search" action={authRoutes.adminRfqs} className="flex w-full flex-wrap gap-2 xl:w-auto">
            {status ? <input type="hidden" name="status" value={status} /> : null}
            {Object.entries(extra).map(([k, v]) => <input key={k} type="hidden" name={k} value={v} />)}
            <label htmlFor="rfq-assigned" className="sr-only">Assignment</label>
            <select
              id="rfq-assigned"
              name="assigned"
              defaultValue={assigned}
              className="h-10 rounded-xl border border-line bg-white px-3 text-sm shadow-sm focus:border-accent-500 focus:outline-none focus:ring-4 focus:ring-accent-500/15"
            >
              <option value="">Anyone</option>
              <option value="me">Assigned to me</option>
              <option value="unassigned">Unassigned</option>
            </select>
            <label htmlFor="rfq-search" className="sr-only">Search by reference or company</label>
            <input
              id="rfq-search"
              name="q"
              defaultValue={q}
              maxLength={100}
              placeholder="Reference or company"
              className="h-10 min-w-0 flex-1 rounded-xl border border-line bg-white px-3.5 text-sm shadow-sm focus:border-accent-500 focus:outline-none focus:ring-4 focus:ring-accent-500/15 xl:w-64"
            />
            <button type="submit" className="inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-brand-800 text-white hover:bg-brand-900" aria-label="Search">
              <Search className="h-4 w-4" aria-hidden="true" />
            </button>
          </form>
        </div>

        <div className="mt-6 overflow-x-auto rounded-3xl border border-line bg-white shadow-[var(--shadow-card)]">
          <table className="w-full min-w-[900px] text-left text-sm">
            <caption className="sr-only">Requests for quotation, {data.total} in total</caption>
            <thead className="border-b border-line bg-surface text-xs font-semibold uppercase tracking-wider text-muted">
              <tr>
                <th scope="col" className="px-5 py-3">RFQ</th>
                <th scope="col" className="px-5 py-3">Buyer</th>
                <th scope="col" className="px-5 py-3">Products</th>
                <th scope="col" className="px-5 py-3">Submitted</th>
                <th scope="col" className="px-5 py-3">Assigned to</th>
                <th scope="col" className="px-5 py-3">Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {data.items.map((r) => (
                <tr key={r.id} className="align-top hover:bg-mist/30">
                  <td className="px-5 py-4">
                    <Link href={`${authRoutes.adminRfqs}/${r.id}`} className="font-semibold text-brand-800 underline-offset-2 hover:underline">
                      {r.reference}
                    </Link>
                    <span className="block text-xs text-muted">To {r.destination_country}</span>
                  </td>
                  <td className="px-5 py-4">
                    <span className="block text-ink">{r.buyer.legal_name}</span>
                    <span className="block text-xs text-muted">{r.buyer.country}</span>
                  </td>
                  <td className="px-5 py-4 text-ink">
                    {r.items.slice(0, 3).join(", ")}
                    {r.items.length > 3 ? <span className="text-muted"> +{r.items.length - 3} more</span> : null}
                  </td>
                  <td className="whitespace-nowrap px-5 py-4 text-ink">{formatDate(r.submitted_at)}</td>
                  <td className="px-5 py-4 text-ink">{r.assigned_to ?? <span className="text-muted">Unassigned</span>}</td>
                  <td className="px-5 py-4">
                    <StatusPill label={rfqStatusLabels[r.status]} tone={rfqTones[r.status]} />
                    {r.quotation ? (
                      <Link href={`${authRoutes.adminQuotations}/${r.quotation.id}`} className="mt-1.5 block text-xs font-semibold text-brand-800 underline-offset-2 hover:underline">
                        {r.quotation.reference} · {quotationStatusLabels[r.quotation.status]}
                      </Link>
                    ) : null}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {data.items.length === 0 ? <p className="px-5 py-10 text-center text-sm text-muted">No RFQs match this view.</p> : null}
        </div>

        {pages > 1 ? (
          <nav aria-label="Pagination" className="mt-6 flex items-center justify-between text-sm">
            {page > 1 ? <Link href={href({ page: String(page - 1) })} className="font-semibold text-brand-800 hover:underline">Previous</Link> : <span />}
            <span className="text-muted">Page {page} of {pages}</span>
            {page < pages ? <Link href={href({ page: String(page + 1) })} className="font-semibold text-brand-800 hover:underline">Next</Link> : <span />}
          </nav>
        ) : null}
      </Container>
    </>
  );
}

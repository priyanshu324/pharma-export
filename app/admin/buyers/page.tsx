import { ExportLink, exportHref } from "@/components/admin/Manage";
import type { Metadata } from "next";
import Link from "next/link";
import { Search } from "lucide-react";
import { Suspense } from "react";

import { PortalHeader } from "@/components/account/PortalHeader";
import { StatusBadge } from "@/components/auth/StatusBadge";
import { PageSkeleton } from "@/components/layout/PageSkeleton";
import { Container } from "@/components/ui/Container";
import { authRoutes, businessCategories, statusLabels } from "@/lib/auth/options";
import { backendGet, requireUser } from "@/lib/auth/server";
import { buyerSearch, readRefine, refineEntries } from "@/lib/ops/search";
import { ListRefine } from "@/components/ops/ListRefine";
import { adminTabs } from "@/lib/portal/server";
import type { AdminBuyerList, VerificationStatus } from "@/lib/auth/types";

export const metadata: Metadata = { title: "Buyer verification", robots: { index: false, follow: false } };

const statuses: VerificationStatus[] = ["pending", "info_requested", "approved", "rejected", "suspended"];
const date = new Intl.DateTimeFormat("en-GB", { dateStyle: "medium" });

export default function BuyersPage({ searchParams }: PageProps<"/admin/buyers">) {
  return (
    <Suspense fallback={<PageSkeleton label="Loading buyer applications…" />}>
      <Buyers searchParams={searchParams} />
    </Suspense>
  );
}

async function Buyers({ searchParams }: { searchParams: PageProps<"/admin/buyers">["searchParams"] }) {
  const me = await requireUser({ next: authRoutes.adminBuyers, staff: true, module: "buyers" });
  const params = await searchParams;
  const pick = (v: string | string[] | undefined) => (Array.isArray(v) ? v[0] : v) ?? "";
  const rawStatus = pick(params.status);
  const status = (statuses as string[]).includes(rawStatus) ? (rawStatus as VerificationStatus) : "";
  const q = pick(params.q).slice(0, 100);
  const refine = readRefine(params, buyerSearch);
  const extra = refineEntries(refine);
  const page = Math.max(1, Math.min(1000, Number.parseInt(pick(params.page), 10) || 1));

  const query = new URLSearchParams({ page: String(page), page_size: "20" });
  if (status) query.set("status", status);
  if (q.trim()) query.set("q", q.trim());
  for (const [k, v] of Object.entries(extra)) query.set(k, v);
  const data = await backendGet<AdminBuyerList>(`/api/admin/buyers?${query}`);
  if (!data) return null;
  const pages = Math.max(1, Math.ceil(data.total / data.page_size));
  const allCount = Object.values(data.status_counts).reduce((sum, n) => sum + (n ?? 0), 0);

  const href = (overrides: Record<string, string>) => {
    const next = new URLSearchParams({ ...(status ? { status } : {}), ...(q ? { q } : {}), ...extra, ...overrides });
    for (const [k, v] of [...next.entries()]) if (!v) next.delete(k);
    const s = next.toString();
    return s ? `${authRoutes.adminBuyers}?${s}` : authRoutes.adminBuyers;
  };

  return (
    <>
      <PortalHeader
        me={me}
        eyebrow="Admin"
        title="Buyer verification"
        tabs={adminTabs(me, "buyers")}
      />
      <Container className="py-10 sm:py-14">
        <div className="mb-4 flex justify-end">
          <ExportLink me={me} module="buyers" href={exportHref("/api/admin/exports/buyers", { status, q, ...extra })} />
        </div>
        <div className="mb-5">
          <ListRefine action={authRoutes.adminBuyers} spec={buyerSearch} refine={refine} keep={{ status, q }} />
        </div>
        <div className="flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
          <nav aria-label="Filter by status" className="-mx-1 overflow-x-auto px-1 pb-1">
            <ul className="flex gap-1.5">
              {[{ value: "", label: "All" }, ...statuses.map((s) => ({ value: s, label: statusLabels[s] }))].map((item) => {
                const count = item.value ? (data.status_counts[item.value as VerificationStatus] ?? 0) : allCount;
                const current = status === item.value;
                return (
                  <li key={item.label}>
                    <Link
                      href={href({ status: item.value, page: "" })}
                      aria-current={current ? "page" : undefined}
                      className={`inline-flex h-9 items-center gap-1.5 whitespace-nowrap rounded-full px-3.5 text-sm font-semibold ring-1 ring-inset transition-colors ${
                        current ? "bg-brand-800 text-white ring-brand-800" : "bg-white text-ink ring-line hover:ring-brand-800/40"
                      }`}
                    >
                      {item.label}
                      <span className={current ? "text-white/75" : "text-muted"}>{count}</span>
                    </Link>
                  </li>
                );
              })}
            </ul>
          </nav>
          <form role="search" action={authRoutes.adminBuyers} className="flex w-full gap-2 lg:w-80">
            {status ? <input type="hidden" name="status" value={status} /> : null}
            {Object.entries(extra).map(([k, v]) => <input key={k} type="hidden" name={k} value={v} />)}
            <label htmlFor="buyer-search" className="sr-only">
              Search by company name or registration number
            </label>
            <input
              id="buyer-search"
              name="q"
              defaultValue={q}
              maxLength={100}
              placeholder="Company or registration no."
              className="h-10 min-w-0 flex-1 rounded-xl border border-line bg-white px-3.5 text-sm shadow-sm focus:border-accent-500 focus:outline-none focus:ring-4 focus:ring-accent-500/15"
            />
            <button type="submit" className="inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-brand-800 text-white hover:bg-brand-900" aria-label="Search">
              <Search className="h-4 w-4" aria-hidden="true" />
            </button>
          </form>
        </div>

        <div className="mt-6 overflow-x-auto rounded-3xl border border-line bg-white shadow-[var(--shadow-card)]">
          <table className="w-full min-w-[720px] text-left text-sm">
            <caption className="sr-only">
              Buyer companies{status ? ` with status ${statusLabels[status]}` : ""}, {data.total} in total
            </caption>
            <thead className="border-b border-line bg-surface text-xs font-semibold uppercase tracking-wider text-muted">
              <tr>
                <th scope="col" className="px-5 py-3">Company</th>
                <th scope="col" className="px-5 py-3">Country</th>
                <th scope="col" className="px-5 py-3">Contact</th>
                <th scope="col" className="px-5 py-3">Documents</th>
                <th scope="col" className="px-5 py-3">Submitted</th>
                <th scope="col" className="px-5 py-3">Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {data.items.map((row) => (
                <tr key={row.id} className="align-top hover:bg-mist/30">
                  <td className="px-5 py-4">
                    <Link href={`${authRoutes.adminBuyers}/${row.id}`} className="font-semibold text-brand-800 underline-offset-2 hover:underline">
                      {row.legal_name}
                    </Link>
                    <span className="block text-xs text-muted">{businessCategories[row.business_category] ?? row.business_category}</span>
                  </td>
                  <td className="px-5 py-4 text-ink">{row.country}</td>
                  <td className="px-5 py-4">
                    {row.contact ? (
                      <>
                        <span className="block text-ink">{row.contact.full_name}</span>
                        <span className="block text-xs text-muted">
                          {row.contact.email}
                          {row.contact.email_verified ? "" : " · email not confirmed"}
                        </span>
                      </>
                    ) : (
                      "—"
                    )}
                  </td>
                  <td className="px-5 py-4 text-ink">{row.document_count}</td>
                  <td className="px-5 py-4 text-ink">{row.submitted_at ? date.format(new Date(row.submitted_at)) : "—"}</td>
                  <td className="px-5 py-4">
                    <StatusBadge status={row.status} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {data.items.length === 0 ? <p className="px-5 py-10 text-center text-sm text-muted">No buyer companies match this view.</p> : null}
        </div>

        {pages > 1 ? (
          <nav aria-label="Pagination" className="mt-6 flex items-center justify-between text-sm">
            {page > 1 ? (
              <Link href={href({ page: String(page - 1) })} className="font-semibold text-brand-800 hover:underline">Previous</Link>
            ) : (
              <span />
            )}
            <span className="text-muted">Page {page} of {pages}</span>
            {page < pages ? (
              <Link href={href({ page: String(page + 1) })} className="font-semibold text-brand-800 hover:underline">Next</Link>
            ) : (
              <span />
            )}
          </nav>
        ) : null}
      </Container>
    </>
  );
}

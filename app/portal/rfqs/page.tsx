import type { Metadata } from "next";
import Link from "next/link";
import { redirect } from "next/navigation";
import { Plus } from "lucide-react";
import { Suspense } from "react";

import { PortalHeader } from "@/components/account/PortalHeader";
import { PageSkeleton } from "@/components/layout/PageSkeleton";
import { PortalLocked } from "@/components/portal/PortalLocked";
import { StatusPill } from "@/components/rfq/Display";
import { Container } from "@/components/ui/Container";
import { authRoutes } from "@/lib/auth/options";
import { backendGet } from "@/lib/auth/server";
import { formatDate, numberFormat } from "@/lib/portal/labels";
import { portalTabs, requirePortal } from "@/lib/portal/server";
import { responseStatusLabels, responseTone, rfqStatusLabels, rfqTones, unitLabels } from "@/lib/rfq/labels";
import type { BuyerRfqList, RfqStatus } from "@/lib/rfq/types";

export const metadata: Metadata = { title: "My requests for quotation", robots: { index: false, follow: false } };

const filters: RfqStatus[] = ["submitted", "under_review", "info_requested", "approved", "quoted", "closed", "rejected", "cancelled"];

export default function RfqsPage({ searchParams }: PageProps<"/portal/rfqs">) {
  return (
    <Suspense fallback={<PageSkeleton label="Loading your requests…" />}>
      <Rfqs searchParams={searchParams} />
    </Suspense>
  );
}

async function Rfqs({ searchParams }: { searchParams: PageProps<"/portal/rfqs">["searchParams"] }) {
  const { me, denied } = await requirePortal(authRoutes.rfqs);
  if (me.user.is_staff) redirect(authRoutes.adminRfqs);
  const params = await searchParams;
  const pick = (v: string | string[] | undefined) => (Array.isArray(v) ? v[0] : v) ?? "";
  const status = (filters as string[]).includes(pick(params.status)) ? (pick(params.status) as RfqStatus) : "";
  const page = Math.max(1, Math.min(500, Number.parseInt(pick(params.page), 10) || 1));
  const query = new URLSearchParams({ page: String(page), page_size: "20", ...(status ? { status } : {}) });
  const data = denied ? null : await backendGet<BuyerRfqList>(`/api/portal/rfqs?${query}`);
  const href = (over: Record<string, string>) => {
    const q = new URLSearchParams({ ...(status ? { status } : {}), ...over });
    for (const [k, v] of [...q.entries()]) if (!v) q.delete(k);
    return q.toString() ? `${authRoutes.rfqs}?${q}` : authRoutes.rfqs;
  };

  return (
    <>
      <PortalHeader me={me} eyebrow="Buyer portal" title="Requests for quotation" tabs={portalTabs(me, "rfqs")} />
      <Container className="py-10 sm:py-14">
        {denied || !data ? (
          <PortalLocked me={me} message={denied ?? "Your requests are not available."} />
        ) : (
          <>
            <div className="flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
              <nav aria-label="Filter by status" className="-mx-1 overflow-x-auto px-1 pb-1">
                <ul className="flex gap-1.5">
                  {[{ value: "", label: "All" }, ...filters.map((s) => ({ value: s, label: rfqStatusLabels[s] }))].map((item) => {
                    const count = item.value
                      ? (data.status_counts[item.value as RfqStatus] ?? 0)
                      : Object.values(data.status_counts).reduce((a, b) => a + (b ?? 0), 0);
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
              {data.can_submit ? (
                <Link
                  href={authRoutes.rfqNew}
                  className="inline-flex h-11 shrink-0 items-center justify-center gap-2 rounded-xl bg-accent-600 px-5 font-semibold text-white shadow-[0_6px_16px_-6px_rgb(11_127_138/0.55)] hover:bg-accent-700"
                >
                  <Plus className="h-4 w-4" aria-hidden="true" /> New request
                </Link>
              ) : null}
            </div>

            <div className="mt-6 overflow-x-auto rounded-3xl border border-line bg-white shadow-[var(--shadow-card)]">
              <table className="w-full min-w-[820px] text-left text-sm">
                <caption className="sr-only">Your requests for quotation, {data.total} in total</caption>
                <thead className="border-b border-line bg-surface text-xs font-semibold uppercase tracking-wider text-muted">
                  <tr>
                    <th scope="col" className="px-5 py-3">Reference</th>
                    <th scope="col" className="px-5 py-3">Submitted</th>
                    <th scope="col" className="px-5 py-3">Products</th>
                    <th scope="col" className="px-5 py-3">Quantity</th>
                    <th scope="col" className="px-5 py-3">Status</th>
                    <th scope="col" className="px-5 py-3">Our response</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-line">
                  {data.items.map((r) => (
                    <tr key={r.id} className="align-top hover:bg-mist/30">
                      <td className="px-5 py-4">
                        <Link href={`${authRoutes.rfqs}/${r.id}`} className="font-semibold text-brand-800 underline-offset-2 hover:underline">
                          {r.reference}
                        </Link>
                        <span className="block text-xs text-muted">To {r.destination_country}</span>
                      </td>
                      <td className="whitespace-nowrap px-5 py-4 text-ink">{formatDate(r.submitted_at)}</td>
                      <td className="px-5 py-4 text-ink">
                        <ul className="space-y-0.5">
                          {r.items.map((i) => (
                            <li key={`${i.name}-${i.strength}`}>
                              {i.name} {i.strength}
                            </li>
                          ))}
                        </ul>
                      </td>
                      <td className="px-5 py-4 text-ink">
                        <ul className="space-y-0.5">
                          {r.items.map((i) => (
                            <li key={`${i.name}-${i.strength}`} className="whitespace-nowrap">
                              {numberFormat.format(i.quantity)} {unitLabels[i.unit] ?? i.unit}
                            </li>
                          ))}
                        </ul>
                      </td>
                      <td className="px-5 py-4">
                        <StatusPill label={rfqStatusLabels[r.status]} tone={rfqTones[r.status]} />
                      </td>
                      <td className="px-5 py-4">
                        <StatusPill label={responseStatusLabels[r.response_status] ?? r.response_status} tone={responseTone(r.response_status)} />
                        {r.quotation ? (
                          <Link href={`${authRoutes.quotations}/${r.quotation.id}`} className="mt-1.5 block text-xs font-semibold text-brand-800 underline-offset-2 hover:underline">
                            View {r.quotation.reference}
                          </Link>
                        ) : null}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {data.items.length === 0 ? (
                <div className="px-5 py-12 text-center text-sm text-muted">
                  <p>{status ? "No requests with this status." : "You have not submitted a request for quotation yet."}</p>
                  {!status && data.can_submit ? (
                    <Link href={authRoutes.rfqNew} className="mt-3 inline-block font-semibold text-brand-800 underline-offset-2 hover:underline">
                      Start your first request
                    </Link>
                  ) : null}
                </div>
              ) : null}
            </div>

            {data.pages > 1 ? (
              <nav aria-label="Pagination" className="mt-6 flex items-center justify-between text-sm">
                {page > 1 ? <Link href={href({ page: String(page - 1) })} className="font-semibold text-brand-800 hover:underline">Previous</Link> : <span />}
                <span className="text-muted">Page {page} of {data.pages}</span>
                {page < data.pages ? <Link href={href({ page: String(page + 1) })} className="font-semibold text-brand-800 hover:underline">Next</Link> : <span />}
              </nav>
            ) : null}
          </>
        )}
      </Container>
    </>
  );
}

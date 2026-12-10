import type { Metadata } from "next";
import Link from "next/link";
import { redirect } from "next/navigation";
import { Suspense } from "react";

import { PortalHeader } from "@/components/account/PortalHeader";
import { PageSkeleton } from "@/components/layout/PageSkeleton";
import { PortalLocked } from "@/components/portal/PortalLocked";
import { StatusPill } from "@/components/rfq/Display";
import { Container } from "@/components/ui/Container";
import { authRoutes } from "@/lib/auth/options";
import { backendGet } from "@/lib/auth/server";
import { formatDate } from "@/lib/portal/labels";
import { portalTabs, requirePortal } from "@/lib/portal/server";
import { quotationStatusLabels, quotationTones } from "@/lib/rfq/labels";
import { formatMoney } from "@/lib/rfq/money";
import type { BuyerQuotationList } from "@/lib/rfq/types";

export const metadata: Metadata = { title: "Quotations", robots: { index: false, follow: false } };

export default function QuotationsPage({ searchParams }: PageProps<"/portal/quotations">) {
  return (
    <Suspense fallback={<PageSkeleton label="Loading your quotations…" />}>
      <Quotations searchParams={searchParams} />
    </Suspense>
  );
}

async function Quotations({ searchParams }: { searchParams: PageProps<"/portal/quotations">["searchParams"] }) {
  const { me, denied } = await requirePortal(authRoutes.quotations);
  if (me.user.is_staff) redirect(authRoutes.adminQuotations);
  const params = await searchParams;
  const rawPage = Array.isArray(params.page) ? params.page[0] : params.page;
  const page = Math.max(1, Math.min(500, Number.parseInt(rawPage ?? "", 10) || 1));
  const data = denied ? null : await backendGet<BuyerQuotationList>(`/api/portal/quotations?page=${page}&page_size=20`);

  return (
    <>
      <PortalHeader me={me} eyebrow="Buyer portal" title="Quotations" tabs={portalTabs(me, "quotations")} />
      <Container className="py-10 sm:py-14">
        {denied || !data ? (
          <PortalLocked me={me} message={denied ?? "Your quotations are not available."} />
        ) : (
          <>
            <div className="overflow-x-auto rounded-3xl border border-line bg-white shadow-[var(--shadow-card)]">
              <table className="w-full min-w-[760px] text-left text-sm">
                <caption className="sr-only">Quotations for your company, {data.total} in total</caption>
                <thead className="border-b border-line bg-surface text-xs font-semibold uppercase tracking-wider text-muted">
                  <tr>
                    <th scope="col" className="px-5 py-3">Quotation</th>
                    <th scope="col" className="px-5 py-3">For RFQ</th>
                    <th scope="col" className="px-5 py-3">Issued</th>
                    <th scope="col" className="px-5 py-3">Valid until</th>
                    <th scope="col" className="px-5 py-3 text-right">Total</th>
                    <th scope="col" className="px-5 py-3">Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-line">
                  {data.items.map((q) => (
                    <tr key={q.id} className="align-top hover:bg-mist/30">
                      <td className="px-5 py-4">
                        <Link href={`${authRoutes.quotations}/${q.id}`} className="font-semibold text-brand-800 underline-offset-2 hover:underline">
                          {q.reference}
                        </Link>
                        <span className="block text-xs text-muted">
                          Revision {q.revision} · {q.line_count} {q.line_count === 1 ? "product" : "products"}
                        </span>
                      </td>
                      <td className="px-5 py-4 text-ink">{q.rfq_reference ?? "—"}</td>
                      <td className="whitespace-nowrap px-5 py-4 text-ink">{formatDate(q.sent_at)}</td>
                      <td className="whitespace-nowrap px-5 py-4 text-ink">{formatDate(q.valid_until)}</td>
                      <td className="whitespace-nowrap px-5 py-4 text-right font-semibold text-ink">{formatMoney(q.total, q.currency)}</td>
                      <td className="px-5 py-4">
                        <StatusPill label={quotationStatusLabels[q.status]} tone={quotationTones[q.status]} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {data.items.length === 0 ? (
                <p className="px-5 py-12 text-center text-sm text-muted">
                  No quotations yet. When our team sends a quotation for one of your{" "}
                  <Link href={authRoutes.rfqs} className="font-semibold text-brand-800 underline-offset-2 hover:underline">requests</Link>, it appears here.
                </p>
              ) : null}
            </div>
            {data.pages > 1 ? (
              <nav aria-label="Pagination" className="mt-6 flex items-center justify-between text-sm">
                {page > 1 ? <Link href={`${authRoutes.quotations}?page=${page - 1}`} className="font-semibold text-brand-800 hover:underline">Previous</Link> : <span />}
                <span className="text-muted">Page {page} of {data.pages}</span>
                {page < data.pages ? <Link href={`${authRoutes.quotations}?page=${page + 1}`} className="font-semibold text-brand-800 hover:underline">Next</Link> : <span />}
              </nav>
            ) : null}
          </>
        )}
      </Container>
    </>
  );
}

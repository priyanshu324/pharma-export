import type { Metadata } from "next";
import { redirect } from "next/navigation";
import { Suspense } from "react";

import { BuyerFrame, Pager, RowLink, SimpleTable, pageOf } from "@/components/admin/Kit";
import { PageSkeleton } from "@/components/layout/PageSkeleton";
import { StatusPill } from "@/components/rfq/Display";
import { Notice } from "@/components/ui/Notice";
import { authRoutes } from "@/lib/auth/options";
import { backendGet } from "@/lib/auth/server";
import { paymentMethodLabels, paymentStatusLabels, paymentTone } from "@/lib/ops/labels";
import type { Paged, Payment } from "@/lib/ops/types";
import { formatDate } from "@/lib/portal/labels";
import { requirePortal } from "@/lib/portal/server";
import { formatMoney } from "@/lib/rfq/money";

export const metadata: Metadata = { title: "Payments", robots: { index: false, follow: false } };

export default function PaymentsPage({ searchParams }: PageProps<"/portal/payments">) {
  return (
    <Suspense fallback={<PageSkeleton label="Loading your payments…" />}>
      <Payments searchParams={searchParams} />
    </Suspense>
  );
}

async function Payments({ searchParams }: { searchParams: PageProps<"/portal/payments">["searchParams"] }) {
  const { me, denied } = await requirePortal(authRoutes.payments);
  if (me.user.is_staff) redirect(authRoutes.adminPayments);
  const page = pageOf((await searchParams).page);
  const data = denied ? null : await backendGet<Paged<Payment>>(`/api/portal/payments?page=${page}`);
  return (
    <BuyerFrame me={me} section="payments" title="Payments" denied={denied}>
      {data ? (
        <>
          <Notice className="mb-6">To report a new payment, open the order it pays. A payment counts once our finance team has confirmed it with the bank.</Notice>
          <SimpleTable
            rows={data.items}
            caption={`Your payments, ${data.total} in total`}
            empty="No payments yet."
            columns={[
              { header: "Payment", cell: (p) => <RowLink href={`${authRoutes.orders}/${p.order.id}`} sub={`Order ${p.order.reference}`}>{p.reference}</RowLink> },
              { header: "Paid on", cell: (p) => formatDate(p.payment_date) },
              { header: "Method", cell: (p) => <>{paymentMethodLabels[p.method]}<span className="block text-xs text-muted">{p.transaction_reference}</span></> },
              { header: "Amount", align: "right", cell: (p) => formatMoney(p.amount, p.currency) },
              { header: "Confirmed", cell: (p) => (p.received_on ? `Received ${formatDate(p.received_on)}` : "—") },
              { header: "Status", cell: (p) => <StatusPill label={paymentStatusLabels[p.status]} tone={paymentTone(p.status)} /> },
            ]}
          />
          <Pager page={page} pages={data.pages ?? 1} href={(p) => `${authRoutes.payments}?page=${p}`} />
        </>
      ) : null}
    </BuyerFrame>
  );
}

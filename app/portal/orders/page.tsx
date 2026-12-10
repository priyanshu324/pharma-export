import type { Metadata } from "next";
import { redirect } from "next/navigation";
import { Suspense } from "react";

import { BuyerFrame, Pager, RowLink, SimpleTable, pageOf } from "@/components/admin/Kit";
import { PageSkeleton } from "@/components/layout/PageSkeleton";
import { StatusPill } from "@/components/rfq/Display";
import { authRoutes } from "@/lib/auth/options";
import { backendGet } from "@/lib/auth/server";
import { buyerOrderStatus, orderTone, paymentSummaryLabels } from "@/lib/ops/labels";
import type { OrderRow, Paged } from "@/lib/ops/types";
import { formatDate } from "@/lib/portal/labels";
import { requirePortal } from "@/lib/portal/server";
import { formatMoney } from "@/lib/rfq/money";

export const metadata: Metadata = { title: "Orders", robots: { index: false, follow: false } };

export default function OrdersPage({ searchParams }: PageProps<"/portal/orders">) {
  return (
    <Suspense fallback={<PageSkeleton label="Loading your orders…" />}>
      <Orders searchParams={searchParams} />
    </Suspense>
  );
}

async function Orders({ searchParams }: { searchParams: PageProps<"/portal/orders">["searchParams"] }) {
  const { me, denied } = await requirePortal(authRoutes.orders);
  if (me.user.is_staff) redirect(authRoutes.adminOrders);
  const page = pageOf((await searchParams).page);
  const data = denied ? null : await backendGet<Paged<OrderRow>>(`/api/portal/orders?page=${page}`);
  return (
    <BuyerFrame me={me} section="orders" title="Orders" denied={denied}>
      {data ? (
        <>
          <SimpleTable
            rows={data.items}
            caption={`Your orders, ${data.total} in total`}
            empty="No orders yet. When you accept a quotation, our team turns it into an order here."
            columns={[
              { header: "Order", cell: (o) => <RowLink href={`${authRoutes.orders}/${o.id}`} sub={o.quotation_reference ? `From ${o.quotation_reference}` : undefined}>{o.reference}</RowLink> },
              { header: "Placed", cell: (o) => formatDate(o.created_at) },
              { header: "Total", align: "right", cell: (o) => formatMoney(o.total, o.currency) },
              { header: "Payment", cell: (o) => paymentSummaryLabels[o.payment_status ?? ""] ?? "—" },
              { header: "Status", cell: (o) => <StatusPill label={buyerOrderStatus(o.status)} tone={orderTone(o.status)} /> },
            ]}
          />
          <Pager page={page} pages={data.pages ?? 1} href={(p) => `${authRoutes.orders}?page=${p}`} />
        </>
      ) : null}
    </BuyerFrame>
  );
}

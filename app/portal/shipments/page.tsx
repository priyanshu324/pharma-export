import type { Metadata } from "next";
import { redirect } from "next/navigation";
import { Suspense } from "react";

import { BuyerFrame, Pager, RowLink, SimpleTable, pageOf } from "@/components/admin/Kit";
import { PageSkeleton } from "@/components/layout/PageSkeleton";
import { StatusPill } from "@/components/rfq/Display";
import { authRoutes } from "@/lib/auth/options";
import { backendGet } from "@/lib/auth/server";
import { shipmentStatusLabels, shipmentTone } from "@/lib/ops/labels";
import type { Paged, Shipment } from "@/lib/ops/types";
import { formatDate } from "@/lib/portal/labels";
import { requirePortal } from "@/lib/portal/server";

export const metadata: Metadata = { title: "Shipments", robots: { index: false, follow: false } };

export default function ShipmentsPage({ searchParams }: PageProps<"/portal/shipments">) {
  return (
    <Suspense fallback={<PageSkeleton label="Loading your shipments…" />}>
      <Shipments searchParams={searchParams} />
    </Suspense>
  );
}

async function Shipments({ searchParams }: { searchParams: PageProps<"/portal/shipments">["searchParams"] }) {
  const { me, denied } = await requirePortal(authRoutes.shipments);
  if (me.user.is_staff) redirect(authRoutes.adminShipments);
  const page = pageOf((await searchParams).page);
  const data = denied ? null : await backendGet<Paged<Shipment>>(`/api/portal/shipments?page=${page}`);
  return (
    <BuyerFrame me={me} section="shipments" title="Shipments" denied={denied}>
      {data ? (
        <>
          <SimpleTable
            rows={data.items}
            caption={`Your shipments, ${data.total} in total`}
            empty="No shipments yet. Shipments appear here once an approved order is being prepared."
            columns={[
              { header: "Shipment", cell: (s) => <RowLink href={`${authRoutes.shipments}/${s.id}`} sub={`Order ${s.order.reference}`}>{s.reference}</RowLink> },
              { header: "Destination", cell: (s) => [s.destination.location, s.destination.country].filter(Boolean).join(", ") },
              { header: "Carrier", cell: (s) => <>{s.carrier ?? "—"}{s.tracking_reference ? <span className="block text-xs text-muted">{s.tracking_reference}</span> : null}</> },
              { header: "Dispatched", cell: (s) => formatDate(s.dispatch_date) },
              { header: "Estimated arrival", cell: (s) => formatDate(s.eta) },
              { header: "Status", cell: (s) => <StatusPill label={shipmentStatusLabels[s.status]} tone={shipmentTone(s.status)} /> },
            ]}
          />
          <Pager page={page} pages={data.pages ?? 1} href={(p) => `${authRoutes.shipments}?page=${p}`} />
        </>
      ) : null}
    </BuyerFrame>
  );
}

import type { Metadata } from "next";
import Link from "next/link";
import { notFound, redirect } from "next/navigation";
import { ArrowLeft } from "lucide-react";
import { Suspense } from "react";

import { DetailList, Panel } from "@/components/account/PortalHeader";
import { BuyerFrame, SimpleTable } from "@/components/admin/Kit";
import { PageSkeleton } from "@/components/layout/PageSkeleton";
import { DocumentList, StatusPill, Timeline } from "@/components/rfq/Display";
import { authRoutes } from "@/lib/auth/options";
import { shipmentStatusLabels, shipmentTone, shippingMethodLabels } from "@/lib/ops/labels";
import type { Shipment } from "@/lib/ops/types";
import { formatDate, formatDateTime, numberFormat } from "@/lib/portal/labels";
import { portalGet, requirePortal } from "@/lib/portal/server";
import { unitLabels } from "@/lib/rfq/labels";

export const metadata: Metadata = { title: "Shipment", robots: { index: false, follow: false } };
export const instant = false;

export default function ShipmentPage({ params }: PageProps<"/portal/shipments/[id]">) {
  return (
    <Suspense fallback={<PageSkeleton label="Loading the shipment…" />}>
      <ShipmentView params={params} />
    </Suspense>
  );
}

async function ShipmentView({ params }: { params: PageProps<"/portal/shipments/[id]">["params"] }) {
  const { id } = await params;
  const { me, denied } = await requirePortal(`${authRoutes.shipments}/${id}`);
  if (me.user.is_staff) redirect(`${authRoutes.adminShipments}/${id}`);
  const data = denied ? null : await portalGet<{ shipment: Shipment }>(`/api/portal/shipments/${encodeURIComponent(id)}`);
  if (!denied && !data) notFound();
  const s = data?.shipment;
  return (
    <BuyerFrame
      me={me}
      section="shipments"
      eyebrow="Shipment"
      title={s?.reference ?? "Shipment"}
      denied={denied}
      header={s ? <div className="mt-4"><StatusPill label={shipmentStatusLabels[s.status]} tone={shipmentTone(s.status)} /></div> : null}
    >
      {s ? (
        <>
          <Link href={authRoutes.shipments} className="inline-flex items-center gap-1.5 text-sm font-semibold text-brand-800 hover:underline">
            <ArrowLeft className="h-4 w-4" aria-hidden="true" /> Back to shipments
          </Link>
          <div className="mt-6 grid gap-6 lg:grid-cols-12">
            <div className="min-w-0 space-y-6 lg:col-span-8">
              <Panel title="Tracking" id="tracking">
                <Timeline entries={s.events.map((e) => ({ label: shipmentStatusLabels[e.status], at: e.at, note: [e.location, e.note].filter(Boolean).join(" · ") || null }))} />
              </Panel>
              <Panel title="Contents" id="contents">
                <SimpleTable
                  rows={s.lines}
                  minWidth={480}
                  caption="Products and batches in this shipment"
                  empty="No lines."
                  columns={[
                    { header: "Product", cell: (l) => `${l.product.name} ${l.product.strength}` },
                    { header: "Batch", cell: (l) => <>{l.batch_number}<span className="block text-xs text-muted">Expires {formatDate(l.expiry_date)}</span></> },
                    { header: "Quantity", align: "right", cell: (l) => `${numberFormat.format(l.quantity)} ${unitLabels[l.unit] ?? l.unit}` },
                  ]}
                />
              </Panel>
            </div>
            <aside className="min-w-0 space-y-6 lg:col-span-4">
              <Panel title="Details" id="details">
                <DetailList
                  rows={[
                    ["Order", <Link key="o" href={`${authRoutes.orders}/${s.order.id}`} className="font-semibold text-brand-800 hover:underline">{s.order.reference}</Link>],
                    ["Destination", [s.destination.location, s.destination.country].filter(Boolean).join(", ")],
                    ["Method", s.shipping_method ? shippingMethodLabels[s.shipping_method] : null],
                    ["Carrier", s.carrier],
                    ["Tracking", s.tracking_reference],
                    ["Dispatched", formatDate(s.dispatch_date)],
                    ["Estimated arrival", formatDate(s.eta)],
                    ["Delivered", s.delivered_at ? formatDateTime(s.delivered_at) : null],
                    ["Delay", s.delay_reason],
                  ]}
                />
              </Panel>
              <Panel title="Shipping documents" id="documents">
                <DocumentList documents={s.documents} hrefBase={`/api/portal/shipments/${s.id}/documents`} />
              </Panel>
            </aside>
          </div>
        </>
      ) : null}
    </BuyerFrame>
  );
}

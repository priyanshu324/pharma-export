import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { ArrowLeft, FileText } from "lucide-react";
import { Suspense } from "react";

import { DetailList, Panel, PortalHeader } from "@/components/account/PortalHeader";
import { PageSkeleton } from "@/components/layout/PageSkeleton";
import { PortalLocked } from "@/components/portal/PortalLocked";
import { Container } from "@/components/ui/Container";
import { Notice } from "@/components/ui/Notice";
import type { PortalBatchDetail } from "@/lib/auth/types";
import { documentAvailabilityLabels, documentLabel, formatDate, formatDateTime, numberFormat } from "@/lib/portal/labels";
import { portalGet, portalTabs, requirePortal } from "@/lib/portal/server";

export const metadata: Metadata = { title: "Batch details", robots: { index: false, follow: false } };

/** Signed-in page with an id known only at request time: rendered per request. */
export const instant = false;

const availabilityTone: Record<string, string> = {
  available: "bg-emerald-50 text-emerald-900 ring-emerald-300",
  on_request: "bg-brand-50 text-brand-900 ring-brand-800/20",
  pending: "bg-amber-50 text-amber-900 ring-amber-300/70",
};

export default function BatchPage({ params }: PageProps<"/portal/batches/[id]">) {
  return (
    <Suspense fallback={<PageSkeleton label="Loading the batch…" />}>
      <Batch params={params} />
    </Suspense>
  );
}

async function Batch({ params }: { params: PageProps<"/portal/batches/[id]">["params"] }) {
  const { id } = await params;
  const { me, denied } = await requirePortal(`/portal/batches/${id}`);
  if (denied) {
    return (
      <>
        <PortalHeader me={me} eyebrow="Buyer portal" title="Batch details" tabs={portalTabs(me, "catalogue")} />
        <Container className="py-10 sm:py-14">
          <PortalLocked me={me} message={denied} />
        </Container>
      </>
    );
  }
  // Batches the buyer may not see (other markets, unreleased, expired, sold out) look exactly like unknown ids.
  const data = await portalGet<{ batch: PortalBatchDetail }>(`/api/portal/batches/${encodeURIComponent(id)}`);
  if (!data) notFound();
  const b = data.batch;

  return (
    <>
      <PortalHeader me={me} eyebrow="Batch details" title={b.batch_number} tabs={portalTabs(me, "catalogue")}>
        <p className="mt-2 text-base text-muted">
          {b.product.name} {b.product.strength} · {b.product.dosage_form}
        </p>
      </PortalHeader>
      <Container className="py-8 sm:py-12">
        <Link
          href={`/portal/products/${b.product.id}`}
          className="inline-flex items-center gap-1.5 text-sm font-semibold text-brand-800 underline-offset-2 hover:underline"
        >
          <ArrowLeft className="h-4 w-4" aria-hidden="true" /> Back to {b.product.name}
        </Link>
        {b.is_demo ? (
          <Notice tone="demo" className="mt-5">
            Demonstration batch: the batch number, dates and quantity are placeholders for testing the portal.
          </Notice>
        ) : null}

        <div className="mt-6 grid gap-6 lg:grid-cols-12">
          <div className="min-w-0 space-y-6 lg:col-span-8">
            <Panel title="Batch information" id="batch">
              <DetailList
                rows={[
                  ["Batch number", b.batch_number],
                  ["Product", `${b.product.name} ${b.product.strength} (${b.product.generic_name})`],
                  ["Manufacturing date", formatDate(b.manufacturing_date)],
                  ["Expiry date", formatDate(b.expiry_date)],
                  ["Remaining shelf life", `${numberFormat.format(b.shelf_life_remaining_days)} days`],
                  ["Storage requirements", b.storage_conditions],
                  ["Packaging", b.packaging],
                ]}
              />
            </Panel>
          </div>
          <aside className="min-w-0 space-y-6 lg:col-span-4" aria-label="Availability and documents">
            <Panel title="Available quantity" id="quantity">
              <p className="text-3xl font-extrabold tracking-tight text-brand-900">
                {numberFormat.format(b.quantity_available)} <span className="text-lg font-semibold text-muted">{b.unit}</span>
              </p>
              <p className="mt-2 text-xs text-muted">Unallocated stock as of {formatDateTime(b.checked_at)}. Confirmed only on quotation.</p>
            </Panel>
            <Panel title="Batch documentation" id="documents">
              {b.documents.length ? (
                <ul className="space-y-3 text-sm">
                  {b.documents.map((d) => (
                    <li key={d.type} className="flex items-center justify-between gap-3">
                      <span className="flex min-w-0 items-center gap-2 text-ink">
                        <FileText className="h-4 w-4 shrink-0 text-accent-600" aria-hidden="true" />
                        {documentLabel(d.type)}
                      </span>
                      <span className={`shrink-0 rounded-full px-2.5 py-0.5 text-xs font-semibold ring-1 ring-inset ${availabilityTone[d.availability]}`}>
                        {documentAvailabilityLabels[d.availability]}
                      </span>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="text-sm text-muted">No documents listed for this batch.</p>
              )}
              <p className="mt-4 text-xs text-muted">Copies are shared with your quotation.</p>
            </Panel>
          </aside>
        </div>
      </Container>
    </>
  );
}

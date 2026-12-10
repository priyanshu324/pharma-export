import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { ArrowLeft, ArrowRight, CircleSlash, FileText, Info } from "lucide-react";
import { Suspense } from "react";

import { DetailList, Panel, PortalHeader } from "@/components/account/PortalHeader";
import { PageSkeleton } from "@/components/layout/PageSkeleton";
import { PortalLocked } from "@/components/portal/PortalLocked";
import { Container } from "@/components/ui/Container";
import { Notice } from "@/components/ui/Notice";
import { authRoutes } from "@/lib/auth/options";
import type { PortalProductDetail } from "@/lib/auth/types";
import { categoryLabel, documentLabel, formatDate, numberFormat } from "@/lib/portal/labels";
import { portalGet, portalTabs, requirePortal } from "@/lib/portal/server";

export const metadata: Metadata = { title: "Product", robots: { index: false, follow: false } };

/** Signed-in page with an id known only at request time: rendered per request. */
export const instant = false;

export default function ProductPage({ params }: PageProps<"/portal/products/[id]">) {
  return (
    <Suspense fallback={<PageSkeleton label="Loading the product…" />}>
      <Product params={params} />
    </Suspense>
  );
}

async function Product({ params }: { params: PageProps<"/portal/products/[id]">["params"] }) {
  const { id } = await params;
  const { me, denied } = await requirePortal(`/portal/products/${id}`);
  if (denied) {
    return (
      <>
        <PortalHeader me={me} eyebrow="Buyer portal" title="Product" tabs={portalTabs(me, "catalogue")} />
        <Container className="py-10 sm:py-14">
          <PortalLocked me={me} message={denied} />
        </Container>
      </>
    );
  }
  const data = await portalGet<{ product: PortalProductDetail; your_market: string | null }>(`/api/portal/products/${encodeURIComponent(id)}`);
  if (!data) notFound();
  const { product: p, your_market: market } = data;

  return (
    <>
      <PortalHeader me={me} eyebrow={categoryLabel(p.category)} title={`${p.name} ${p.strength}`} tabs={portalTabs(me, "catalogue")}>
        <p className="mt-2 text-base text-muted">{p.generic_name}</p>
      </PortalHeader>
      <Container className="py-8 sm:py-12">
        <Link href={authRoutes.catalogue} className="inline-flex items-center gap-1.5 text-sm font-semibold text-brand-800 underline-offset-2 hover:underline">
          <ArrowLeft className="h-4 w-4" aria-hidden="true" /> Back to the catalogue
        </Link>
        {p.is_demo ? (
          <Notice tone="demo" className="mt-5">
            Demonstration record: manufacturer, batches and quantities are placeholders, not current availability.
          </Notice>
        ) : null}

        <div className="mt-6 grid gap-6 lg:grid-cols-12">
          <div className="min-w-0 space-y-6 lg:col-span-8">
            <Panel title="Product information" id="information">
              <p className="mb-5 text-sm leading-relaxed text-ink">{p.description}</p>
              <DetailList
                rows={[
                  ["Product name", p.name],
                  ["Generic name", p.generic_name],
                  ["Strength", p.strength],
                  ["Dosage form", p.dosage_form],
                  ["Therapeutic category", p.therapeutic_category],
                  ["Packaging", p.packaging],
                  ["Storage", p.storage],
                  ["Manufacturer", p.manufacturer ? `${p.manufacturer.name} (${p.manufacturer.country})` : "Disclosed on request"],
                ]}
              />
            </Panel>

            <Panel
              title="Available batches"
              id="batches"
              description={
                p.batch_access === "granted" ? "Released, in-date batches you can request. Quantities exclude stock already allocated." : undefined
              }
            >
              {p.batch_access === "not_eligible" ? (
                <p className="flex items-start gap-2 text-sm text-amber-950">
                  <CircleSlash className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
                  This product is not offered for {market ?? "your market"}, so batch information is not shown.
                </p>
              ) : p.batches.length ? (
                <div className="-mx-5 overflow-x-auto sm:mx-0">
                  <table className="w-full min-w-[520px] text-left text-sm">
                    <caption className="sr-only">Available batches of {p.name}</caption>
                    <thead className="border-b border-line text-xs font-semibold uppercase tracking-wider text-muted">
                      <tr>
                        <th scope="col" className="px-5 py-2.5 sm:px-3">Batch</th>
                        <th scope="col" className="px-3 py-2.5">Manufactured</th>
                        <th scope="col" className="px-3 py-2.5">Expiry</th>
                        <th scope="col" className="px-3 py-2.5 text-right">Available</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-line">
                      {p.batches.map((b) => (
                        <tr key={b.id}>
                          <td className="px-5 py-3 sm:px-3">
                            <Link href={`/portal/batches/${b.id}`} className="font-semibold text-brand-800 underline-offset-2 hover:underline">
                              {b.batch_number}
                            </Link>
                          </td>
                          <td className="px-3 py-3 text-ink">{formatDate(b.manufacturing_date)}</td>
                          <td className="px-3 py-3 text-ink">{formatDate(b.expiry_date)}</td>
                          <td className="px-3 py-3 text-right text-ink">
                            {numberFormat.format(b.quantity_available)} {b.unit}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <p className="text-sm text-muted">No released batches are available for your market at the moment.</p>
              )}
            </Panel>
          </div>

          <aside className="min-w-0 space-y-6 lg:col-span-4" aria-label="Eligibility, documents and quotation">
            <Panel title="Country eligibility" id="eligibility">
              <ul className="flex flex-wrap gap-2">
                {p.eligible_countries.map((c) => (
                  <li key={c} className="rounded-full bg-mist px-3 py-1 text-sm font-semibold text-brand-900">
                    {c}
                    {c === market ? <span className="font-normal text-muted"> · your market</span> : null}
                  </li>
                ))}
              </ul>
              {p.eligible_for_you === false ? <p className="mt-3 text-sm text-amber-950">Not currently offered for {market ?? "your market"}.</p> : null}
            </Panel>

            <Panel title="Documentation" id="documentation" description="Shared with quotations, subject to manufacturer availability.">
              <ul className="space-y-2 text-sm">
                {p.documentation.map((d) => (
                  <li key={d} className="flex items-center gap-2 text-ink">
                    <FileText className="h-4 w-4 shrink-0 text-accent-600" aria-hidden="true" />
                    {documentLabel(d)}
                  </li>
                ))}
              </ul>
            </Panel>

            <Panel title="Request a quotation" id="rfq">
              <p className="text-sm leading-relaxed text-muted">
                {p.eligible_for_you === false
                  ? `Not offered for ${market ?? "your market"}; you can still request it for a market where it is offered.`
                  : "Send a request for quotation with this product selected. Our sales team replies in the portal."}
              </p>
              <Link
                href={`${authRoutes.rfqNew}?product=${p.id}`}
                className="mt-4 inline-flex h-12 w-full items-center justify-center gap-2 rounded-xl bg-accent-600 px-6 font-semibold text-white shadow-[0_6px_16px_-6px_rgb(11_127_138/0.55)] hover:bg-accent-700"
              >
                Request a quotation <ArrowRight className="h-4 w-4" aria-hidden="true" />
              </Link>
              <p className="mt-3 flex items-start gap-2 text-xs text-muted">
                <Info className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                Prices are never shown in the catalogue; they are quoted per request.
              </p>
            </Panel>
          </aside>
        </div>
      </Container>
    </>
  );
}

import type { Metadata } from "next";
import Link from "next/link";
import { notFound, redirect } from "next/navigation";
import { ArrowLeft, ArrowRight } from "lucide-react";
import { Suspense } from "react";

import { DetailList, Panel, PortalHeader } from "@/components/account/PortalHeader";
import { FormAlert } from "@/components/auth/ui";
import { PageSkeleton } from "@/components/layout/PageSkeleton";
import { PortalLocked } from "@/components/portal/PortalLocked";
import { CancelRfq, RespondToRfq } from "@/components/rfq/BuyerActions";
import { Conversation, DocumentList, StatusPill, Timeline } from "@/components/rfq/Display";
import { Container } from "@/components/ui/Container";
import { authRoutes } from "@/lib/auth/options";
import { formatDate, numberFormat } from "@/lib/portal/labels";
import { portalGet, portalTabs, requirePortal } from "@/lib/portal/server";
import { incotermLabels, quotationStatusLabels, responseStatusLabels, responseTone, rfqStatusLabels, unitLabels } from "@/lib/rfq/labels";
import type { BuyerRfqDetail } from "@/lib/rfq/types";

export const metadata: Metadata = { title: "Request for quotation", robots: { index: false, follow: false } };

/** Signed-in page with an id known only at request time: rendered per request. */
export const instant = false;

const RFQ_DOCUMENT_TYPES = ["tender_document", "import_permit", "product_specification", "purchase_requisition", "other"];

export default function RfqPage({ params, searchParams }: PageProps<"/portal/rfqs/[id]">) {
  return (
    <Suspense fallback={<PageSkeleton label="Loading the request…" />}>
      <Rfq params={params} searchParams={searchParams} />
    </Suspense>
  );
}

async function Rfq({ params, searchParams }: Pick<PageProps<"/portal/rfqs/[id]">, "params" | "searchParams">) {
  const { id } = await params;
  const submitted = (await searchParams).submitted === "1";
  const { me, denied } = await requirePortal(`${authRoutes.rfqs}/${id}`);
  if (me.user.is_staff) redirect(`${authRoutes.adminRfqs}/${id}`);
  if (denied) {
    return (
      <>
        <PortalHeader me={me} eyebrow="Buyer portal" title="Request for quotation" tabs={portalTabs(me, "rfqs")} />
        <Container className="py-10 sm:py-14">
          <PortalLocked me={me} message={denied} />
        </Container>
      </>
    );
  }
  const data = await portalGet<{ rfq: BuyerRfqDetail }>(`/api/portal/rfqs/${encodeURIComponent(id)}`);
  if (!data) notFound();
  const r = data.rfq;

  return (
    <>
      <PortalHeader me={me} eyebrow="Request for quotation" title={r.reference} tabs={portalTabs(me, "rfqs")}>
        <div className="mt-4 flex flex-wrap items-center gap-3 text-sm">
          <StatusPill label={responseStatusLabels[r.response_status] ?? r.response_status} tone={responseTone(r.response_status)} />
          <span className="text-muted">Submitted {formatDate(r.submitted_at)} · {rfqStatusLabels[r.status]}</span>
        </div>
      </PortalHeader>
      <Container className="py-8 sm:py-12">
        <Link href={authRoutes.rfqs} className="inline-flex items-center gap-1.5 text-sm font-semibold text-brand-800 underline-offset-2 hover:underline">
          <ArrowLeft className="h-4 w-4" aria-hidden="true" /> Back to my RFQs
        </Link>
        {submitted ? (
          <div className="mt-5">
            <FormAlert tone="success" title={`Thank you. ${r.reference} was submitted.`}>
              <p>Our sales team reviews your request and replies here. We also sent a confirmation by email.</p>
            </FormAlert>
          </div>
        ) : null}

        <div className="mt-6 grid gap-6 lg:grid-cols-12">
          <div className="min-w-0 space-y-6 lg:col-span-8">
            {r.quotation ? (
              <Panel title="Your quotation" id="quotation">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <p className="text-sm text-ink">
                    <strong>{r.quotation.reference}</strong> · {quotationStatusLabels[r.quotation.status]}
                  </p>
                  <Link
                    href={`${authRoutes.quotations}/${r.quotation.id}`}
                    className="inline-flex h-11 items-center gap-2 rounded-xl bg-accent-600 px-5 text-sm font-semibold text-white hover:bg-accent-700"
                  >
                    Open quotation <ArrowRight className="h-4 w-4" aria-hidden="true" />
                  </Link>
                </div>
              </Panel>
            ) : null}

            {r.allowed_actions.includes("respond") ? (
              <Panel title="Our team needs more information" id="respond" description="Reply below. Your request goes back to our sales team as soon as you send it.">
                <RespondToRfq rfqId={r.id} documentTypes={RFQ_DOCUMENT_TYPES} />
              </Panel>
            ) : null}

            <Panel title="Requested products" id="items">
              <div className="-mx-5 overflow-x-auto sm:mx-0">
                <table className="w-full min-w-[560px] text-left text-sm">
                  <caption className="sr-only">Products in {r.reference}</caption>
                  <thead className="border-b border-line text-xs font-semibold uppercase tracking-wider text-muted">
                    <tr>
                      <th scope="col" className="px-5 py-2.5 sm:px-3">Product</th>
                      <th scope="col" className="px-3 py-2.5">Packaging</th>
                      <th scope="col" className="px-3 py-2.5 text-right">Quantity</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-line">
                    {r.items.map((i) => (
                      <tr key={i.product_id} className="align-top">
                        <td className="px-5 py-3 sm:px-3">
                          <p className="font-semibold text-ink">{i.product.name} {i.product.strength}</p>
                          <p className="text-xs text-muted">{i.product.generic_name} · {i.product.dosage_form}</p>
                          {i.notes ? <p className="mt-1 text-xs text-ink">{i.notes}</p> : null}
                        </td>
                        <td className="px-3 py-3 text-ink">{i.packaging}</td>
                        <td className="whitespace-nowrap px-3 py-3 text-right text-ink">
                          {numberFormat.format(i.quantity)} {unitLabels[i.unit] ?? i.unit}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Panel>

            <Panel title="Messages" id="messages">
              <Conversation messages={r.messages} viewer="buyer" empty="No messages yet. If our team needs anything, their message appears here." />
            </Panel>
          </div>

          <aside className="min-w-0 space-y-6 lg:col-span-4" aria-label="Delivery, documents and history">
            <Panel title="Delivery" id="delivery">
              <DetailList
                rows={[
                  ["Destination", r.destination_country],
                  ["Delivery point", r.delivery_location],
                  ["Required by", r.required_by ? formatDate(r.required_by) : "No date given"],
                  ["Incoterms® rule", r.preferred_incoterm ? incotermLabels[r.preferred_incoterm] : "No preference"],
                  ["Your reference", r.buyer_reference],
                ]}
              />
              {r.delivery_requirements ? <p className="mt-4 whitespace-pre-line text-sm text-ink">{r.delivery_requirements}</p> : null}
            </Panel>
            <Panel title="Documents" id="documents">
              <DocumentList documents={r.documents} hrefBase={`/api/portal/rfqs/${r.id}/documents`} />
            </Panel>
            <Panel title="History" id="history">
              <Timeline entries={[...r.history].reverse().map((h) => ({ label: rfqStatusLabels[h.status], at: h.at, note: h.note }))} />
              {r.allowed_actions.includes("cancel") ? (
                <div className="mt-6 border-t border-line pt-5">
                  <CancelRfq rfqId={r.id} />
                </div>
              ) : null}
            </Panel>
          </aside>
        </div>
      </Container>
    </>
  );
}

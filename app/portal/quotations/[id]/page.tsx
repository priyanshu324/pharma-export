import type { Metadata } from "next";
import Link from "next/link";
import { notFound, redirect } from "next/navigation";
import { ArrowLeft, Clock } from "lucide-react";
import { Suspense } from "react";

import { Panel, PortalHeader } from "@/components/account/PortalHeader";
import { PageSkeleton } from "@/components/layout/PageSkeleton";
import { PortalLocked } from "@/components/portal/PortalLocked";
import { QuotationResponse } from "@/components/rfq/BuyerActions";
import { Conversation, StatusPill, Timeline } from "@/components/rfq/Display";
import { PrintButton } from "@/components/rfq/PrintButton";
import { QuotationDocument } from "@/components/rfq/QuotationDocument";
import { Container } from "@/components/ui/Container";
import { Notice } from "@/components/ui/Notice";
import { authRoutes } from "@/lib/auth/options";
import { formatDate, formatDateTime } from "@/lib/portal/labels";
import { portalGet, portalTabs, requirePortal } from "@/lib/portal/server";
import { quotationStatusLabels, quotationTones } from "@/lib/rfq/labels";
import { formatMoney } from "@/lib/rfq/money";
import type { BuyerQuotation } from "@/lib/rfq/types";

export const metadata: Metadata = { title: "Quotation", robots: { index: false, follow: false } };

/** Signed-in page with an id known only at request time: rendered per request. */
export const instant = false;

export default function QuotationPage({ params }: PageProps<"/portal/quotations/[id]">) {
  return (
    <Suspense fallback={<PageSkeleton label="Loading the quotation…" />}>
      <Quotation params={params} />
    </Suspense>
  );
}

async function Quotation({ params }: { params: PageProps<"/portal/quotations/[id]">["params"] }) {
  const { id } = await params;
  const { me, denied } = await requirePortal(`${authRoutes.quotations}/${id}`);
  if (me.user.is_staff) redirect(`${authRoutes.adminQuotations}/${id}`);
  if (denied) {
    return (
      <>
        <PortalHeader me={me} eyebrow="Buyer portal" title="Quotation" tabs={portalTabs(me, "quotations")} />
        <Container className="py-10 sm:py-14">
          <PortalLocked me={me} message={denied} />
        </Container>
      </>
    );
  }
  const data = await portalGet<{ quotation: BuyerQuotation }>(`/api/portal/quotations/${encodeURIComponent(id)}`);
  if (!data) notFound();
  const q = data.quotation;
  const canRespond = me.user.permissions.includes("quotations:respond");
  const open = ["sent", "viewed", "negotiation"].includes(q.status);

  return (
    <>
      <PortalHeader me={me} eyebrow="Quotation" title={`${q.reference} · revision ${q.revision}`} tabs={portalTabs(me, "quotations")}>
        <div className="mt-4 flex flex-wrap items-center gap-3 text-sm">
          <StatusPill label={quotationStatusLabels[q.status]} tone={quotationTones[q.status]} />
          <span className="text-muted">
            {formatMoney(q.content.total, q.currency)} · valid until {formatDate(q.valid_until)}
          </span>
        </div>
      </PortalHeader>
      <Container className="py-8 sm:py-12">
        <div className="flex flex-wrap items-center justify-between gap-3 print:hidden">
          <Link href={authRoutes.quotations} className="inline-flex items-center gap-1.5 text-sm font-semibold text-brand-800 underline-offset-2 hover:underline">
            <ArrowLeft className="h-4 w-4" aria-hidden="true" /> Back to quotations
          </Link>
          <PrintButton />
        </div>

        <div className="mt-6 grid gap-6 lg:grid-cols-12">
          <div className="min-w-0 lg:col-span-8">
            <QuotationDocument
              issuer={q.issuer.name}
              reference={q.reference}
              revision={q.revision}
              currency={q.currency}
              content={q.content}
              buyer={q.buyer}
              issuedAt={q.sent_at}
              validUntil={q.valid_until}
              rfqReference={q.rfq.reference}
              buyerReference={q.rfq.buyer_reference}
            />
          </div>

          <aside className="min-w-0 space-y-6 print:hidden lg:col-span-4" aria-label="Respond to this quotation">
            <Panel title="Your response" id="respond">
              {q.buyer_response ? (
                <div className="space-y-2 text-sm">
                  <StatusPill
                    label={q.buyer_response.decision === "accepted" ? "You accepted" : "You declined"}
                    tone={q.buyer_response.decision === "accepted" ? "success" : "danger"}
                  />
                  <p className="text-muted">{formatDateTime(q.buyer_response.at)}</p>
                  {q.buyer_response.purchase_order_reference ? <p className="text-ink">Purchase order: {q.buyer_response.purchase_order_reference}</p> : null}
                  {q.buyer_response.note ? <p className="whitespace-pre-line text-ink">{q.buyer_response.note}</p> : null}
                  {q.buyer_response.decision === "accepted" ? (
                    <p className="text-ink">Our team will contact you to confirm the order and issue a proforma invoice.</p>
                  ) : null}
                </div>
              ) : q.status === "withdrawn" ? (
                <p className="text-sm text-ink">
                  We withdrew this quotation{q.withdrawn_at ? ` on ${formatDate(q.withdrawn_at)}` : ""}, so it can no longer be accepted.{" "}
                  <Link href={authRoutes.rfqNew} className="font-semibold text-brand-800 underline-offset-2 hover:underline">Submit a new request</Link> if you still need these products.
                </p>
              ) : q.status === "expired" ? (
                <p className="text-sm text-ink">
                  This quotation has expired.{" "}
                  <Link href={authRoutes.rfqNew} className="font-semibold text-brand-800 underline-offset-2 hover:underline">Submit a new request</Link> if you still need these products.
                </p>
              ) : q.revision_in_progress ? (
                <p className="flex items-start gap-2 text-sm text-ink">
                  <Clock className="mt-0.5 h-4 w-4 shrink-0 text-accent-600" aria-hidden="true" />
                  Our team is preparing a revised quotation in reply to your message. You can respond once it is sent.
                </p>
              ) : open && !canRespond ? (
                <Notice>Your company&apos;s buyer administrator can accept, decline or negotiate this quotation.</Notice>
              ) : q.allowed_actions.length ? (
                <QuotationResponse
                  quotationId={q.id}
                  revision={q.revision}
                  total={q.content.total}
                  currency={q.currency}
                  validUntil={formatDate(q.valid_until)}
                  actions={q.allowed_actions}
                />
              ) : (
                <p className="text-sm text-muted">No response is possible on this quotation.</p>
              )}
            </Panel>

            <Panel title="Messages" id="messages">
              <Conversation messages={q.messages} viewer="buyer" empty="No messages about this quotation yet." />
            </Panel>

            <Panel title="History" id="history">
              <Timeline
                entries={[...q.history].reverse().map((h) => ({
                  label: `${quotationStatusLabels[h.status]}${h.revision ? ` · revision ${h.revision}` : ""}`,
                  at: h.at,
                }))}
              />
              <p className="mt-5 text-xs text-muted">
                For request{" "}
                <Link href={`${authRoutes.rfqs}/${q.rfq.id}`} className="font-semibold text-brand-800 underline-offset-2 hover:underline">
                  {q.rfq.reference}
                </Link>
              </p>
            </Panel>
          </aside>
        </div>
      </Container>
    </>
  );
}

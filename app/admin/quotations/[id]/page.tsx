import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { ArrowLeft, ShieldCheck } from "lucide-react";
import { Suspense } from "react";

import { DetailList, Panel, PortalHeader } from "@/components/account/PortalHeader";
import { ApiForm } from "@/components/admin/ApiForm";
import { ApprovalPanel, MessageBuyer, ReviseQuotation } from "@/components/admin/QuotationActions";
import { QuotationEditor } from "@/components/admin/QuotationEditor";
import { ComplianceBlocks } from "@/components/compliance/Parts";
import { PageSkeleton } from "@/components/layout/PageSkeleton";
import { Conversation, StatusPill, Timeline } from "@/components/rfq/Display";
import { PrintButton } from "@/components/rfq/PrintButton";
import { QuotationDocument } from "@/components/rfq/QuotationDocument";
import { Container } from "@/components/ui/Container";
import { Notice } from "@/components/ui/Notice";
import { can as canModule } from "@/lib/auth/capabilities";
import { authRoutes } from "@/lib/auth/options";
import { BackendError, backendGet, requireUser } from "@/lib/auth/server";
import { formatDate, formatDateTime } from "@/lib/portal/labels";
import { adminTabs } from "@/lib/portal/server";
import { quotationStatusLabels, quotationTones, rfqStatusLabels } from "@/lib/rfq/labels";
import { formatMoney } from "@/lib/rfq/money";
import type { AdminQuotation } from "@/lib/rfq/types";
import { brand } from "@/lib/site";

export const metadata: Metadata = { title: "Quotation", robots: { index: false, follow: false } };

/** Signed-in page with an id known only at request time: rendered per request. */
export const instant = false;

export default function AdminQuotationPage({ params }: PageProps<"/admin/quotations/[id]">) {
  return (
    <Suspense fallback={<PageSkeleton label="Loading the quotation…" />}>
      <AdminQuotationView params={params} />
    </Suspense>
  );
}

async function AdminQuotationView({ params }: { params: PageProps<"/admin/quotations/[id]">["params"] }) {
  const { id } = await params;
  const me = await requireUser({ next: `${authRoutes.adminQuotations}/${id}`, staff: true, module: "quotations" });
  let data: { quotation: AdminQuotation } | null;
  try {
    data = await backendGet<{ quotation: AdminQuotation }>(`/api/admin/quotations/${encodeURIComponent(id)}`);
  } catch (error) {
    if (error instanceof BackendError && error.status === 404) notFound();
    throw error;
  }
  if (!data) notFound();
  const q = data.quotation;
  const can = (a: AdminQuotation["allowed_actions"][number]) => q.allowed_actions.includes(a);
  const rfqOpen = q.rfq_status === "approved" || q.rfq_status === "quoted";
  const editing = can("edit") && rfqOpen;

  return (
    <>
      <PortalHeader me={me} eyebrow="Quotation" title={`${q.reference} · revision ${q.revision}`} tabs={adminTabs(me, "quotations")}>
        <div className="mt-4 flex flex-wrap items-center gap-3 text-sm">
          <StatusPill label={quotationStatusLabels[q.status]} tone={quotationTones[q.status]} />
          <span className="text-muted">
            {q.buyer.legal_name} · {formatMoney(q.content.total, q.currency)}
            {q.buyer_status && q.buyer_status !== q.status ? ` · buyer sees: ${quotationStatusLabels[q.buyer_status]} (revision ${q.published?.revision})` : ""}
          </span>
        </div>
      </PortalHeader>
      <Container className="py-8 sm:py-12">
        <div className="flex flex-wrap items-center justify-between gap-3 print:hidden">
          <Link href={`${authRoutes.adminRfqs}/${q.rfq.id}`} className="inline-flex items-center gap-1.5 text-sm font-semibold text-brand-800 underline-offset-2 hover:underline">
            <ArrowLeft className="h-4 w-4" aria-hidden="true" /> Back to {q.rfq.reference}
          </Link>
          {!editing ? <PrintButton label="Print" /> : null}
        </div>

        {!rfqOpen && !["accepted", "rejected", "expired", "withdrawn"].includes(q.status) ? (
          <Notice tone="caution" className="mt-5">
            The RFQ is {q.rfq_status ? rfqStatusLabels[q.rfq_status].toLowerCase() : "closed"}, so this quotation can no longer be changed or sent.
          </Notice>
        ) : null}
        {q.status === "draft" && q.approval_note ? (
          <Notice tone="caution" title="Returned by the approver" className="mt-5">
            {q.approval_note}
          </Notice>
        ) : null}

        {q.compliance_blocks?.length ? (
          <div className="mt-5 print:hidden"><ComplianceBlocks reasons={q.compliance_blocks} action="Approving this quotation" /></div>
        ) : null}

        <div className="mt-6 grid gap-6 lg:grid-cols-12">
          <div className="min-w-0 space-y-6 lg:col-span-8">
            {editing ? (
              <QuotationEditor quotation={q} />
            ) : (
              <QuotationDocument
                issuer={brand.name}
                reference={q.reference}
                revision={q.revision}
                currency={q.currency}
                content={q.content}
                buyer={q.buyer}
                issuedAt={q.status === "pending_approval" || q.status === "draft" ? null : q.sent_at}
                validUntil={q.status === "pending_approval" || q.status === "draft" ? null : q.valid_until}
                rfqReference={q.rfq.reference}
                watermark={q.status === "pending_approval" ? "Pending approval: not yet sent to the buyer" : q.status === "draft" ? "Draft" : undefined}
              />
            )}
            <Panel title="Messages with the buyer" id="messages">
              <Conversation messages={q.messages} viewer="staff" empty="No messages yet." />
              {can("message") ? (
                <div className="mt-6 border-t border-line pt-5">
                  <MessageBuyer quotationId={q.id} />
                </div>
              ) : null}
            </Panel>
          </div>

          <aside className="min-w-0 space-y-6 print:hidden lg:col-span-4" aria-label="Workflow">
            {q.status === "pending_approval" ? (
              <Panel title="Approval" id="approval">
                {can("approve") ? (
                  <ApprovalPanel quotationId={q.id} total={formatMoney(q.content.total, q.currency)} />
                ) : (
                  <p className="flex items-start gap-2 text-sm text-ink">
                    <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-accent-600" aria-hidden="true" />
                    {q.approval_blocked_reason ?? "Waiting for a finance approver. You are notified when it is approved or returned."}
                  </p>
                )}
              </Panel>
            ) : null}

            {can("revise") && rfqOpen ? (
              <Panel title="Revise" id="revise">
                <ReviseQuotation quotationId={q.id} version={q.version} />
              </Panel>
            ) : null}

            {can("withdraw") ? (
              <Panel title="Withdraw" id="withdraw"
                description="Take back a quotation the buyer has not answered. The buyer can no longer accept it; every revision and the history are kept.">
                <ApiForm endpoint={`/api/admin/quotations/${q.id}/withdraw`} extra={{ version: q.version }} variant="danger"
                  submitLabel="Withdraw quotation" success="Quotation withdrawn."
                  confirm={`Withdraw ${q.reference}? The buyer is told and can no longer accept it. This cannot be undone.`}
                  fields={[{ name: "reason", label: "Reason for withdrawing (at least 10 characters)", type: "textarea", wide: true,
                    hint: "Kept for staff and in the audit log. The buyer is not shown the reason." }]} />
              </Panel>
            ) : null}
            {q.withdrawal ? (
              <Panel title="Withdrawn" id="withdrawn">
                <DetailList
                  rows={[
                    ["By", q.withdrawal.by ?? "—"],
                    ["When", formatDateTime(q.withdrawal.at)],
                    ["Revision", `Revision ${q.withdrawal.revision}`],
                    ["Reason", <span key="r" className="whitespace-pre-line">{q.withdrawal.reason}</span>],
                  ]}
                />
              </Panel>
            ) : null}

            {q.status === "accepted" && canModule(me, "orders", "create") ? (
              <Panel title="Sales order" id="order" description="Turn the accepted quotation into a sales order for the five-step approval.">
                <ApiForm endpoint="/api/admin/orders" extra={{ quotation_id: q.id }} fields={[]} submitLabel="Create sales order"
                  redirectTo={`${authRoutes.adminOrders}/{id}`} idFrom="order.id" />
              </Panel>
            ) : null}
            {q.buyer_response ? (
              <Panel title="Buyer response" id="response">
                <StatusPill
                  label={q.buyer_response.decision === "accepted" ? "Accepted" : "Rejected"}
                  tone={q.buyer_response.decision === "accepted" ? "success" : "danger"}
                />
                <div className="mt-4">
                  <DetailList
                    rows={[
                      ["When", formatDateTime(q.buyer_response.at)],
                      ["Purchase order", q.buyer_response.purchase_order_reference],
                      ["Note", q.buyer_response.note ? <span className="whitespace-pre-line">{q.buyer_response.note}</span> : null],
                    ]}
                  />
                </div>
              </Panel>
            ) : null}

            <Panel title="Workflow" id="workflow">
              <DetailList
                rows={[
                  ["Prepared by", q.prepared_by],
                  ["Submitted", q.submitted_at ? `${q.submitted_by} · ${formatDateTime(q.submitted_at)}` : null],
                  ["Approved", q.approved_at ? `${q.approved_by} · ${formatDateTime(q.approved_at)}` : null],
                  ["Approval note", q.status !== "draft" ? q.approval_note : null],
                  ["Sent", q.sent_at ? formatDateTime(q.sent_at) : "Not yet"],
                  ["Viewed by buyer", q.viewed_at ? formatDateTime(q.viewed_at) : "Not yet"],
                  ["Valid until", q.valid_until ? formatDate(q.valid_until) : null],
                  ["Buyer sees", q.published ? `Revision ${q.published.revision} · ${formatMoney(q.published.content.total, q.currency)}` : "Nothing yet"],
                ]}
              />
            </Panel>

            <Panel title="History" id="history">
              <Timeline
                entries={q.history.map((h) => ({
                  label: `${quotationStatusLabels[h.status]}${h.revision ? ` · revision ${h.revision}` : ""}`,
                  at: h.at,
                  note: h.note,
                  actor: h.actor ?? (h.status === "expired" ? "System" : null),
                }))}
              />
            </Panel>
          </aside>
        </div>
      </Container>
    </>
  );
}

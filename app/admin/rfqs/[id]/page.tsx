import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { ArrowLeft, ArrowRight, CircleAlert, CircleCheck, CircleHelp } from "lucide-react";
import { Suspense, type ReactNode } from "react";

import { DetailList, Panel, PortalHeader } from "@/components/account/PortalHeader";
import { AssignRfq, CreateQuotation, InternalNoteForm, RfqDecision } from "@/components/admin/RfqActions";
import { PageSkeleton } from "@/components/layout/PageSkeleton";
import { Conversation, DocumentList, StatusPill, Timeline } from "@/components/rfq/Display";
import { Container } from "@/components/ui/Container";
import { can } from "@/lib/auth/capabilities";
import { authRoutes, businessCategories, statusLabels } from "@/lib/auth/options";
import { BackendError, backendGet, requireUser } from "@/lib/auth/server";
import type { VerificationStatus } from "@/lib/auth/types";
import { formatDate, formatDateTime, numberFormat } from "@/lib/portal/labels";
import { adminTabs } from "@/lib/portal/server";
import { incotermLabels, quotationStatusLabels, rfqStatusLabels, rfqTones, unitLabels } from "@/lib/rfq/labels";
import type { AdminRfqDetail } from "@/lib/rfq/types";

export const metadata: Metadata = { title: "RFQ review", robots: { index: false, follow: false } };

/** Signed-in page with an id known only at request time: rendered per request. */
export const instant = false;

export default function AdminRfqPage({ params }: PageProps<"/admin/rfqs/[id]">) {
  return (
    <Suspense fallback={<PageSkeleton label="Loading the RFQ…" />}>
      <AdminRfq params={params} />
    </Suspense>
  );
}

function Check({ ok, children }: { ok: boolean | null; children: ReactNode }) {
  const Icon = ok === null ? CircleHelp : ok ? CircleCheck : CircleAlert;
  const tone = ok === null ? "text-amber-700" : ok ? "text-emerald-700" : "text-red-700";
  return (
    <li className="flex items-start gap-2 text-sm text-ink">
      <Icon className={`mt-0.5 h-4 w-4 shrink-0 ${tone}`} aria-hidden="true" />
      <span>
        <span className="sr-only">{ok === null ? "Check manually: " : ok ? "Passed: " : "Problem: "}</span>
        {children}
      </span>
    </li>
  );
}

async function AdminRfq({ params }: { params: PageProps<"/admin/rfqs/[id]">["params"] }) {
  const { id } = await params;
  const me = await requireUser({ next: `${authRoutes.adminRfqs}/${id}`, staff: true, module: "rfqs" });
  let data: { rfq: AdminRfqDetail } | null;
  try {
    data = await backendGet<{ rfq: AdminRfqDetail }>(`/api/admin/rfqs/${encodeURIComponent(id)}`);
  } catch (error) {
    if (error instanceof BackendError && error.status === 404) notFound();
    throw error;
  }
  if (!data) notFound();
  const r = data.rfq;
  const c = r.checks;
  const decisions = r.allowed_actions.filter((a) => ["start_review", "approve", "request_info", "reject"].includes(a));

  return (
    <>
      <PortalHeader me={me} eyebrow="RFQ review" title={r.reference} tabs={adminTabs(me, "rfqs")}>
        <div className="mt-4 flex flex-wrap items-center gap-3 text-sm">
          <StatusPill label={rfqStatusLabels[r.status]} tone={rfqTones[r.status]} />
          <span className="text-muted">
            {r.buyer?.legal_name} · submitted {formatDateTime(r.submitted_at)}
            {r.assigned_to ? ` · assigned to ${r.assigned_to.full_name}` : " · unassigned"}
          </span>
        </div>
      </PortalHeader>
      <Container className="py-8 sm:py-12">
        <Link href={authRoutes.adminRfqs} className="inline-flex items-center gap-1.5 text-sm font-semibold text-brand-800 underline-offset-2 hover:underline">
          <ArrowLeft className="h-4 w-4" aria-hidden="true" /> Back to RFQs
        </Link>

        <div className="mt-6 grid gap-6 lg:grid-cols-12">
          <div className="min-w-0 space-y-6 lg:col-span-8">
            <Panel title="Eligibility and inventory checks" id="checks" description="Recalculated now from the current catalogue and stock.">
              <ul className="space-y-2">
                <Check ok={c.buyer.approved}>
                  Buyer company is {c.buyer.verification_status ? statusLabels[c.buyer.verification_status as VerificationStatus]?.toLowerCase() : "unknown"}.
                </Check>
                <Check ok={c.country.destination_is_export_market}>Destination {c.country.destination} is one of our export markets.</Check>
                <Check ok={c.country.matches_buyer_country ? true : null}>
                  {c.country.matches_buyer_country
                    ? `Destination matches the buyer's registered country (${c.country.buyer_country}).`
                    : `Destination differs from the buyer's registered country (${c.country.buyer_country ?? "unknown"}). Confirm the consignee.`}
                </Check>
                <Check ok={c.all_products_eligible}>
                  {c.all_products_eligible ? "Every product is active and offered for the destination." : "At least one product is inactive or not offered for the destination."}
                </Check>
                <Check ok={c.all_in_stock ? true : null}>
                  {c.all_in_stock ? "Sellable stock covers every requested quantity." : "Stock does not cover every line, or is held in a different unit. See below."}
                </Check>
              </ul>

              <div className="mt-6 space-y-4">
                {c.items.map((i) => (
                  <div key={i.product_id} className="rounded-2xl border border-line p-4">
                    <div className="flex flex-wrap items-baseline justify-between gap-2">
                      <p className="font-semibold text-ink">{i.name} {i.strength}</p>
                      <p className="text-sm text-muted">
                        Requested {numberFormat.format(i.requested)} {unitLabels[i.unit] ?? i.unit}
                      </p>
                    </div>
                    <ul className="mt-2 space-y-1.5">
                      <Check ok={i.product_active}>{i.product_active ? "Active in the catalogue." : "Inactive in the catalogue."}</Check>
                      <Check ok={i.eligible_for_destination}>
                        Offered for {i.eligible_countries.length ? i.eligible_countries.join(", ") : "no market"}.
                      </Check>
                      <Check ok={i.inventory.sufficient}>
                        {i.inventory.sufficient === null
                          ? "Stock is held in a different unit; compare manually."
                          : `${numberFormat.format(i.inventory.available_same_unit)} ${unitLabels[i.unit] ?? i.unit} free in sellable batches for ${c.country.destination}.`}
                      </Check>
                    </ul>
                    {i.inventory.batches.length ? (
                      <div className="-mx-4 mt-3 overflow-x-auto sm:mx-0">
                        <table className="w-full min-w-[480px] text-left text-xs">
                          <caption className="sr-only">Sellable batches of {i.name}</caption>
                          <thead className="text-muted">
                            <tr>
                              <th scope="col" className="px-4 py-1.5 font-semibold sm:px-2">Batch</th>
                              <th scope="col" className="px-2 py-1.5 font-semibold">Expiry</th>
                              <th scope="col" className="px-2 py-1.5 font-semibold">Packaging</th>
                              <th scope="col" className="px-2 py-1.5 text-right font-semibold">Free</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-line">
                            {i.inventory.batches.map((b) => (
                              <tr key={b.id}>
                                <td className="px-4 py-1.5 font-medium text-ink sm:px-2">{b.batch_number}</td>
                                <td className="px-2 py-1.5 text-ink">{formatDate(b.expiry_date)}</td>
                                <td className="px-2 py-1.5 text-ink">{b.packaging}</td>
                                <td className="px-2 py-1.5 text-right text-ink">
                                  {numberFormat.format(b.quantity_available)} {b.unit}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    ) : (
                      <p className="mt-3 text-xs text-muted">No sellable batch for this destination.</p>
                    )}
                  </div>
                ))}
              </div>
            </Panel>

            <Panel title="Requested products" id="items">
              <div className="-mx-5 overflow-x-auto sm:mx-0">
                <table className="w-full min-w-[560px] text-left text-sm">
                  <caption className="sr-only">Products requested in {r.reference}</caption>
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
              <div className="mt-5 border-t border-line pt-5">
                <DetailList
                  rows={[
                    ["Destination", r.destination_country],
                    ["Delivery point", r.delivery_location],
                    ["Required by", r.required_by ? formatDate(r.required_by) : "No date given"],
                    ["Preferred Incoterms®", r.preferred_incoterm ? incotermLabels[r.preferred_incoterm] : "No preference"],
                    ["Buyer's reference", r.buyer_reference],
                    ["Requirements", r.delivery_requirements ? <span className="whitespace-pre-line">{r.delivery_requirements}</span> : null],
                  ]}
                />
              </div>
            </Panel>

            <Panel title="Messages with the buyer" id="messages">
              <Conversation messages={r.messages} viewer="staff" empty="No messages yet. Requests for information and the buyer's replies appear here." />
            </Panel>

            <Panel title="Internal notes" id="notes" description="Staff only.">
              {r.internal_notes.length ? (
                <ul className="mb-6 space-y-3">
                  {r.internal_notes.map((n, i) => (
                    <li key={`${n.at}-${i}`} className="rounded-2xl border border-amber-300/50 bg-amber-50/50 p-3.5 text-sm">
                      <p className="text-xs font-semibold text-muted">
                        {n.author ?? "Staff"} · {formatDateTime(n.at)}
                      </p>
                      <p className="mt-1 whitespace-pre-line break-words text-ink">{n.body}</p>
                    </li>
                  ))}
                </ul>
              ) : null}
              <InternalNoteForm rfqId={r.id} />
            </Panel>
          </div>

          <aside className="min-w-0 space-y-6 lg:col-span-4" aria-label="Buyer, assignment and decisions">
            {r.quotation ? (
              <Panel title="Quotation" id="quotation">
                <p className="text-sm text-ink">
                  <strong>{r.quotation.reference}</strong> · revision {r.quotation.revision} · {quotationStatusLabels[r.quotation.status]}
                </p>
                <Link
                  href={`${authRoutes.adminQuotations}/${r.quotation.id}`}
                  className="mt-4 inline-flex h-11 w-full items-center justify-center gap-2 rounded-xl bg-accent-600 px-5 text-sm font-semibold text-white hover:bg-accent-700"
                >
                  Open quotation <ArrowRight className="h-4 w-4" aria-hidden="true" />
                </Link>
              </Panel>
            ) : r.allowed_actions.includes("create_quotation") ? (
              <Panel title="Quotation" id="quotation" description="The RFQ is approved. Prepare the quotation for pricing and approval.">
                <CreateQuotation rfqId={r.id} />
              </Panel>
            ) : null}

            {decisions.length ? (
              <Panel title="Review decision" id="decision">
                <RfqDecision rfqId={r.id} actions={r.allowed_actions} />
              </Panel>
            ) : null}

            {r.allowed_actions.includes("assign") ? (
              <Panel title="Assignment" id="assign">
                <AssignRfq rfqId={r.id} staff={r.assignable_staff} current={r.assigned_to?.id} />
              </Panel>
            ) : null}

            {r.buyer ? (
              <Panel title="Buyer" id="buyer">
                <DetailList
                  rows={[
                    ["Company", r.buyer.legal_name],
                    ["Country", r.buyer.country],
                    ["Verification", statusLabels[r.buyer.verification_status as VerificationStatus] ?? r.buyer.verification_status],
                    ...(r.buyer.registration_number
                      ? ([
                          ["Registration no.", r.buyer.registration_number],
                          ["Tax ID", r.buyer.tax_id ?? "Not provided"],
                          ["Address", r.buyer.address],
                          ["Business", r.buyer.business_category ? (businessCategories[r.buyer.business_category] ?? r.buyer.business_category) : null],
                          [
                            "Importer licence",
                            r.buyer.importer_licence
                              ? [r.buyer.importer_licence.number, r.buyer.importer_licence.issuing_authority].filter(Boolean).join(" · ")
                              : "Not provided",
                          ],
                          ["Requested by", r.buyer.requested_by ? `${r.buyer.requested_by.full_name} · ${r.buyer.requested_by.email}` : null],
                          ["RFQs so far", r.buyer.rfq_count !== undefined ? String(r.buyer.rfq_count) : null],
                        ] as [string, ReactNode][])
                      : []),
                  ]}
                />
                {can(me, "buyers", "view") ? (
                  <Link href={`${authRoutes.adminBuyers}/${r.buyer.id}`} className="mt-4 inline-flex items-center gap-1.5 text-sm font-semibold text-brand-800 underline-offset-2 hover:underline">
                    Open the buyer file <ArrowRight className="h-4 w-4" aria-hidden="true" />
                  </Link>
                ) : null}
              </Panel>
            ) : null}

            <Panel title="Documents" id="documents">
              <DocumentList documents={r.documents} hrefBase={`/api/admin/rfqs/${r.id}/documents`} />
            </Panel>

            <Panel title="History" id="history">
              <Timeline entries={r.history.map((h) => ({ label: rfqStatusLabels[h.status], at: h.at, note: h.note, actor: h.actor }))} />
            </Panel>
          </aside>
        </div>
      </Container>
    </>
  );
}

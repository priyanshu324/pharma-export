import { formatMoney } from "@/lib/rfq/money";
import { incotermLabels, unitLabels } from "@/lib/rfq/labels";
import type { BuyerSnapshot, QuotationContent } from "@/lib/rfq/types";
import { formatDate, numberFormat } from "@/lib/portal/labels";

type Props = {
  issuer: string;
  reference: string;
  revision: number;
  currency: string;
  content: QuotationContent;
  buyer: BuyerSnapshot;
  issuedAt: string | null;
  validUntil: string | null;
  rfqReference: string | null;
  buyerReference?: string | null;
  /** Shown across the top when this is not the version the buyer has (staff previews of drafts). */
  watermark?: string;
};

/** The quotation as a formal document. Printable: the page's print styles hide everything else. */
export function QuotationDocument({ issuer, reference, revision, currency, content: c, buyer, issuedAt, validUntil, rfqReference, buyerReference, watermark }: Props) {
  return (
    <article className="quotation-document relative overflow-hidden rounded-3xl border border-line bg-white shadow-[var(--shadow-card)] print:rounded-none print:border-0 print:shadow-none">
      {watermark ? (
        <p className="bg-amber-50 px-5 py-2 text-center text-xs font-semibold uppercase tracking-[0.14em] text-amber-900 print:hidden">{watermark}</p>
      ) : null}
      <header className="flex flex-col gap-6 border-b border-line p-5 sm:flex-row sm:items-start sm:justify-between sm:p-8">
        <div>
          <p className="text-xs font-semibold uppercase tracking-[0.16em] text-accent-600">Quotation</p>
          <h2 className="mt-1 text-2xl font-extrabold tracking-tight text-brand-900">{reference}</h2>
          <p className="mt-1 text-sm text-muted">Revision {revision}</p>
        </div>
        <dl className="grid grid-cols-2 gap-x-6 gap-y-2 text-sm sm:text-right">
          <dt className="text-muted">Issued by</dt>
          <dd className="font-semibold text-ink">{issuer}</dd>
          <dt className="text-muted">Date issued</dt>
          <dd className="font-semibold text-ink">{issuedAt ? formatDate(issuedAt) : "Not yet sent"}</dd>
          <dt className="text-muted">Valid until</dt>
          <dd className="font-semibold text-ink">{validUntil ? formatDate(validUntil) : `${c.validity_days} days from sending`}</dd>
          <dt className="text-muted">Your RFQ</dt>
          <dd className="font-semibold text-ink">{rfqReference ?? "—"}{buyerReference ? ` · ${buyerReference}` : ""}</dd>
        </dl>
      </header>

      <section aria-label="Buyer" className="grid gap-6 border-b border-line p-5 text-sm sm:grid-cols-2 sm:p-8">
        <div>
          <h3 className="text-xs font-semibold uppercase tracking-wider text-muted">Quoted to</h3>
          <p className="mt-2 font-semibold text-ink">{buyer.legal_name}</p>
          <p className="text-ink">{buyer.address}</p>
          <p className="text-ink">{buyer.country}</p>
        </div>
        <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1">
          <dt className="text-muted">Registration no.</dt>
          <dd className="text-ink">{buyer.registration_number}</dd>
          {buyer.tax_id ? (
            <>
              <dt className="text-muted">Tax ID</dt>
              <dd className="text-ink">{buyer.tax_id}</dd>
            </>
          ) : null}
          {buyer.contact_name ? (
            <>
              <dt className="text-muted">Contact</dt>
              <dd className="break-words text-ink">
                {buyer.contact_name}
                {buyer.contact_email ? ` · ${buyer.contact_email}` : ""}
              </dd>
            </>
          ) : null}
        </dl>
      </section>

      <section aria-label="Products and prices" className="border-b border-line">
        <div className="overflow-x-auto">
          <table className="w-full min-w-[540px] text-left text-sm">
            <caption className="sr-only">Quoted products, quantities and prices in {currency}</caption>
            <thead className="border-b border-line bg-surface text-xs font-semibold uppercase tracking-wider text-muted">
              <tr>
                <th scope="col" className="py-3 pl-5 pr-2 sm:pl-8">#</th>
                <th scope="col" className="px-3 py-3">Product</th>
                <th scope="col" className="px-3 py-3 text-right">Quantity</th>
                <th scope="col" className="px-3 py-3 text-right">Unit price</th>
                <th scope="col" className="py-3 pl-3 pr-5 text-right sm:pr-8">Amount</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {c.lines.map((line, i) => (
                <tr key={line.product_id} className="align-top">
                  <td className="py-4 pl-5 pr-2 text-muted sm:pl-8">{i + 1}</td>
                  <td className="px-3 py-4">
                    <p className="font-semibold text-ink">
                      {line.product.name} {line.product.strength}
                    </p>
                    <p className="text-xs text-muted">
                      {line.product.generic_name} · {line.product.dosage_form}
                    </p>
                    <p className="mt-1 text-xs text-ink">Packaging: {line.packaging}</p>
                    {line.batch_number ? <p className="text-xs text-ink">Proposed batch: {line.batch_number}</p> : null}
                    {line.notes ? <p className="mt-1 text-xs text-muted">{line.notes}</p> : null}
                  </td>
                  <td className="whitespace-nowrap px-3 py-4 text-right text-ink">
                    {numberFormat.format(line.quantity)} {unitLabels[line.unit] ?? line.unit}
                  </td>
                  <td className="whitespace-nowrap px-3 py-4 text-right text-ink">{formatMoney(line.unit_price, currency)}</td>
                  <td className="whitespace-nowrap py-4 pl-3 pr-5 text-right font-semibold text-ink sm:pr-8">{formatMoney(line.line_total, currency)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <dl className="ml-auto grid max-w-sm grid-cols-[1fr_auto] gap-x-6 gap-y-2 p-5 text-sm sm:p-8">
          <dt className="text-muted">Subtotal</dt>
          <dd className="text-right font-semibold text-ink">{formatMoney(c.subtotal, currency)}</dd>
          {c.charges.map((ch) => (
            <div key={ch.label} className="contents">
              <dt className="text-muted">{ch.label}</dt>
              <dd className="text-right text-ink">{formatMoney(ch.amount, currency)}</dd>
            </div>
          ))}
          <dt className="border-t border-line pt-3 text-base font-bold text-brand-900">Total</dt>
          <dd className="border-t border-line pt-3 text-right text-base font-extrabold text-brand-900">{formatMoney(c.total, currency)}</dd>
        </dl>
      </section>

      <section aria-label="Commercial terms" className="grid gap-6 border-b border-line p-5 text-sm sm:grid-cols-2 sm:p-8">
        <dl className="space-y-3">
          <div>
            <dt className="text-xs font-semibold uppercase tracking-wider text-muted">Incoterms® 2020</dt>
            <dd className="mt-0.5 font-semibold text-ink">
              {c.incoterm ? `${incotermLabels[c.incoterm] ?? c.incoterm}` : "—"}
              {c.incoterm_place ? `, ${c.incoterm_place}` : ""}
            </dd>
          </div>
          <div>
            <dt className="text-xs font-semibold uppercase tracking-wider text-muted">Payment terms</dt>
            <dd className="mt-0.5 text-ink">{c.payment_plan?.terms ?? c.payment_terms ?? "—"}</dd>
            {c.payment_plan ? (
              <dd className="mt-1 text-xs text-muted">
                Advance {formatMoney(c.payment_plan.advance_amount, currency)} before dispatch · balance {formatMoney(c.payment_plan.balance_amount, currency)} after delivery
              </dd>
            ) : null}
          </div>
        </dl>
        <dl className="space-y-3">
          <div>
            <dt className="text-xs font-semibold uppercase tracking-wider text-muted">Delivery estimate</dt>
            <dd className="mt-0.5 text-ink">{c.delivery_estimate ?? "—"}</dd>
          </div>
          <div>
            <dt className="text-xs font-semibold uppercase tracking-wider text-muted">Validity</dt>
            <dd className="mt-0.5 text-ink">
              {c.validity_days} days{validUntil ? ` (until ${formatDate(validUntil)})` : ""}
            </dd>
          </div>
        </dl>
        {c.notes ? (
          <div className="sm:col-span-2">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-muted">Notes</h3>
            <p className="mt-0.5 whitespace-pre-line text-ink">{c.notes}</p>
          </div>
        ) : null}
      </section>

      <section aria-label="Terms and conditions" className="p-5 text-sm sm:p-8">
        <h3 className="text-xs font-semibold uppercase tracking-wider text-muted">Terms and conditions</h3>
        <p className="mt-2 whitespace-pre-line leading-relaxed text-ink">{c.terms}</p>
        <p className="mt-6 text-xs text-muted">All amounts are in {currency}. Stock is reserved only when the order is confirmed.</p>
      </section>
    </article>
  );
}

import { CircleCheck, CircleDashed } from "lucide-react";

import { DetailList } from "@/components/account/PortalHeader";
import { StatusPill } from "@/components/rfq/Display";
import { approvalSteps, paymentSummaryLabels } from "@/lib/ops/labels";
import type { Order, PaymentSchedule, PaymentSummary } from "@/lib/ops/types";
import { formatDate, formatDateTime, numberFormat } from "@/lib/portal/labels";
import { incotermLabels, unitLabels } from "@/lib/rfq/labels";
import { formatMoney } from "@/lib/rfq/money";

export function OrderLines({ order }: { order: Order }) {
  const c = order.currency;
  return (
    <div className="-mx-5 overflow-x-auto sm:mx-0">
      <table className="w-full min-w-[620px] text-left text-sm">
        <caption className="sr-only">Products, allocated batches and prices in {order.reference}</caption>
        <thead className="border-b border-line text-xs font-semibold uppercase tracking-wider text-muted">
          <tr>
            <th scope="col" className="px-5 py-2.5 sm:px-3">Product and batches</th>
            <th scope="col" className="px-3 py-2.5 text-right">Quantity</th>
            <th scope="col" className="px-3 py-2.5 text-right">Unit price</th>
            <th scope="col" className="px-3 py-2.5 text-right">Amount</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-line">
          {order.lines.map((line) => (
            <tr key={line.product_id} className="align-top">
              <td className="px-5 py-3 sm:px-3">
                <p className="font-semibold text-ink">{line.product.name} {line.product.strength}</p>
                <p className="text-xs text-muted">{line.packaging}</p>
                {line.allocations.length ? (
                  <ul className="mt-1.5 space-y-0.5 text-xs text-ink">
                    {line.allocations.map((a) => (
                      <li key={`${a.batch_number}-${a.location_id ?? ""}`}>
                        Batch {a.batch_number} · expires {formatDate(a.expiry_date)} · {numberFormat.format(a.quantity)} {unitLabels[line.unit] ?? line.unit}
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="mt-1 text-xs text-muted">Batches are allocated at inventory confirmation.</p>
                )}
              </td>
              <td className="whitespace-nowrap px-3 py-3 text-right">{numberFormat.format(line.quantity)} {unitLabels[line.unit] ?? line.unit}</td>
              <td className="whitespace-nowrap px-3 py-3 text-right">{formatMoney(line.unit_price, c)}</td>
              <td className="whitespace-nowrap px-3 py-3 text-right font-semibold">{formatMoney(line.line_total, c)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <dl className="ml-auto mt-4 grid max-w-xs grid-cols-[1fr_auto] gap-x-6 gap-y-1.5 px-5 text-sm sm:px-0">
        <dt className="text-muted">Subtotal</dt>
        <dd className="text-right">{formatMoney(order.subtotal, c)}</dd>
        {order.charges.map((ch) => (
          <div key={ch.label} className="contents">
            <dt className="text-muted">{ch.label}</dt>
            <dd className="text-right">{formatMoney(ch.amount, c)}</dd>
          </div>
        ))}
        <dt className="font-bold text-brand-900">Total</dt>
        <dd className="text-right font-extrabold text-brand-900">{formatMoney(order.total, c)}</dd>
      </dl>
    </div>
  );
}

export function OrderTerms({ order }: { order: Order }) {
  return (
    <DetailList
      rows={[
        ["Destination", [order.destination_country, order.delivery_location].filter(Boolean).join(" · ")],
        ["Incoterms®", order.incoterm ? `${incotermLabels[order.incoterm] ?? order.incoterm}${order.incoterm_place ? `, ${order.incoterm_place}` : ""}` : null],
        ["Payment terms", order.payment_terms],
        ["Delivery estimate", order.delivery_estimate],
        ["Buyer PO", order.buyer_po_reference],
        ["Quotation", order.quotation.reference ? `${order.quotation.reference} (revision ${order.quotation.revision})` : null],
      ]}
    />
  );
}

/** Progress through the five approvals. Staff see who approved each step; buyers only that it is done. */
export function ApprovalProgress({ order, staff }: { order: Order; staff: boolean }) {
  return (
    <ol className="space-y-3 text-sm">
      {approvalSteps.map((s) => {
        const a = order.approvals[s.key];
        return (
          <li key={s.key} className="flex items-start gap-2.5">
            {a ? <CircleCheck className="mt-0.5 h-4 w-4 shrink-0 text-emerald-700" aria-hidden="true" /> : <CircleDashed className="mt-0.5 h-4 w-4 shrink-0 text-muted" aria-hidden="true" />}
            <span>
              <span className={`font-semibold ${a ? "text-ink" : "text-muted"}`}>{s.label}</span>
              <span className="sr-only">{a ? ": done" : ": waiting"}</span>
              {a ? (
                <span className="block text-xs text-muted">
                  {formatDateTime(a.at)}
                  {staff && a.by ? ` · ${a.by}` : ""}
                </span>
              ) : null}
              {staff && a?.note ? <span className="block text-xs text-ink">{a.note}</span> : null}
            </span>
          </li>
        );
      })}
    </ol>
  );
}

const balanceStatusLabels: Record<PaymentSchedule["balance_status"], string> = {
  not_yet_due: "due after delivery",
  due: "due now",
  paid: "paid",
};

export function PaymentSummaryPanel({ summary, currency }: { summary: PaymentSummary; currency: string }) {
  const s = summary.schedule;
  const scheduleRows: [string, string][] = s
    ? [
        [s.advance_percent === null ? "Advance (fixed amount, before dispatch)" : `Advance (${s.advance_percent}%, before dispatch)`,
          `${formatMoney(s.advance_amount, currency)}${s.advance_met ? " · met" : ` · ${formatMoney(s.advance_outstanding, currency)} outstanding`}`],
        [s.balance_percent === null ? "Balance (remainder, after delivery)" : `Balance (${s.balance_percent}%, after delivery)`,
          `${formatMoney(s.balance_amount, currency)} · ${s.balance_status === "paid" ? "paid" : `${formatMoney(s.balance_outstanding, currency)} ${balanceStatusLabels[s.balance_status]}`}`],
      ]
    : [];
  return (
    <div className="space-y-3 text-sm">
      <StatusPill label={paymentSummaryLabels[summary.status]} tone={summary.status === "paid" ? "success" : summary.status === "partially_paid" ? "info" : "action"} />
      <DetailList
        rows={[
          ["Order total", formatMoney(summary.total, currency)],
          ["Verified", formatMoney(summary.verified, currency)],
          ["Awaiting verification", formatMoney(summary.pending, currency)],
          ["Outstanding", formatMoney(summary.outstanding, currency)],
          ...scheduleRows,
          ...(!s && summary.prepayment_required && summary.prepayment_required !== "0.00"
            ? ([["Required before dispatch", `${formatMoney(summary.prepayment_required, currency)}${summary.prepayment_met ? " · met" : ""}`]] as [string, string][])
            : []),
        ]}
      />
      {s ? <p className="text-xs text-muted">Payment terms: {s.terms}</p> : null}
      <p className="text-xs text-muted">Payments count only after finance confirms receipt with the bank.</p>
    </div>
  );
}

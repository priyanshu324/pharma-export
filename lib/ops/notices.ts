// Staff-facing notices about what a buyer will see. Kept free of imports so the UI regression tests in tests/ui can load
// this file directly with Node.

/** Shown on the void form: the void reason is not internal. The API sends it to the buyer unchanged in the in-app
 * notification and the email about the voided payment, and returns it with the buyer's payment record. */
export const VOID_REASON_BUYER_NOTICE =
  "The buyer will see this reason: it is sent to them word for word in the notification and the email about the voided payment, " +
  "and kept with their payment record. Do not include internal notes.";

/** The confirmation question before a payment is voided. */
export function voidConfirmText(reference: string): string {
  return `Void ${reference}? It will stop counting towards the order. The buyer is notified by notification and email, including your reason. ` +
    "The record, its documents and history are kept, and this cannot be undone.";
}

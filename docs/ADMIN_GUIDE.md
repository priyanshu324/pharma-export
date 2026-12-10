# Admin user guide

Sign in at `/login` with your staff account; you land on **Admin → Dashboard**. You see only the
tabs your role allows. Staff sessions end after 60 minutes of inactivity and after 12 hours.

| Tab | Who | Purpose |
|---|---|---|
| Dashboard | All staff | Figures for your areas: queues, approvals waiting, stock alerts, payments to verify |
| Enquiries | Sales, super admin | Contact messages and quote requests from the public website |
| Buyer verification | Compliance, sales (read), super admin | Review buyer companies and their documents |
| RFQs / Quotations | Sales, finance, super admin | Requests for quotation and the quotations answering them |
| Orders | Sales, compliance, inventory, finance | Sales orders and their five approvals |
| Payments | Finance (sales read-only) | Record and verify payments |
| Shipments | Operations (sales and finance read-only; inventory has no access) | Create, document, dispatch and track shipments |
| Inventory / Warehouses / Products | Inventory (compliance releases batches) | Stock ledger, locations, catalogue |
| Manufacturers | Compliance, inventory (read) | Manufacturer profiles, licences, verification |
| Compliance | Compliance (others read) | Country profiles and product–country eligibility |
| Documents | Staff with access to the record type | Controlled document register |
| Staff | Super admin | Staff accounts, invitations, roles and account status |
| Audit log | Compliance, super admin | Read-only record of sign-ins, staff changes and business actions |

Every change you make is recorded in the audit history with your name, the time, the previous and
new state and, where asked, your reason. Write reasons that a colleague or an auditor will understand.

## 1. Verifying buyers

1. **Buyer verification** lists companies by status. Open one to see its details and uploaded documents.
2. Check the registration and importer licence against the documents (and the issuing authority
   where possible). Then **Approve**, **Request information** (the buyer gets your message and can
   resubmit), or **Reject**. A buyer must have confirmed their email before approval.
3. Approved companies can use the private catalogue and RFQs. **Suspend** signs the company's users
   out immediately; reinstating restores access.

## 2. RFQs and quotations

1. New RFQs appear under **RFQs**. Assign one to yourself, ask the buyer for information if needed,
   then approve or reject it (a reason is required to reject).
2. Prepare the quotation: prices per line, charges, Incoterm, payment terms, validity. Submit it for
   approval. A **different** person with finance approval rights approves or returns it.
   **Payment terms** are structured, not typed text. Every new quotation starts with the standard policy:
   **70% advance before dispatch, 30% balance after successful delivery**. Where the buyer has agreed
   something else commercially, choose **Custom split by percentage** (a whole advance percentage from 0 to
   100) or **Custom fixed advance amount** (at most the quotation total). You can add a short note to the
   advance and to the balance, for example "by bank transfer". The balance is always the rest of the total,
   and the editor shows both amounts. The wording the buyer reads is generated from these choices. A
   quotation cannot be submitted or approved until its payment terms add up to its total. A quotation
   prepared before structured terms existed has to be saved again before it can be approved.
3. Approval is blocked while compliance checks are incomplete; the page lists every reason (for
   example "eligibility for Kenya is not reviewed"). Ask compliance to resolve them.
4. The buyer can accept, reject or ask to negotiate. Revise and resubmit when asked. Quotations
   expire after their validity date.
5. **Withdraw** (sales administrators and super administrators): take back a quotation the buyer has
   not answered yet (sent, viewed or in negotiation). Give a reason of at least 10 characters and
   confirm. The quotation becomes **Withdrawn** and is final: the buyer is told and can no longer
   accept it, and the RFQ closes. Every revision, the copy the buyer saw, the messages and the history
   are kept; the reason, who withdrew it and when appear on the quotation and in the audit log (the
   buyer does not see the reason). Drafts, revisions in progress, accepted, rejected and expired
   quotations cannot be withdrawn, nor can any quotation an order was created from. Orders are never
   changed by a withdrawal. To offer the products again, the buyer submits a new RFQ.
   If the quotation's validity has already ended (it is valid through its last valid day), it is
   marked **Expired** instead and you are told so; nothing is withdrawn.

## 3. Sales orders and the five approvals

1. From an accepted quotation, **Create sales order**.
2. The order needs, in order: **sales review → compliance review → inventory confirmation (allocate
   stock, FEFO is proposed) → finance review → final approval**. One person cannot give two of
   these, and the order's creator cannot give the final approval.
3. Compliance and final approval are blocked until every product is approved for the destination
   with verified, current documents. Rejection or cancellation releases reserved stock.
4. **Payment schedule.** The order copies the payment terms the buyer accepted into its own payment
   schedule, checked to the cent against the order total. The order page shows the advance and the
   balance. The schedule is part of the contract and nobody can change it in the application, finance
   included. At the finance review, finance approves against the schedule. The form asks for no figure,
   and any other figure (zero, less or more) is refused. There is no amendment workflow yet. If the
   commercial terms have to change, the quotation must be revised and accepted again before an order is
   created.
5. **Legacy orders** (created before structured payment terms, or from a quotation sent before them,
   which has only free-text terms) have no schedule. For these only, the finance review still asks for
   the verified amount required before dispatch (0 up to the order total), as before. The free-text terms
   are shown unchanged and are never interpreted. The audit log marks these finance approvals as
   `legacy`. SO-2026-00001 already has its 70/30 schedule (from its approved migration) and is unaffected.

## 4. Payments

Payments are never treated as received until finance verifies them against the bank.

1. Buyers report payments with a proof document; you can also **Record payment** yourself.
2. A **different** finance user verifies (amount, date, bank reference) or rejects with a reason
   (**Not received**). If you recorded the payment yourself, you cannot verify or reject it: the
   payment list and detail page show why instead of the buttons, and ask another finance user (or a
   super administrator who did not record it) to review it. This applies to super administrators too.
   Each refused attempt is kept in the audit log.
3. Dispatch needs verified payments covering the order's advance (its payment schedule) or, on a legacy
   order, the amount finance set. Payments awaiting verification, not confirmed or voided never count.
4. Open a payment's reference for its **detail page**: amount, method, transaction reference, dates,
   who recorded and verified it, its history, documents and (for compliance and super administrators)
   its audit events. The side panels show the order's payments and, when the order has a payment
   schedule (for example 70% advance, 30% balance), how this payment counts against the advance and
   the balance.
5. **Void** (finance administrators and super administrators): a payment that is still awaiting
   verification and was entered in error (recorded twice, wrong order, the buyer withdrew the report)
   can be voided with a reason of at least 10 characters. It shows as **Voided**, stops counting
   towards the order, and keeps its record, documents and history. Whoever recorded the payment cannot
   void it. Verified, not confirmed and voided payments are final and can never be voided or deleted.
   **The buyer sees the reason**: it is sent to them word for word in the notification and email about
   the voided payment. Do not include internal notes.
6. **Search**: the payments list searches the payment reference, the buyer's transaction reference,
   the bank reference, the order reference and the buyer's name, and filters by order, buyer company,
   status and a date range (payment date or date recorded), with a choice of sort. The search is in
   the web address, so a searched list can be bookmarked, and **Export CSV** exports exactly the
   searched rows.

**One bank transfer, one payment (P5-D).**
- When you verify, the bank reference is compared ignoring spaces, case and separators.
- If it already verified another payment, verification is refused and the attempt is recorded. Check the
  statement for this payment's own transfer.
- A payment quoting the same transaction reference as another shows a warning. That is not a block: two payers
  can quote the same invoice number.
- There is no override.

## 5. Shipments (operations administrators)

Inventory administrators make an approved order ready by allocating released stock (inventory
confirmation); operations administrators then run the shipment. Approved orders notify operations.

1. Create a shipment from the approved order's reserved batches.
2. Before **Ready for dispatch**: carrier, shipping method and the commercial invoice and packing list.
   The **Export documents** checklist also lists the certificate of origin, certificate of analysis
   and anything the destination's rules require. Documents are uploaded and verified; the system
   never generates certificates.
3. **Dispatch** needs the tracking reference, the verified advance (or a legacy order's verified prepayment)
   and the mandatory export documents.
   Update the status as the shipment moves (in transit, delayed with a reason, delivered).
   **Dispatch is all or nothing.**
   - Every batch is checked again on the dispatch date: still reserved for this order, released, quality approved,
     not expired, and with at least the minimum shelf life Compliance approved for the destination.
   - If any line fails, nothing leaves and the reasons are listed, for example "LOT-7: 120 days left on the dispatch
     date; the Nepal rule for all products requires at least 180".
   - If a dispatch is interrupted, it is completed or undone automatically. Never record stock movements by hand
     to "fix" it.
   - Clicking **Update status** twice does not dispatch twice.
   **One open shipment per order.** Cancel a shipment to prepare a new one; the order returns to approved.
4. **Search**: the shipments list searches the shipment reference, tracking reference, carrier, order
   reference and buyer name, and filters by order, buyer company, status and a date range (created,
   dispatched, ETA or delivered), sorted by last update, creation or ETA. Export CSV follows the search.

## 6. Inventory

- **Receive** creates a batch in quarantine with quality pending. Compliance approves quality and
  **releases** the batch before it can be allocated.
- **Transfer**, **adjust** (with a reason), **reserve** and **release** all write ledger movements;
  quantities are never overwritten. The ledger view shows every movement per batch.
- Alerts: low stock, near expiry (180 days), expired, quarantined, unreleased and ledger discrepancies.
- Allocation follows FEFO (first expiry, first out); stock is reserved atomically, so two orders can
  never take the same units.
- **Products**: create, edit and archive (inventory administrators). Archiving needs a reason and is
  refused while stock is reserved for the product or an open order includes it. Archived products
  leave the buyer catalogue but stay on every RFQ, quotation, order and batch; restore brings one back
  as inactive.
- **Manufacturers**: inventory and compliance administrators add and edit manufacturers, record
  licences and upload documents; only compliance verifies one. Archiving needs a reason and is refused
  while products use the manufacturer or its stock is on hand.
- **Warehouses**: open a warehouse to edit it and its locations. **Deactivate** (with a reason) is
  refused while the warehouse holds stock; a deactivated warehouse accepts no receipts or transfers
  until it is reactivated.

### Exports

Lists with an **Export CSV** button download the current filters as a spreadsheet (orders, payments,
shipments, inventory batches, products, manufacturers, buyers and the audit log). The button appears
only for roles allowed to export that module (see the module matrix in [RBAC.md](RBAC.md)); every
export is recorded in the audit log.

## 7. Compliance

1. **Country profiles**: India (export origin), Nepal and Kenya start **unverified** with only the
   regulator's name. Record the requirements, required documents, product restrictions and the
   official sources you used, then **Verify** the profile. Any change to the rules sends it back to
   review and requires products to be reviewed again.
2. **Eligibility**: for each product and destination, start a review, check the required documents
   (verified and unexpired), the manufacturer's verification and any restrictions, then record a
   decision with your basis: under review, information required, approved, restricted or rejected.
   Approvals expire at the review date or when a document they rely on expires.
3. The system shows "approved by compliance" only as a record of your decision; it never claims a
   product is legally approved for export or import.
4. **Minimum shelf life** (Compliance → Minimum shelf life).
   - Record the minimum number of days a batch must still have before expiry on the day it is dispatched, per
     market, for all products, a therapeutic category or one product, with the regulatory basis and its source.
     The system suggests no values.
   - A second compliance reviewer approves or rejects each rule.
   - The most specific approved rule applies. Allocation skips batches below it.
   - Where no approved rule covers a product, stock can still be reserved, but **dispatch is blocked** until a
     rule is approved.
   - Retiring a rule makes dispatch stricter, never looser.

## 8. Documents

- **Documents** lists controlled documents by record and state (verified, awaiting verification,
  expiring soon, expired, rejected). Upload with type, issuer, dates and expiry.
- Another person verifies each document. Renewals are uploaded as a **new version** on the
  document's page; earlier versions stay on record. Withdraw documents uploaded in error (with a reason).
- Documents of a buyer's company, orders, shipments or payments can be shared with that buyer
  (they then appear in the buyer's **Documents** tab). Every download is logged.

## 9. Enquiries

Visitors without an account write to you through **Contact** and **Request a Quote** on the public
website; staff can also log an enquiry with **New enquiry**. Each gets a reference (`ENQ-2026-00042`).
Staff who handle enquiries are notified in the back office and by email (and at `ENQUIRY_NOTIFY_EMAIL`
when it is set). If a notification email fails, the enquiry is still saved and its page says so.

**The list** shows totals per status (New, Pending, In progress, Contacted, Qualified, Converted,
Rejected) and the archived count. Filter by status, type, priority, country, assigned staff and
submission dates; search reference, name, contact, email, company, phone, subject or country; sort
any column; export the filtered list as CSV if your role may export.

**Each enquiry** opens on its own page with the customer and enquiry details, attachments, and the
internal management sections:

1. **Assignment**: choose who handles it; they get a notification. Reassign or unassign at any time.
2. **Status**: only valid next steps are offered (for example New → Pending → In progress → Contacted
   → Qualified → Converted, or Rejected / Closed). **Priority**: low, medium, high or urgent.
3. **Internal notes** and **Communication history** (log each call, email or meeting with its date and
   what was agreed). Visitors never see notes, communications, assignment or history.
4. **Edit enquiry details** corrects the record and sets a follow-up date; the original submission
   details stay in the history.
5. **Archive** (with a reason) takes it out of the queue; **Restore** brings it back. Archived
   enquiries are read-only.
6. **Delete** (roles with the delete permission only) is a soft delete, allowed only for archived,
   rejected or closed enquiries and never for qualified or converted ones. Deleted enquiries are listed
   under **Deleted** for staff who may restore them, and can be restored there with a reason.

**Enquiry permissions** (super administrators by default) sets, per staff role, which of the thirteen
enquiry actions it may use: view, create, edit, delete, archive, restore, assign, change status,
change priority, add notes, view notes, export and manage permissions. You can only grant or remove
permissions you hold yourself, and only a super administrator can change the super administrator role.

Every change is recorded in the enquiry's history and the audit log. The website never emails the
visitor automatically. A quote request from the website is a lead, not an RFQ: invite the company to
register as a buyer so it can submit RFQs in the portal.

## 10. Staff management (super administrators)

**Inviting someone.** Staff → Invitations → *Invite a staff member*: name, business email, optional
phone and department, and the role. The person receives a link that works once and expires after 48
hours; they choose their own password with it. Nobody ever sets or sends a password for them, and the
account cannot sign in until the invitation is accepted. If the link expired or was lost, use *Send a
new link* (the old link stops working). *Revoke invitation* stops the link at once.

**Changing an account.** Open the person from the Staff list.
- *Edit details*: name, phone, department.
- *Change role*: permissions come only from the role (see the list on the profile and
  [RBAC.md](RBAC.md)). The person is signed out and gets the new permissions at the next sign-in.
- *Deactivate account* signs them out everywhere and blocks sign-in; *Reactivate account* allows it
  again with their existing password.
- Every sensitive action asks for confirmation first. Give a reason; it goes into the audit log.

You cannot change your own role or status, cannot give a role with permissions you do not have, and
the last active super administrator cannot be demoted or deactivated: make a second super
administrator first. The profile's *Activity history* shows the latest events by or about the person.

## 11. Audit log (compliance and super administrators)

Audit log lists events newest first. Filter by date range, module, outcome (success, failure, denied),
user role and action (for example `staff` or `staff.role_changed`), or search by a record or business
reference (`SO-2026-00001`, `ENQ-2026-00004`), an email address, an event id or a request id. Open an
event for the actor, affected record, before and after values, reason, request correlation id and any
other events of the same request. *Export CSV* downloads up to 5,000 matching events; exports are
themselves recorded. Nobody can edit or delete events from the application.

**"Audit record pending" alerts.** These actions are always saved together with their audit event:
- payment verification, rejection and voiding;
- quotation withdrawal;
- order approvals, inventory confirmation (allocation) and rejections. If the audit event cannot be
written, the action is normally undone and the person sees "could not be recorded"; they can try again
later. In the rare case it cannot be undone (local or standalone databases only), the change stays, the person
is told **not to repeat the action**, and everyone with audit access gets an in-app notice *Audit record
pending*. The missing event is written automatically when the API restarts or the record is next changed. To
write it now, run `python -m app.cli recover-audits` on the server. It is safe to repeat and reports
*Recovered / refused / failed*. **Refused** means the pending record no longer matches the business record:
compare the notice with the record's history before doing anything, and do not edit the database by hand.
What follows from the action runs automatically, once, after the audit event is written:
- for an order rejection, releasing its reserved stock;
- for a quotation withdrawal, closing the RFQ;
- the buyer's notice and email, and the staff notices.

Do not send them by hand. If an inventory confirmation could not be recorded, the stock it reserved is
released again automatically, and the person can simply confirm again.

**Payments recorded at the same time.** Two people can report or record payments for the same order at the
same moment. Each payment is checked against the amount still unreported at the instant it is recorded, so
together they can never exceed the order total. The second gets "more than the amount still outstanding". A
double click or a retry after a lost connection does not create a second payment: the form sends the same
submission key and gets the stored payment back. If someone sees "Another payment for this order is being
recorded right now", they wait a moment and try again. If a server stops while recording a payment, the
payment is completed automatically when the API restarts, by `maintenance`, or by
`python -m app.cli recover-audits`. It is never lost or recorded twice.

**"Follow-up failed" alerts.** If one of these follow-ups keeps failing (usually an email the mail server
refuses), it is retried automatically for several hours. Then everyone with audit access gets an in-app
notice *Follow-up failed*, naming the record and the error. The action itself is not repeated; a failed
email never re-rejects an order or releases stock twice. Fix the cause (for example the mail settings), then
run `python -m app.cli recover-audits --retry-failed` on the server. Each recipient who already received the
email is not emailed again.

## 12. Your account and two-step sign-in

Staff accounts use **two-step sign-in**: after your password, you enter a 6-digit code from an
authenticator app on your phone. In production it is required; until you set it up, the back
office sends you to **My account**.

1. **My account → Two-step sign-in → Set up**: confirm your password.
2. In your authenticator app (for example Microsoft Authenticator, Google Authenticator or a
   password manager with one-time codes) add an account with the setup key shown, or tap the link
   on your phone. Enter the code it shows.
3. Save the ten **recovery codes** (download or copy them into a password manager). Each signs you
   in once if you lose your phone. Create new ones from the same panel when you run low.

Lost your phone and your recovery codes? Ask a super administrator: they reset your two-step
sign-in (`POST /api/admin/staff/{id}/mfa/reset`, with a reason that is audited), which signs you out
everywhere; you set it up again at your next sign-in. If no super administrator can sign in, the
host operator can run `python -m app.cli reset-mfa --email ...` (also audited).

**My account** also shows your active sessions; sign out other devices or everywhere. Password
reset is available from the sign-in page. Staff accounts are created by a super administrator.


## Refunds and cancelled orders (P6)

**Cancelling an order that has payments.** Settle any payment awaiting verification first (verify, mark as not
confirmed, or void it); the cancellation is refused until then. Verified payments stay as they are: finance receives a
"Refund due" notice and refunds them on the payment's page. A payment reported for an order that is already cancelled
can no longer be verified; void or reject it.

**Refunding a payment** (finance). Open the verified payment, then *Refunds* → *Request refund*: the amount (at most
what is still refundable) and the reason. Another finance user approves or rejects it, and once the money has left the
bank, records it as paid with the bank reference of the outgoing transfer; the buyer is then told. A request can be
cancelled while it awaits a decision. Nothing is deleted: rejected and cancelled refunds stay listed, and the payment's
history shows every step.

## Schedule changes, receivables, privileged accounts and corrections (P7)

**Changing an order's payment schedule** (finance). On the order, *Payment schedule changes* → propose the new split
with the reason and where the buyer agreed in writing (email date, signed letter). A second finance user approves or
rejects it. Approval replaces the schedule at once and tells the buyer; earlier schedules stay listed. Only possible
before dispatch.

**Receivables** (Payments → *Receivables*). Balances owed on delivered orders, with totals per currency and a CSV. A
reminder can be sent once a day per order. Nothing shows as overdue until the business decides the due period
(`RECEIVABLE_DUE_DAYS`); the page says so.

**Super-admin accounts.** Inviting a super admin or promoting someone to super admin creates a request under Staff →
*Privileged requests*; another super admin must approve it within 7 days. Staff → *Access review* lists every account
with warnings (no two-step sign-in, no sign-in for 90 days, expired invitation); record the review when done.

**Correcting a batch** (inventory). On a quarantined, unreserved batch never used on an order: *Detail corrections* →
the corrected number or dates and the evidence. A quality user approves it. Released or used batches are never
rewritten: block them and receive a new batch instead.

**Correcting a buyer company** (compliance). On the buyer: *Correct company details* (fill in only what changes) or
*Correct the address*, with the reason. The buyer is told. A new legal name, registration number or importer licence
sends an approved company back to review.

**Lists.** Buyers, RFQs, quotations and orders can be narrowed to a date range and sorted; the CSV follows the same
search.

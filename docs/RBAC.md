# Roles and permissions (RBAC)

Permissions are defined in `backend/app/security/rbac.py` and checked by the API on every request
(`require_permission` dependencies). The website hides tabs and buttons a role cannot use, but that is
only convenience: every action is refused by the server without the permission. There are no
per-user permission grants; a staff member's permissions are exactly those of their role, so changing
the role is how permissions change (audited as `staff.role_changed` with both permission lists).

## Roles

| Role | Purpose |
|---|---|
| Super administrator (`super_admin`) | Every staff permission; the only role that manages staff accounts and gives the final order approval. Still subject to segregation of duties. |
| Sales administrator (`sales_admin`) | Website enquiries, buyer companies (not their documents), RFQs, quotation preparation, order creation and the sales review; read-only payments, shipments and compliance. |
| Compliance administrator (`compliance_admin`) | Buyer verification and suspension, buyer documents, compliance order review, batch quality and release decisions, the manufacturer directory and the only role (with super admin) that verifies manufacturers, country rules, eligibility, document verification, the audit log. |
| Inventory administrator (`inventory_admin`) | Products, manufacturers (create, edit, archive, licences and documents; not verification), warehouses and locations, stock receiving and adjustments, batches, stock reservations and order allocation (inventory confirmation), quality/release coordination with compliance, and stock availability so orders are ready for dispatch. No shipment permissions. |
| Finance administrator (`finance_admin`) | Quotation pricing approval, the finance review of orders, recording and verifying payments. |
| Operations administrator (`operations_admin`) | Shipments for approved orders: creation, shipping and export documentation, carrier and tracking details, dispatch, tracking and delivery confirmation; read-only orders, stock, payments and compliance. Cannot approve, price, pay or change stock. |
| Buyer administrator (`buyer_admin`) | The buyer company's account owner: company file, RFQs, accepting quotations, reporting payments. |
| Registered buyer (`buyer`) | Catalogue and RFQs for the own company. |

## Permission matrix

Generated from `rbac.py` (✓ = the role holds the permission).

| Permission | Super | Sales | Compl. | Inv. | Fin. | Ops | Buyer admin | Buyer |
|---|---|---|---|---|---|---|---|---|
| `catalogue:view` | ✓ | ✓ |  | ✓ |  |  | ✓ | ✓ |
| `organization:view_own` |  |  |  |  |  |  | ✓ | ✓ |
| `organization:manage_own` |  |  |  |  |  |  | ✓ |  |
| `admin:access` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |  |
| `buyers:view` | ✓ | ✓ | ✓ |  |  |  |  |  |
| `buyers:documents:view` | ✓ |  | ✓ |  |  |  |  |  |
| `buyers:verify` | ✓ |  | ✓ |  |  |  |  |  |
| `buyers:suspend` | ✓ |  | ✓ |  |  |  |  |  |
| `staff:manage` | ✓ |  |  |  |  |  |  |  |
| `audit:view` | ✓ |  | ✓ |  |  |  |  |  |
| `rfqs:create` |  |  |  |  |  |  | ✓ | ✓ |
| `quotations:respond` |  |  |  |  |  |  | ✓ |  |
| `rfqs:view` | ✓ | ✓ |  | ✓ | ✓ |  |  |  |
| `rfqs:assign` | ✓ | ✓ |  |  |  |  |  |  |
| `rfqs:manage` | ✓ | ✓ |  |  |  |  |  |  |
| `quotations:prepare` | ✓ | ✓ |  |  |  |  |  |  |
| `quotations:approve` | ✓ |  |  |  | ✓ |  |  |  |
| `quotations:withdraw` | ✓ | ✓ |  |  |  |  |  |  |
| `orders:view` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |  |
| `orders:create` | ✓ | ✓ |  |  |  |  |  |  |
| `orders:cancel` | ✓ | ✓ |  |  |  |  |  |  |
| `orders:review_sales` | ✓ | ✓ |  |  |  |  |  |  |
| `orders:review_compliance` | ✓ |  | ✓ |  |  |  |  |  |
| `orders:confirm_inventory` | ✓ |  |  | ✓ |  |  |  |  |
| `orders:review_finance` | ✓ |  |  |  | ✓ |  |  |  |
| `orders:approve` | ✓ |  |  |  |  |  |  |  |
| `payments:view` | ✓ | ✓ |  |  | ✓ | ✓ |  |  |
| `payments:record` | ✓ |  |  |  | ✓ |  |  |  |
| `payments:verify` | ✓ |  |  |  | ✓ |  |  |  |
| `payments:void` | ✓ |  |  |  | ✓ |  |  |  |
| `payments:submit_own` |  |  |  |  |  |  | ✓ |  |
| `shipments:view` | ✓ | ✓ |  |  | ✓ | ✓ |  |  |
| `shipments:manage` | ✓ |  |  |  |  | ✓ |  |  |
| `inventory:view` | ✓ |  | ✓ | ✓ |  | ✓ |  |  |
| `inventory:manage` | ✓ |  |  | ✓ |  |  |  |  |
| `inventory:adjust` | ✓ |  |  | ✓ |  |  |  |  |
| `inventory:release` | ✓ |  | ✓ |  |  |  |  |  |
| `warehouses:manage` | ✓ |  |  | ✓ |  |  |  |  |
| `products:manage` | ✓ |  |  | ✓ |  |  |  |  |
| `manufacturers:view` | ✓ |  | ✓ | ✓ |  |  |  |  |
| `manufacturers:manage` | ✓ |  | ✓ | ✓ |  |  |  |  |
| `manufacturers:verify` | ✓ |  | ✓ |  |  |  |  |  |
| `compliance:view` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |  |
| `compliance:manage` | ✓ |  | ✓ |  |  |  |  |  |
| `enquiries:manage` | ✓ | ✓ |  |  |  |  |  |  |

## Module and action matrix

The admin panel describes each module in terms of seven actions; `backend/app/security/capabilities.py`
maps every action to the permissions above (an action is allowed with ANY of its permissions) and
`/api/auth/me` returns the result for the signed-in staff member as `user.capabilities`. The website uses
it to show tabs, pages and buttons; the API still checks the permissions on every request and answers
`403` otherwise. Generated from the code:

V view · C create · E edit · A archive (archive, deactivate, cancel, withdraw or suspend; never a permanent
delete) · Ap approve (approval or verification decisions) · X export (CSV) · M manage (module-specific
operations: stock movements, assignments, account status).

| Module | Super | Sales | Compl. | Inv. | Fin. | Ops |
|---|---|---|---|---|---|---|
| Dashboard | V | V | V | V | V | V |
| Enquiries | V E A M | V E A M | — | — | — | — |
| Buyers | V A Ap X M | V | V A Ap X M | — | — | — |
| RFQs | V E Ap M | V E Ap M | — | V | V | — |
| Quotations | V C E A Ap | V C E A | — | V | V Ap | — |
| Orders | V C A Ap X | V C A Ap X | V Ap X | V Ap X | V Ap X | V X |
| Payments | V C A Ap X | V | — | — | V C A Ap X | V |
| Shipments | V C E X M | V X | — | — | V X | V C E X M |
| Inventory | V C Ap X M | — | V Ap X | V C X M | — | V X |
| Products | V C E A X | — | V X | V C E A X | — | V X |
| Manufacturers | V C E A Ap X | — | V C E A Ap X | V C E A X | — | — |
| Warehouses | V C E A | — | V | V C E A | — | V |
| Compliance | V C E Ap | V | V C E Ap | V | V | V |
| Product eligibility | V C Ap | V | V C Ap | V | V | V |
| Controlled documents | V C A Ap | V C A | V C A Ap | V C A | V C A Ap | V C A |
| Staff management | V C E A M | — | — | — | — | — |
| Audit logs | V X | — | V X | — | — | — |

Buyer roles have no admin modules. Modules that intentionally cannot be deleted at all: the audit log
(read and export only), payments (financial records), quotations (changed only by revisions and
four-eyes approval) and the stock ledger (movements are appended, never edited). For payments and
quotations, "A" is a controlled, reasoned and audited status change, never a deletion: **void** a
payment that is still awaiting verification (`payments:void`, finance; not by the person who recorded
it; verified, not-confirmed and voided payments are final), and **withdraw** a sent quotation the buyer
has not answered and no order came from (`quotations:withdraw`, sales). Super administrators hold both.

## Shipments and dispatch

Shipments are managed by Operations administrators (and super administrators) only: `shipments:manage`
covers creating shipments, shipping and export documentation, carrier and tracking details and every
status change from preparing to delivered. Inventory administrators hold no shipment permissions; they
make orders ready for dispatch by allocating and reserving released stock (`orders:confirm_inventory`).
Sales and finance keep read-only `shipments:view`. Dispatch still moves the reserved stock out through the
inventory ledger and is audited as before.

P5 rules:

- **Dispatch** stays with `shipments:manage`.
  - The server checks again, per line, the release, quality approval, expiry and approved minimum shelf life of
    every batch, set by compliance (`inventory:release`, `compliance:manage`). Operations cannot override them.
  - Refused dispatches are audited (`shipment.dispatch_refused`).
- **Minimum shelf-life rules**:
  - proposed, approved, rejected and retired with `compliance:manage`;
  - four eyes: the proposer can never decide their own rule, super administrators included (`403 four_eyes`,
    audited);
  - listed with `compliance:view`.
- **Bank references**: one bank transfer verifies one payment (`payments:verify`). There is no override for any
  role. Who could authorise one is an open business decision.

## Manufacturers

Inventory and compliance administrators keep the manufacturer directory (`manufacturers:manage`:
create, edit, archive and restore, record licences, upload documents). Only compliance administrators
(and super administrators) hold `manufacturers:verify` and record the verification decision.

## Staff management rules

- Only `staff:manage` (super administrators) can invite, edit, change roles, activate or deactivate staff.
- Nobody can change their own role or status.
- Nobody can grant a role with permissions they do not hold themselves, or manage an account that has
  permissions they do not hold.
- The last active super administrator cannot be demoted or deactivated.
- Refused attempts are written to the audit log with outcome `denied`.

## Segregation of duties (unchanged)

Quotation approvers cannot approve their own pricing; one person cannot give two order approvals; the
order creator cannot give the final approval; payment and document verifiers must differ from the
person who recorded or uploaded them.

**Payments (P4, four-eyes review).** Whoever recorded a payment can neither verify it nor reject it
(mark it as not received), and cannot void it either. This holds for every role, super administrators
included: holding every permission does not lift segregation of duties, and there is no bypass or
emergency override. Another finance administrator, or a super administrator who did not record the
payment, reviews it. The API enforces the rule twice: the route refuses the recorder (`403 four_eyes`)
and the database update itself only matches a payment recorded by someone else. Refused verifications
and rejections are audited (`payment.verify_refused`, `payment.reject_refused`, outcome `denied`); a
refusal stands even if that audit record cannot be written. Payments a buyer reported are reviewed by
finance as before. Roles without `payments:verify` remain refused (`403 forbidden`).


## Refunds and refused actions (P6)

`payments:refund` (finance admin; super admin through all permissions) requests, approves, rejects, cancels and records
refunds. Four eyes per refund: the requester can neither decide nor record the payout, enforced both in the route
(`403 four_eyes`, audited) and in the database filter. Sales, compliance, inventory and operations cannot refund. In the
capability matrix it appears as `payments.manage`. Order cancellation still needs `orders:cancel`; it is refused while
payments await verification. Every RBAC refusal of a state-changing request is audited (`access.denied`) and rate
limited per account (30 per 10 minutes, then `429`).

## P7 additions

- **Payment-schedule amendments:** `orders:review_finance` (finance admin) asks and decides; never the requester
  (`403 four_eyes`, audited, and in the database filter).
- **Receivables:** `payments:view` sees the report; `payments:verify` sends balance reminders.
- **Privileged staff accounts:** creating a super admin or elevating to super admin needs a second super admin
  (four eyes, 7-day expiry). Access reviews are recorded by super admins.
- **Batch detail correction:** `inventory:manage` asks; `inventory:release` (compliance, the quality decision) approves;
  never the same person.
- **Buyer company correction:** `buyers:verify`, with a reason; a material change returns the company to review.
- **Exports:** RFQs need `rfqs:manage` and quotations `quotations:prepare` (the people who work those lists), shown in
  the capability matrix as `rfqs.export` and `quotations.export`. No role gained or lost any other permission.

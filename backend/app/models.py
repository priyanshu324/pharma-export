"""Request bodies. Every field is length-limited and whitespace-trimmed."""

import re
from datetime import date, timedelta
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

from . import money
from .domain import (
    DEPARTMENTS,
    ENQUIRY_CHANNELS,
    ENQUIRY_DIRECTIONS,
    ENQUIRY_KINDS,
    ENQUIRY_PRIORITIES,
    ENQUIRY_STATUSES,
    ENQUIRY_TYPES,
    ADJUSTMENT_REASONS,
    BUSINESS_CATEGORIES,
    CATALOGUE_TERM_KINDS,
    COUNTRIES,
    INCOTERMS,
    LOCATION_TYPES,
    MANUFACTURER_DOCUMENT_TYPES,
    MANUFACTURER_VERIFICATION,
    MARKETS,
    PAYMENT_METHODS,
    PAYMENT_PLAN_BASES,
    PAYMENT_POLICY_KEYS,
    PRODUCT_CATEGORIES,
    PRODUCT_DOCUMENTS,
    PRODUCT_INTERESTS,
    QUANTITY_UNITS,
    SHIPPING_METHODS,
)
from .security.rbac import STAFF_ROLES

PHONE_RE = re.compile(r"^\+?[0-9][0-9 ()\-]{6,19}$")


def _lower(value: str) -> str:
    return value.strip().lower()


Email = Annotated[EmailStr, AfterValidator(_lower)]


def _blank_to_none(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    return value or None


class Strict(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")


class AccountIn(Strict):
    full_name: str = Field(min_length=2, max_length=120)
    email: Email = Field(max_length=254)
    phone: str = Field(max_length=24)
    password: str = Field(min_length=1, max_length=128)

    @field_validator("phone")
    @classmethod
    def _phone(cls, value: str) -> str:
        if not PHONE_RE.match(value):
            raise ValueError("Enter a phone number with country code, for example +977 1 4xxxxxx.")
        return value


class AddressIn(Strict):
    line1: str = Field(min_length=2, max_length=200)
    line2: Annotated[str | None, AfterValidator(_blank_to_none)] = Field(default=None, max_length=200)
    city: str = Field(min_length=1, max_length=100)
    region: Annotated[str | None, AfterValidator(_blank_to_none)] = Field(default=None, max_length=100)
    postal_code: Annotated[str | None, AfterValidator(_blank_to_none)] = Field(default=None, max_length=20)


class CompanyIn(Strict):
    legal_name: str = Field(min_length=2, max_length=200)
    country: Literal[COUNTRIES]  # type: ignore[valid-type]
    country_other: Annotated[str | None, AfterValidator(_blank_to_none)] = Field(default=None, max_length=80)
    address: AddressIn
    registration_number: str = Field(min_length=2, max_length=64)
    tax_id: Annotated[str | None, AfterValidator(_blank_to_none)] = Field(default=None, max_length=64)

    @model_validator(mode="after")
    def _other_country(self) -> "CompanyIn":
        if self.country == "Other" and not self.country_other:
            raise ValueError("Enter the country where your company is registered.")
        if self.country != "Other":
            self.country_other = None
        return self


class VerificationIn(Strict):
    importer_licence_number: Annotated[str | None, AfterValidator(_blank_to_none)] = Field(default=None, max_length=64)
    importer_licence_authority: Annotated[str | None, AfterValidator(_blank_to_none)] = Field(default=None, max_length=120)
    importer_licence_expiry: date | None = None
    business_category: Literal[BUSINESS_CATEGORIES]  # type: ignore[valid-type]
    product_interests: list[Literal[PRODUCT_INTERESTS]] = Field(min_length=1, max_length=len(PRODUCT_INTERESTS))  # type: ignore[valid-type]

    @field_validator("product_interests")
    @classmethod
    def _unique(cls, value: list[str]) -> list[str]:
        return list(dict.fromkeys(value))

    @model_validator(mode="after")
    def _licence(self) -> "VerificationIn":
        if (self.importer_licence_authority or self.importer_licence_expiry) and not self.importer_licence_number:
            raise ValueError("Enter the importer licence number, or clear the other licence fields.")
        if self.importer_licence_expiry and self.importer_licence_expiry < date.today():
            raise ValueError("The importer licence expiry date is in the past.")
        return self


class RegistrationIn(Strict):
    account: AccountIn
    company: CompanyIn
    verification: VerificationIn
    declaration: Literal[True] = Field(description="The applicant confirms the information is accurate.")


class LoginIn(Strict):
    email: Email = Field(max_length=254)
    password: str = Field(min_length=1, max_length=128)


class EmailIn(Strict):
    email: Email = Field(max_length=254)


class TokenIn(Strict):
    token: str = Field(min_length=20, max_length=200)


class ResetPasswordIn(TokenIn):
    password: str = Field(min_length=1, max_length=128)


class DecisionIn(Strict):
    action: Literal["approve", "reject", "request_info"]
    note: Annotated[str | None, AfterValidator(_blank_to_none)] = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def _note_required(self) -> "DecisionIn":
        if self.action != "approve" and (not self.note or len(self.note) < 10):
            raise ValueError("Write a message to the buyer (at least 10 characters).")
        return self


class PasswordConfirmIn(Strict):
    password: str = Field(min_length=1, max_length=128)


class MfaCodeIn(Strict):
    # A 6-digit authenticator code or a recovery code (xxxxx-xxxxx).
    code: str = Field(min_length=6, max_length=20)


class MfaConfirmIn(Strict):
    password: str = Field(min_length=1, max_length=128)
    code: str = Field(min_length=6, max_length=20)


class NoteIn(Strict):
    note: str = Field(min_length=10, max_length=2000)


class ResubmitIn(Strict):
    note: Annotated[str | None, AfterValidator(_blank_to_none)] = Field(default=None, max_length=2000)


StaffRole = Literal[tuple(sorted(STAFF_ROLES))]  # type: ignore[valid-type]


def _staff_phone(value: str | None) -> str | None:
    if value is not None and not PHONE_RE.match(value):
        raise ValueError("Enter a phone number with the country code, for example +91 22 4000 0000.")
    return value


def _staff_name(value: str | None) -> str | None:
    if value is not None and re.search(r"[\x00-\x1f\x7f]", value):
        raise ValueError("Use a single line without special characters.")
    return value


StaffPhone = Annotated[str | None, AfterValidator(_blank_to_none), AfterValidator(_staff_phone)]
StaffName = Annotated[str, AfterValidator(_staff_name)]


class StaffCreateIn(Strict):
    """Invitation of a new staff member. Permissions come from the role; there are no per-user grants."""

    email: Email = Field(max_length=254)
    full_name: StaffName = Field(min_length=2, max_length=120)
    phone: StaffPhone = Field(default=None, max_length=24)
    department: Literal[DEPARTMENTS] | None = None  # type: ignore[valid-type]
    role: StaffRole  # type: ignore[valid-type]


class StaffUpdateIn(Strict):
    """Profile details; `role` and `status` are also accepted here and go through the same checks as the
    dedicated role and status endpoints."""

    full_name: StaffName | None = Field(default=None, min_length=2, max_length=120)
    phone: StaffPhone = Field(default=None, max_length=24)
    department: Literal[DEPARTMENTS] | None = None  # type: ignore[valid-type]
    role: StaffRole | None = None  # type: ignore[valid-type]
    status: Literal["active", "disabled"] | None = None


class StaffRoleIn(Strict):
    role: StaffRole  # type: ignore[valid-type]
    reason: Annotated[str | None, AfterValidator(_blank_to_none)] = Field(default=None, max_length=500)


class PrivilegedDecisionIn(Strict):
    """P7: a second super administrator's decision on a super administrator invitation or elevation."""
    decision: Literal["approve", "reject"]
    note: str = Field(min_length=5, max_length=500)


class AccessReviewIn(Strict):
    note: str = Field(min_length=10, max_length=2000)


class StaffStatusIn(Strict):
    status: Literal["active", "disabled"]
    reason: Annotated[str | None, AfterValidator(_blank_to_none)] = Field(default=None, max_length=500)


class InvitationRevokeIn(Strict):
    reason: Annotated[str | None, AfterValidator(_blank_to_none)] = Field(default=None, max_length=500)


class InvitationTokenIn(Strict):
    token: str = Field(min_length=20, max_length=200)


class AcceptInvitationIn(Strict):
    token: str = Field(min_length=20, max_length=200)
    password: str = Field(min_length=1, max_length=128)


# ---------------------------------------------------------------- Phase 5: RFQs and quotations

ObjectIdStr = Annotated[str, Field(pattern=r"^[0-9a-f]{24}$")]
OptText = Annotated[str | None, AfterValidator(_blank_to_none)]


class RfqItemIn(Strict):
    product_id: ObjectIdStr
    quantity: int = Field(ge=1, le=money.MAX_QUANTITY)
    unit: Literal[QUANTITY_UNITS]  # type: ignore[valid-type]
    packaging: str = Field(min_length=2, max_length=200)
    notes: OptText = Field(default=None, max_length=500)


class RfqIn(Strict):
    items: list[RfqItemIn] = Field(min_length=1, max_length=25)
    destination_country: Literal[MARKETS]  # type: ignore[valid-type]
    delivery_location: str = Field(min_length=2, max_length=120)
    required_by: date | None = None
    preferred_incoterm: Literal[INCOTERMS] | None = None  # type: ignore[valid-type]
    delivery_requirements: OptText = Field(default=None, max_length=2000)
    buyer_reference: OptText = Field(default=None, max_length=60)

    @field_validator("items")
    @classmethod
    def _distinct_products(cls, items: list[RfqItemIn]) -> list[RfqItemIn]:
        if len({i.product_id for i in items}) != len(items):
            raise ValueError("Each product can appear only once. Combine the quantities into one line.")
        return items

    @field_validator("required_by")
    @classmethod
    def _required_by(cls, value: date | None) -> date | None:
        if value is not None:
            if value < date.today() + timedelta(days=7):
                raise ValueError("Choose a date at least 7 days from today.")
            if value > date.today() + timedelta(days=730):
                raise ValueError("Choose a date within the next two years.")
        return value


class MessageIn(Strict):
    message: str = Field(min_length=10, max_length=2000)


class OptionalNoteIn(Strict):
    note: OptText = Field(default=None, max_length=2000)


class AssignIn(Strict):
    user_id: ObjectIdStr


class InternalNoteIn(Strict):
    body: str = Field(min_length=2, max_length=2000)


class RfqDecisionIn(Strict):
    action: Literal["start_review", "approve", "reject", "request_info"]
    note: OptText = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def _note_required(self) -> "RfqDecisionIn":
        if self.action in {"reject", "request_info"} and (not self.note or len(self.note) < 10):
            raise ValueError("Write a message to the buyer (at least 10 characters).")
        return self


def _unit_price(value: object) -> Decimal | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    return money.parse(value, places=money.UNIT_PRICE_PLACES, maximum=money.MAX_UNIT_PRICE)


def _charge(value: object) -> Decimal:
    return money.parse(value, places=2, maximum=money.MAX_CHARGE)


class QuotationLineIn(Strict):
    product_id: ObjectIdStr
    quantity: int = Field(ge=1, le=money.MAX_QUANTITY)
    unit: Literal[QUANTITY_UNITS]  # type: ignore[valid-type]
    packaging: str = Field(min_length=2, max_length=200)
    # Decimal strings, never floats; blank while the draft is being priced.
    unit_price: str | int | None = None
    batch_id: ObjectIdStr | None = None
    notes: OptText = Field(default=None, max_length=300)

    @field_validator("unit_price", mode="before")
    @classmethod
    def _no_float(cls, value: object) -> object:
        if isinstance(value, float):
            raise ValueError('Send prices as decimal strings, for example "0.0450".')
        return value

    @property
    def price(self) -> Decimal | None:
        return _unit_price(self.unit_price)

    @field_validator("unit_price")
    @classmethod
    def _check_price(cls, value: str | int | None) -> str | int | None:
        _unit_price(value)
        return value


class ChargeIn(Strict):
    label: str = Field(min_length=2, max_length=60)
    amount: str | int

    @field_validator("amount", mode="before")
    @classmethod
    def _no_float(cls, value: object) -> object:
        if isinstance(value, float):
            raise ValueError('Send amounts as decimal strings, for example "250.00".')
        return value

    @field_validator("amount")
    @classmethod
    def _check(cls, value: str | int) -> str | int:
        _charge(value)
        return value

    @property
    def value(self) -> Decimal:
        return _charge(self.amount)


class PaymentPlanIn(Strict):
    """Structured payment terms (P5-A). A named policy fixes the split; the custom policy takes either a whole advance
    percentage or a fixed advance amount. The balance is always the remainder of the quotation total."""

    policy: Literal[PAYMENT_POLICY_KEYS]  # type: ignore[valid-type]
    basis: Literal[PAYMENT_PLAN_BASES] = "percent"  # type: ignore[valid-type]
    advance_percent: int | None = Field(default=None, ge=0, le=100)
    advance_amount: str | None = None
    advance_description: OptText = Field(default=None, max_length=120)
    balance_description: OptText = Field(default=None, max_length=120)

    @field_validator("advance_percent", "advance_amount", mode="before")
    @classmethod
    def _no_float(cls, value: object) -> object:
        if isinstance(value, (float, bool)):
            raise ValueError('Send the advance as a whole percentage or a decimal string, for example "1250.00".')
        return value

    @model_validator(mode="after")
    def _check(self) -> "PaymentPlanIn":
        amount = self.advance_amount if self.advance_amount not in (None, "") else None
        if self.policy != "custom":
            if self.basis != "percent" or self.advance_percent is not None or amount is not None:
                raise ValueError("This policy fixes the split. Choose the custom policy to agree another split.")
        elif self.basis == "percent":
            if self.advance_percent is None:
                raise ValueError("Enter the advance as a whole percentage from 0 to 100.")
            if amount is not None:
                raise ValueError("A percentage split takes no fixed advance amount.")
        else:
            if amount is None:
                raise ValueError("Enter the fixed advance amount.")
            if self.advance_percent is not None:
                raise ValueError("A fixed-amount split takes no percentage.")
            money.parse(amount, places=2, maximum=money.MAX_CHARGE * 100)
        self.advance_amount = amount
        return self

    def inputs(self) -> dict:
        return {"policy": self.policy, "basis": "percent" if self.policy != "custom" else self.basis,
                "advance_percent": self.advance_percent,
                "advance_amount": money.parse(self.advance_amount, places=2, maximum=money.MAX_CHARGE * 100) if self.advance_amount else None,
                "advance_description": self.advance_description, "balance_description": self.balance_description}


class BatchCorrectionIn(Strict):
    """P7: corrected batch details (only the fields given change), with the reason. Quantities are never corrected here."""
    batch_number: Annotated[str | None, AfterValidator(lambda v: v.strip().upper() if v else v)] = Field(
        default=None, min_length=3, max_length=40, pattern=r"^[A-Za-z0-9][A-Za-z0-9\-/]{2,39}$")
    manufacturing_date: date | None = None
    expiry_date: date | None = None
    reason: str = Field(min_length=10, max_length=1000)


class BuyerCorrectionIn(Strict):
    """P7: staff correction of a buyer company's details. Only the fields given change. Legal name, registration number or
    importer licence are material: an approved company goes back to verification."""
    legal_name: str | None = Field(default=None, min_length=2, max_length=200)
    address: AddressIn | None = None
    registration_number: str | None = Field(default=None, min_length=2, max_length=64)
    tax_id: Annotated[str | None, AfterValidator(_blank_to_none)] = Field(default=None, max_length=64)
    importer_licence_number: Annotated[str | None, AfterValidator(_blank_to_none)] = Field(default=None, max_length=64)
    importer_licence_authority: Annotated[str | None, AfterValidator(_blank_to_none)] = Field(default=None, max_length=120)
    importer_licence_expiry: date | None = None
    # Empty (null) fields are left unchanged; removing a tax ID or importer licence must be asked for explicitly.
    clear: list[Literal["tax_id", "importer_licence"]] = Field(default_factory=list, max_length=2)
    reason: str = Field(min_length=10, max_length=1000)


class DecisionNoteIn(Strict):
    decision: Literal["approve", "reject"]
    note: str = Field(min_length=5, max_length=1000)


class ScheduleAmendmentIn(Strict):
    """P7: a proposed change of an order's payment schedule (approved by another finance user)."""
    plan: PaymentPlanIn
    reason: str = Field(min_length=10, max_length=1000)
    buyer_agreement: str = Field(min_length=3, max_length=200)  # reference of the buyer's written agreement (email, signed letter)


class ScheduleAmendmentDecisionIn(Strict):
    decision: Literal["approve", "reject"]
    note: str = Field(min_length=5, max_length=1000)


class QuotationContentIn(Strict):
    version: int = Field(ge=1)
    currency: Literal[tuple(money.CURRENCIES)]  # type: ignore[valid-type]
    lines: list[QuotationLineIn] = Field(min_length=1, max_length=25)
    charges: list[ChargeIn] = Field(default_factory=list, max_length=5)
    incoterm: Literal[INCOTERMS] | None = None  # type: ignore[valid-type]
    incoterm_place: OptText = Field(default=None, max_length=120)
    # P5-A: structured payment terms; omitted keeps the draft's current plan (a new draft starts with the default policy).
    payment_plan: PaymentPlanIn | None = None
    delivery_estimate: OptText = Field(default=None, max_length=200)
    validity_days: int = Field(ge=7, le=90)
    terms: str = Field(default="", max_length=6000)
    notes: OptText = Field(default=None, max_length=1000)

    @field_validator("lines")
    @classmethod
    def _distinct(cls, lines: list[QuotationLineIn]) -> list[QuotationLineIn]:
        if len({line.product_id for line in lines}) != len(lines):
            raise ValueError("Each product can appear only once.")
        return lines


class VersionIn(Strict):
    version: int = Field(ge=1, description="The version of the quotation the change is based on.")


class QuotationWithdrawIn(Strict):
    version: int = Field(ge=1, description="The version of the quotation the withdrawal is based on.")
    reason: str = Field(min_length=10, max_length=1000, description="Why the quotation is withdrawn (kept in its history and the audit log).")


class AcceptQuotationIn(Strict):
    accept_terms: Literal[True] = Field(description="The buyer confirms they accept the quotation and its terms.")
    revision: int = Field(ge=1, description="The revision the buyer reviewed.")
    purchase_order_reference: OptText = Field(default=None, max_length=60)
    note: OptText = Field(default=None, max_length=2000)


class RejectQuotationIn(Strict):
    revision: int = Field(ge=1)
    reason: str = Field(min_length=10, max_length=2000)


# ---------------------------------------------------------------- Phase 6: orders, payments, shipments


def _money(value: object, *, maximum: Decimal = money.MAX_CHARGE * 100) -> Decimal:
    return money.parse(value, places=2, maximum=maximum)


class DecimalString(Strict):
    """Base for bodies with decimal-string money fields (floats refused)."""

    @field_validator("*", mode="before")
    @classmethod
    def _no_float(cls, value: object) -> object:
        if isinstance(value, float):
            raise ValueError('Send amounts as decimal strings, for example "1250.00".')
        return value


class OrderCreateIn(Strict):
    quotation_id: ObjectIdStr


class OrderReviewIn(DecimalString):
    decision: Literal["approve", "reject"]
    note: OptText = Field(default=None, max_length=2000)
    # Finance review only: verified payments must reach this amount before dispatch ("0" = none).
    prepayment_required: str | None = None

    @model_validator(mode="after")
    def _check(self) -> "OrderReviewIn":
        if self.decision == "reject" and (not self.note or len(self.note) < 10):
            raise ValueError("Explain the rejection (at least 10 characters).")
        if self.prepayment_required not in (None, ""):
            _money(self.prepayment_required)
        return self

    @property
    def prepayment(self) -> Decimal | None:
        return None if self.prepayment_required in (None, "") else _money(self.prepayment_required)


class AllocationIn(Strict):
    line_index: int = Field(ge=0, le=24)
    batch_id: ObjectIdStr
    location_id: ObjectIdStr
    quantity: int = Field(ge=1, le=money.MAX_QUANTITY)


class InventoryConfirmIn(Strict):
    # None = use the FEFO proposal. Explicit allocations that differ from FEFO need a note.
    allocations: list[AllocationIn] | None = Field(default=None, max_length=200)
    note: OptText = Field(default=None, max_length=2000)


class ReasonIn(Strict):
    reason: str = Field(min_length=10, max_length=1000)


class RefundIn(DecimalString):
    """P6: a refund requested against one verified payment."""
    amount: str
    reason: str = Field(min_length=10, max_length=1000)

    @field_validator("amount")
    @classmethod
    def _amount(cls, value: str) -> str:
        if _money(value) <= 0:
            raise ValueError("Enter an amount greater than zero.")
        return value

    @property
    def value(self) -> Decimal:
        return _money(self.amount)


class RefundDecisionIn(Strict):
    decision: Literal["approve", "reject"]
    note: str = Field(min_length=5, max_length=1000)


class RefundPaidIn(Strict):
    bank_reference: str = Field(min_length=2, max_length=80, description="The bank reference of the outgoing transfer.")
    paid_on: date
    note: OptText = Field(default=None, max_length=1000)

    @field_validator("paid_on")
    @classmethod
    def _date(cls, value: date) -> date:
        if value > date.today():
            raise ValueError("The payment date cannot be in the future.")
        return value


class PaymentIn(DecimalString):
    amount: str
    payment_date: date
    method: Literal[PAYMENT_METHODS]  # type: ignore[valid-type]
    transaction_reference: str = Field(min_length=2, max_length=80)
    note: OptText = Field(default=None, max_length=1000)
    # Idempotency key the payment form generates for one payment (app/payment_locks.py): resending the same payment with
    # the same key (a double click, a retry after a lost response) returns the stored payment instead of a second one.
    client_token: str | None = Field(default=None, pattern=r"^[A-Za-z0-9-]{16,64}$")

    @field_validator("amount")
    @classmethod
    def _amount(cls, value: str) -> str:
        if _money(value) <= 0:
            raise ValueError("Enter an amount greater than zero.")
        return value

    @field_validator("payment_date")
    @classmethod
    def _date(cls, value: date) -> date:
        if value > date.today():
            raise ValueError("The payment date cannot be in the future.")
        if value < date.today() - timedelta(days=730):
            raise ValueError("The payment date is more than two years ago.")
        return value

    @property
    def value(self) -> Decimal:
        return _money(self.amount)


class PaymentVerifyIn(Strict):
    bank_reference: str = Field(min_length=2, max_length=80, description="The bank's confirmation or statement reference.")
    received_on: date
    note: OptText = Field(default=None, max_length=1000)

    @field_validator("received_on")
    @classmethod
    def _date(cls, value: date) -> date:
        if value > date.today():
            raise ValueError("The receipt date cannot be in the future.")
        return value


class ShipmentCreateIn(Strict):
    shipping_method: Literal[SHIPPING_METHODS] | None = None  # type: ignore[valid-type]
    carrier: OptText = Field(default=None, max_length=120)
    eta: date | None = None


class ShipmentUpdateIn(Strict):
    version: int = Field(ge=1)
    shipping_method: Literal[SHIPPING_METHODS] | None = None  # type: ignore[valid-type]
    carrier: OptText = Field(default=None, max_length=120)
    tracking_reference: OptText = Field(default=None, max_length=80)
    eta: date | None = None


class ShipmentStatusIn(Strict):
    status: Literal["preparing", "ready_for_dispatch", "dispatched", "in_transit", "delivered", "delayed", "cancelled"]
    note: OptText = Field(default=None, max_length=1000)
    location: OptText = Field(default=None, max_length=120)
    dispatch_date: date | None = None
    eta: date | None = None
    # Dispatch only: an idempotency key; repeating the request with the same key returns the dispatched shipment.
    client_token: str | None = Field(default=None, pattern=r"^[A-Za-z0-9-]{16,64}$")

    @model_validator(mode="after")
    def _check(self) -> "ShipmentStatusIn":
        if self.status in {"delayed", "cancelled"} and (not self.note or len(self.note) < 5):
            raise ValueError("Give the reason (at least 5 characters).")
        if self.dispatch_date and self.dispatch_date > date.today():
            raise ValueError("The dispatch date cannot be in the future.")
        return self


# ---------------------------------------------------------------- Phase 7: catalogue administration and inventory

Code = Annotated[str, AfterValidator(lambda v: v.strip().upper())]


class WarehouseIn(Strict):
    code: Code = Field(min_length=2, max_length=20, pattern=r"^[A-Za-z0-9][A-Za-z0-9-]{1,19}$")
    name: str = Field(min_length=2, max_length=120)
    country: str = Field(min_length=2, max_length=80)
    address: OptText = Field(default=None, max_length=400)
    licence_reference: OptText = Field(default=None, max_length=120)
    status: Literal["active", "inactive"] = "active"


class LocationIn(Strict):
    code: Code = Field(min_length=1, max_length=30, pattern=r"^[A-Za-z0-9][A-Za-z0-9-]{0,29}$")
    type: Literal[LOCATION_TYPES]  # type: ignore[valid-type]
    description: OptText = Field(default=None, max_length=200)
    temperature_range: OptText = Field(default=None, max_length=60)
    status: Literal["active", "inactive"] = "active"


class BatchCreateIn(Strict):
    """Receive a new batch: creates it in quarantine and records the first receipt."""

    product_id: ObjectIdStr
    manufacturer_id: ObjectIdStr | None = None
    batch_number: Code = Field(min_length=3, max_length=40, pattern=r"^[A-Za-z0-9][A-Za-z0-9\-/]{2,39}$")
    manufacturing_date: date
    expiry_date: date
    unit: Literal[QUANTITY_UNITS]  # type: ignore[valid-type]
    quantity: int = Field(ge=1, le=money.MAX_QUANTITY)
    location_id: ObjectIdStr
    packaging: OptText = Field(default=None, max_length=400)
    storage_conditions: OptText = Field(default=None, max_length=300)
    country_restrictions: list[Literal[MARKETS]] = Field(default_factory=list)  # type: ignore[valid-type]
    supplier_reference: OptText = Field(default=None, max_length=80)
    note: OptText = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def _dates(self) -> "BatchCreateIn":
        if self.expiry_date <= self.manufacturing_date:
            raise ValueError("The expiry date must be after the manufacturing date.")
        if self.manufacturing_date > date.today():
            raise ValueError("The manufacturing date cannot be in the future.")
        return self


class ReceiveIn(Strict):
    location_id: ObjectIdStr
    quantity: int = Field(ge=1, le=money.MAX_QUANTITY)
    supplier_reference: OptText = Field(default=None, max_length=80)
    note: OptText = Field(default=None, max_length=1000)


class TransferIn(Strict):
    from_location_id: ObjectIdStr
    to_location_id: ObjectIdStr
    quantity: int = Field(ge=1, le=money.MAX_QUANTITY)
    note: OptText = Field(default=None, max_length=1000)


class AdjustIn(Strict):
    location_id: ObjectIdStr
    delta: int = Field(ge=-money.MAX_QUANTITY, le=money.MAX_QUANTITY)
    reason: Literal[ADJUSTMENT_REASONS]  # type: ignore[valid-type]
    note: str = Field(min_length=5, max_length=1000)


class ReserveIn(Strict):
    location_id: ObjectIdStr
    quantity: int = Field(ge=1, le=money.MAX_QUANTITY)
    reference: str = Field(min_length=2, max_length=120)
    note: OptText = Field(default=None, max_length=1000)


class QualityIn(Strict):
    quality_status: Literal["approved", "rejected"]
    note: str = Field(min_length=5, max_length=2000)


class ReleaseIn(Strict):
    status: Literal["released", "blocked", "quarantine"]
    note: str = Field(min_length=5, max_length=2000)


class ProductIn(Strict):
    slug: str = Field(min_length=3, max_length=120, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
    name: str = Field(min_length=2, max_length=160)
    generic_name: str = Field(min_length=2, max_length=160)
    strength: str = Field(min_length=1, max_length=60)
    dosage_form: str = Field(min_length=2, max_length=80)
    therapeutic_category: str = Field(min_length=2, max_length=80)
    category: Literal[PRODUCT_CATEGORIES]  # type: ignore[valid-type]
    description: str = Field(min_length=10, max_length=2000)
    packaging: str = Field(min_length=3, max_length=400)
    storage: str = Field(min_length=3, max_length=300)
    documentation: list[Literal[PRODUCT_DOCUMENTS]] = Field(default_factory=list)  # type: ignore[valid-type]
    manufacturer_id: ObjectIdStr
    eligible_countries: list[Literal[MARKETS]] = Field(default_factory=list)  # type: ignore[valid-type]
    reorder_level: int | None = Field(default=None, ge=0, le=money.MAX_QUANTITY)
    status: Literal["active", "inactive"] = "active"

    @field_validator("documentation", "eligible_countries")
    @classmethod
    def _unique(cls, value: list[str]) -> list[str]:
        return list(dict.fromkeys(value))


class ManufacturerPermissionIn(Strict):
    type: Literal[MANUFACTURER_DOCUMENT_TYPES]  # type: ignore[valid-type]
    number: str = Field(min_length=2, max_length=80)
    issued_by: OptText = Field(default=None, max_length=160)
    valid_until: date | None = None
    scope: OptText = Field(default=None, max_length=300)


class ManufacturerContactIn(Strict):
    name: OptText = Field(default=None, max_length=120)
    email: Annotated[EmailStr | None, AfterValidator(lambda v: v.lower() if v else v)] = None
    phone: OptText = Field(default=None, max_length=40)
    address: OptText = Field(default=None, max_length=400)
    website: OptText = Field(default=None, max_length=200)


class ManufacturerIn(Strict):
    name: str = Field(min_length=2, max_length=200)
    legal_name: OptText = Field(default=None, max_length=200)
    country: str = Field(min_length=2, max_length=80)
    disclosure: Literal["buyers", "on_request"] = "on_request"
    contact: ManufacturerContactIn = Field(default_factory=ManufacturerContactIn)
    permissions: list[ManufacturerPermissionIn] = Field(default_factory=list, max_length=50)


class ManufacturerVerifyIn(Strict):
    status: Literal[MANUFACTURER_VERIFICATION]  # type: ignore[valid-type]
    note: str = Field(min_length=5, max_length=2000)


class TermIn(Strict):
    kind: Literal[CATALOGUE_TERM_KINDS]  # type: ignore[valid-type]
    value: str = Field(min_length=2, max_length=80)


# ---------------------------------------------------------------- public website enquiries

# Control characters (including line breaks) are never valid in one-line fields: they have no place in
# a name or company and would be dangerous if a value ever reached an email header.
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_CONTROL_EXCEPT_NEWLINE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def _one_line(value: str | None) -> str | None:
    if value is None:
        return None
    if _CONTROL.search(value):
        raise ValueError("Use a single line without special characters.")
    return value


def _clean_text(value: str) -> str:
    """Free text: unify line breaks and drop control characters other than line breaks and tabs."""
    return _CONTROL_EXCEPT_NEWLINE.sub("", value.replace("\r\n", "\n").replace("\r", "\n")).strip()


def _optional_phone(value: str | None) -> str | None:
    if value is not None and not PHONE_RE.match(value):
        raise ValueError("Enter a phone number with the country code, for example +977 1 4000000.")
    return value


OneLine = Annotated[str, AfterValidator(_one_line)]
OptionalOneLine = Annotated[str | None, AfterValidator(_blank_to_none), AfterValidator(_one_line)]


class EnquiryIn(Strict):
    """Contact message, business enquiry or quote request from the public website (no account needed)."""

    kind: Literal[ENQUIRY_KINDS]  # type: ignore[valid-type]
    name: OneLine = Field(min_length=2, max_length=120)
    email: Email = Field(max_length=254)
    phone: Annotated[str | None, AfterValidator(_blank_to_none), AfterValidator(_optional_phone)] = Field(default=None, max_length=24)
    company: OptionalOneLine = Field(default=None, max_length=160)
    country: OptionalOneLine = Field(default=None, max_length=80)
    enquiry_type: Literal[ENQUIRY_TYPES] | None = None  # type: ignore[valid-type]
    subject: OptionalOneLine = Field(default=None, max_length=200)
    source_page: OptionalOneLine = Field(default=None, max_length=120)
    product_interests: list[Annotated[OneLine, Field(min_length=1, max_length=200)]] = Field(default_factory=list, max_length=10)
    quantity: OptionalOneLine = Field(default=None, max_length=120)
    message: Annotated[str, AfterValidator(_clean_text)] = Field(default="", max_length=2000)
    # Idempotency key the form generates for one set of answers: resending the same answers with the
    # same key (a double click, a retry after a dropped connection) returns the stored enquiry.
    client_token: str | None = Field(default=None, pattern=r"^[A-Za-z0-9-]{16,64}$")
    # Honeypot: a field people never see. Anything typed into it means an automated submission.
    website: str | None = Field(default=None, max_length=200)

    def missing_fields(self) -> dict[str, str]:
        """Fields this kind of enquiry needs, with the message to show next to each missing one."""
        required = ENQUIRY_REQUIRED[self.kind]
        return {field: message for field, message in required.items() if not getattr(self, field)}

    @model_validator(mode="after")
    def _drop_unrelated(self) -> "EnquiryIn":
        # Fields that do not belong to this kind of enquiry are dropped rather than stored.
        self.product_interests = list(dict.fromkeys(p.strip() for p in self.product_interests if p.strip()))
        if self.kind != "business":
            self.enquiry_type = None
        if self.kind != "quote":
            self.product_interests = []
            self.quantity = None
        if self.kind == "contact":
            self.company = self.country = None
        return self


ENQUIRY_REQUIRED: dict[str, dict[str, str]] = {
    "contact": {"message": "Enter your message."},
    "business": {"company": "Enter your company name.", "country": "Enter your country.",
                 "enquiry_type": "Select the type of enquiry.", "message": "Enter your message."},
    "quote": {"company": "Enter your company name.", "country": "Enter the destination country.",
              "product_interests": "Select the product or category you are interested in.",
              "quantity": "Enter the quantity you need."},
}


class EnquiryReceiptOut(BaseModel):
    """Everything a visitor learns about a stored enquiry: our reference, never staff fields."""

    reference: str
    duplicate: bool = Field(description="True when these answers were already received; nothing new was stored.")
    message: str


class EnquiryStatusIn(Strict):
    status: Literal[ENQUIRY_STATUSES[1:]]  # type: ignore[valid-type]  # "new" is only ever set on arrival
    note: Annotated[str | None, AfterValidator(_blank_to_none)] = Field(default=None, max_length=2000)
    version: int = Field(ge=1)


class EnquiryPriorityIn(Strict):
    priority: Literal[ENQUIRY_PRIORITIES]  # type: ignore[valid-type]
    reason: Annotated[str | None, AfterValidator(_blank_to_none)] = Field(default=None, max_length=1000)
    version: int = Field(ge=1)


class EnquiryAssignIn(Strict):
    user_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{24}$")  # None: unassign
    version: int = Field(ge=1)


class EnquiryNoteIn(Strict):
    note: Annotated[str, AfterValidator(_clean_text)] = Field(min_length=1, max_length=2000)


class EnquiryAdminCreateIn(Strict):
    kind: Literal[ENQUIRY_KINDS] = "business"  # type: ignore[valid-type]
    name: OneLine = Field(min_length=2, max_length=120)
    contact_person: OptionalOneLine = Field(default=None, max_length=120)
    email: Email = Field(max_length=254)
    phone: Annotated[str | None, AfterValidator(_blank_to_none), AfterValidator(_optional_phone)] = Field(default=None, max_length=24)
    company: OptionalOneLine = Field(default=None, max_length=160)
    country: OptionalOneLine = Field(default=None, max_length=80)
    city: OptionalOneLine = Field(default=None, max_length=100)
    address: OptionalOneLine = Field(default=None, max_length=300)
    enquiry_type: Literal[ENQUIRY_TYPES] | None = None  # type: ignore[valid-type]
    subject: OptionalOneLine = Field(default=None, max_length=200)
    source_page: OptionalOneLine = Field(default="admin_panel", max_length=120)
    product_interests: list[Annotated[OneLine, Field(min_length=1, max_length=200)]] = Field(default_factory=list, max_length=10)
    quantity: OptionalOneLine = Field(default=None, max_length=120)
    message: Annotated[str, AfterValidator(_clean_text)] = Field(default="", max_length=2000)
    priority: Literal[ENQUIRY_PRIORITIES] = "medium"  # type: ignore[valid-type]
    status: Literal[ENQUIRY_STATUSES] = "new"  # type: ignore[valid-type]
    follow_up_date: date | None = None
    assigned_to: str | None = Field(default=None, pattern=r"^[0-9a-f]{24}$")

    @model_validator(mode="after")
    def _clean_items(self) -> "EnquiryAdminCreateIn":
        self.product_interests = list(dict.fromkeys(p.strip() for p in self.product_interests if p.strip()))
        return self


class EnquiryEditIn(Strict):
    version: int = Field(ge=1)
    kind: Literal[ENQUIRY_KINDS] | None = None  # type: ignore[valid-type]
    name: OneLine | None = Field(default=None, min_length=2, max_length=120)
    contact_person: OptionalOneLine = Field(default=None, max_length=120)
    email: Email | None = Field(default=None, max_length=254)
    phone: Annotated[str | None, AfterValidator(_blank_to_none), AfterValidator(_optional_phone)] = Field(default=None, max_length=24)
    company: OptionalOneLine = Field(default=None, max_length=160)
    country: OptionalOneLine = Field(default=None, max_length=80)
    city: OptionalOneLine = Field(default=None, max_length=100)
    address: OptionalOneLine = Field(default=None, max_length=300)
    enquiry_type: Literal[ENQUIRY_TYPES] | None = None  # type: ignore[valid-type]
    subject: OptionalOneLine = Field(default=None, max_length=200)
    source_page: OptionalOneLine = Field(default=None, max_length=120)
    product_interests: list[Annotated[OneLine, Field(min_length=1, max_length=200)]] | None = Field(default=None, max_length=10)
    quantity: OptionalOneLine = Field(default=None, max_length=120)
    message: Annotated[str | None, AfterValidator(_clean_text)] = Field(default=None, max_length=2000)
    follow_up_date: date | None = None

    @model_validator(mode="after")
    def _clean_items(self) -> "EnquiryEditIn":
        if self.product_interests is not None:
            self.product_interests = list(dict.fromkeys(p.strip() for p in self.product_interests if p.strip()))
        return self


class EnquiryCommunicationIn(Strict):
    """A call, email or meeting with the enquirer, logged by staff."""

    channel: Literal[ENQUIRY_CHANNELS]  # type: ignore[valid-type]
    direction: Literal[ENQUIRY_DIRECTIONS] = "outbound"  # type: ignore[valid-type]
    occurred_on: date | None = None  # defaults to today; never in the future
    summary: Annotated[str, AfterValidator(_clean_text)] = Field(min_length=5, max_length=2000)

    @field_validator("occurred_on")
    @classmethod
    def _not_future(cls, v: date | None) -> date | None:
        if v is not None and v > date.today() + timedelta(days=1):
            raise ValueError("The contact date cannot be in the future.")
        return v


class EnquiryUndeleteIn(Strict):
    reason: Annotated[str, AfterValidator(_clean_text)] = Field(min_length=5, max_length=1000)


class EnquiryReasonVersionIn(Strict):
    reason: Annotated[str, AfterValidator(_clean_text)] = Field(min_length=5, max_length=1000)
    version: int = Field(ge=1)


class EnquiryRolePermissionsIn(Strict):
    permissions: list[str] = Field(max_length=20)
    reason: Annotated[str | None, AfterValidator(_blank_to_none)] = Field(default=None, max_length=1000)

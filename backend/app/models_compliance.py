"""Request bodies for Phase 8: country profiles, eligibility decisions, controlled documents and export checklists."""

from datetime import date
from typing import Literal

from pydantic import Field, model_validator

from .domain import (COUNTRY_ROLES, DOCUMENT_OWNERS, ELIGIBILITY_DECISIONS, MARKETS, PROFILE_VERIFICATION, REGISTRATION_STATUSES,
                     REQUIREMENT_SCOPES)
from .models import OptText, Strict

Reason = Field(min_length=5, max_length=1000)


class CountryCreateIn(Strict):
    code: str = Field(pattern=r"^[A-Z]{2}$")
    name: str = Field(min_length=2, max_length=80)
    roles: list[Literal[COUNTRY_ROLES]] = Field(min_length=1, max_length=2)  # type: ignore[valid-type]
    authority_name: str = Field(min_length=2, max_length=200)
    reason: str = Reason


class CountryUpdateIn(Strict):
    version: int = Field(ge=1)
    name: str = Field(min_length=2, max_length=80)
    roles: list[Literal[COUNTRY_ROLES]] = Field(min_length=1, max_length=2)  # type: ignore[valid-type]
    authority_name: str = Field(min_length=2, max_length=200)
    authority_website: OptText = Field(default=None, max_length=300, pattern=r"^https://[^\s]+$")
    product_registration_requirements: OptText = Field(default=None, max_length=4000)
    importer_licence_requirements: OptText = Field(default=None, max_length=4000)
    reason: str = Reason


class RequirementIn(Strict):
    version: int = Field(ge=1)
    scope: Literal[REQUIREMENT_SCOPES]  # type: ignore[valid-type]
    document_type: str = Field(min_length=2, max_length=60, pattern=r"^[a-z_]+$")
    mandatory: bool = True
    note: OptText = Field(default=None, max_length=500)
    reason: str = Reason


class RestrictionIn(Strict):
    version: int = Field(ge=1)
    product_id: OptText = Field(default=None, pattern=r"^[0-9a-f]{24}$")
    therapeutic_category: OptText = Field(default=None, max_length=80)
    rule: str = Field(min_length=3, max_length=1000)
    reason: str = Reason


class SourceIn(Strict):
    version: int = Field(ge=1)
    title: str = Field(min_length=2, max_length=300)
    url: OptText = Field(default=None, max_length=500, pattern=r"^https://[^\s]+$")
    accessed_on: date | None = None
    reason: str = Reason


class RemoveItemIn(Strict):
    version: int = Field(ge=1)
    reason: str = Reason


class CountryReviewIn(Strict):
    version: int = Field(ge=1)
    status: Literal[PROFILE_VERIFICATION]  # type: ignore[valid-type]
    note: str = Field(min_length=5, max_length=2000)


class EligibilityOpenIn(Strict):
    product_id: str = Field(pattern=r"^[0-9a-f]{24}$")
    country_code: str = Field(pattern=r"^[A-Z]{2}$")


class EligibilityDecisionIn(Strict):
    version: int = Field(ge=1)
    status: Literal[ELIGIBILITY_DECISIONS]  # type: ignore[valid-type]
    registration_status: Literal[REGISTRATION_STATUSES]  # type: ignore[valid-type]
    registration_number: OptText = Field(default=None, max_length=80)
    registration_expiry: date | None = None
    note: str = Field(min_length=5, max_length=2000)
    restrictions_acknowledged: bool = False


class DocumentUploadIn(Strict):
    owner_type: Literal[DOCUMENT_OWNERS]  # type: ignore[valid-type]
    owner_id: str = Field(pattern=r"^[0-9a-f]{24}$")
    document_type: str = Field(min_length=2, max_length=60, pattern=r"^[a-z_]+$")
    title: str = Field(min_length=2, max_length=200)
    reference_number: OptText = Field(default=None, max_length=120)
    issued_by: OptText = Field(default=None, max_length=200)
    issue_date: date | None = None
    expiry_date: date | None = None
    buyer_visible: bool = False
    supersedes: OptText = Field(default=None, pattern=r"^[0-9a-f]{24}$")

    @model_validator(mode="after")
    def _dates(self) -> "DocumentUploadIn":
        if self.issue_date and self.expiry_date and self.expiry_date <= self.issue_date:
            raise ValueError("The expiry date must be after the issue date.")
        if self.issue_date and self.issue_date > date.today():
            raise ValueError("The issue date cannot be in the future.")
        return self


class DocumentVerifyIn(Strict):
    decision: Literal["verified", "rejected"]
    note: str = Field(min_length=5, max_length=1000)


class DocumentWithdrawIn(Strict):
    reason: str = Field(min_length=10, max_length=1000)


class ExportNotApplicableIn(Strict):
    not_applicable: bool
    reason: OptText = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def _reason(self) -> "ExportNotApplicableIn":
        if self.not_applicable and not (self.reason and len(self.reason) >= 10):
            raise ValueError("Explain in at least 10 characters why this document is not needed.")
        return self


# ---------------------------------------------------------------- P5-C: minimum remaining shelf life


class ShelfLifeRuleIn(Strict):
    """A minimum remaining shelf-life rule as Compliance found it in a regulatory requirement. It counts only once another
    compliance user approves it. The values come from the requirement: the platform suggests none."""
    market: Literal[MARKETS]  # type: ignore[valid-type]
    scope: Literal["market", "category", "product"]
    product_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{24}$")
    therapeutic_category: OptText = Field(default=None, max_length=80)
    min_remaining_days: int = Field(ge=0, le=3650)
    basis: str = Field(min_length=10, max_length=2000, description="The regulatory requirement (and its source) this rule records.")
    effective_from: date

    @model_validator(mode="after")
    def _scope(self) -> "ShelfLifeRuleIn":
        if self.scope == "product" and (not self.product_id or self.therapeutic_category):
            raise ValueError("A product rule names the product (and no category).")
        if self.scope == "category" and (not self.therapeutic_category or self.product_id):
            raise ValueError("A category rule names the therapeutic category (and no product).")
        if self.scope == "market" and (self.product_id or self.therapeutic_category):
            raise ValueError("A rule for the whole market names no product or category.")
        return self


class ShelfLifeDecisionIn(Strict):
    version: int = Field(ge=1)
    decision: Literal["approve", "reject"]
    note: str = Field(min_length=5, max_length=2000)


class ShelfLifeRetireIn(Strict):
    version: int = Field(ge=1)
    reason: str = Field(min_length=10, max_length=2000)

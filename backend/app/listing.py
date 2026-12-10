"""Shared list-search rules for the admin lists (P7: sorting and date ranges on buyers, RFQs, quotations and orders,
the same rules the payment and shipment lists use since Batch 2).

Dates are whole days in UTC, both ends inclusive. Sort keys are whitelisted per list (FastAPI rejects anything else
before the handler runs), and every sort ends with _id so paging is stable.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from .errors import ApiError


def check_range(date_from: date | None, date_to: date | None) -> None:
    if date_from and date_to and date_to < date_from:
        raise ApiError(422, "validation_error", "The end date is before the start date.", fields={"to": "Choose a later date."})


def day_span(field: str, date_from: date | None, date_to: date | None) -> dict[str, Any]:
    """A filter for `field` within the given days (empty when neither end is given). Validates the range."""
    check_range(date_from, date_to)
    span: dict[str, datetime] = {}
    if date_from:
        span["$gte"] = datetime.combine(date_from, time.min, UTC)
    if date_to:
        span["$lt"] = datetime.combine(date_to + timedelta(days=1), time.min, UTC)
    return {field: span} if span else {}


def sort_spec(field: str, direction: int) -> list[tuple[str, int]]:
    return [(field, direction), ("_id", direction)]

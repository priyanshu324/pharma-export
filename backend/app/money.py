"""Decimal-safe money for quotations.

Amounts are `decimal.Decimal` in Python, `Decimal128` in MongoDB and fixed-point
strings in the API ("1234.50"); binary floats are never accepted. Unit prices
keep up to four decimal places (pharmaceutical unit prices are often fractions
of a cent). Each line total and charge is rounded half-up to the currency's
minor unit, and the quotation totals are exact sums of those rounded amounts,
so the figures a buyer sees always add up.

Only USD is enabled. Adding a currency means adding it to CURRENCIES; nothing
else assumes two decimal places.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Context, Decimal, InvalidOperation, localcontext
from typing import Any

from bson.decimal128 import Decimal128


@dataclass(frozen=True)
class Currency:
    code: str
    name: str
    minor_units: int  # ISO 4217 exponent

    @property
    def quantum(self) -> Decimal:
        return Decimal(1).scaleb(-self.minor_units)


CURRENCIES: dict[str, Currency] = {
    "USD": Currency("USD", "US dollar", 2),
}
DEFAULT_CURRENCY = "USD"

UNIT_PRICE_PLACES = 4
MAX_UNIT_PRICE = Decimal("1000000")
MAX_CHARGE = Decimal("10000000")
MAX_QUANTITY = 10_000_000

# 34 significant digits: exactly what Decimal128 stores.
_CONTEXT = Context(prec=34, rounding=ROUND_HALF_UP)


def currency(code: str) -> Currency:
    try:
        return CURRENCIES[code]
    except KeyError as exc:
        raise ValueError(f"Unsupported currency: {code}") from exc


def parse(value: Any, *, places: int, maximum: Decimal) -> Decimal:
    """Parse a decimal string, int or Decimal. Floats are refused: they cannot represent money exactly."""
    if isinstance(value, (bool, float)):
        raise ValueError('Send amounts as decimal strings, for example "12.50".')
    try:
        amount = value if isinstance(value, Decimal) else Decimal(str(value).strip())
    except (InvalidOperation, ValueError) as exc:
        raise ValueError("Enter a valid amount, for example 12.50.") from exc
    if not amount.is_finite():
        raise ValueError("Enter a valid amount, for example 12.50.")
    if amount < 0:
        raise ValueError("Amounts cannot be negative.")
    if amount > maximum:
        raise ValueError(f"Amounts cannot exceed {maximum:,}.")
    exponent = amount.as_tuple().exponent
    if isinstance(exponent, int) and -exponent > places:
        raise ValueError(f"Use at most {places} decimal places.")
    return amount


def round_money(amount: Decimal, code: str) -> Decimal:
    with localcontext(_CONTEXT):
        return amount.quantize(currency(code).quantum, rounding=ROUND_HALF_UP)


def line_total(quantity: int, unit_price: Decimal, code: str) -> Decimal:
    with localcontext(_CONTEXT):
        return round_money(Decimal(quantity) * unit_price, code)


def totals(line_totals: Iterable[Decimal], charges: Iterable[Decimal], code: str) -> dict[str, Decimal]:
    with localcontext(_CONTEXT):
        subtotal = sum((round_money(t, code) for t in line_totals), Decimal(0))
        charges_total = sum((round_money(c, code) for c in charges), Decimal(0))
        return {
            "subtotal": round_money(subtotal, code),
            "charges_total": round_money(charges_total, code),
            "total": round_money(subtotal + charges_total, code),
        }


def to_bson(amount: Decimal | None) -> Decimal128 | None:
    return None if amount is None else Decimal128(amount)


def from_bson(value: Any) -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, Decimal128):
        return value.to_decimal()
    return Decimal(str(value))


def money_str(amount: Decimal | None, code: str) -> str | None:
    """A monetary amount as a fixed-point string with the currency's minor units: "1234.50"."""
    return None if amount is None else str(round_money(amount, code))


def price_str(amount: Decimal | None, code: str) -> str | None:
    """A unit price: at least the currency's minor units, more only when the price has them ("0.0345")."""
    if amount is None:
        return None
    with localcontext(_CONTEXT):
        exponent = amount.normalize().as_tuple().exponent
        places = max(currency(code).minor_units, -exponent if isinstance(exponent, int) else 0)
        return str(amount.quantize(Decimal(1).scaleb(-min(places, UNIT_PRICE_PLACES))))

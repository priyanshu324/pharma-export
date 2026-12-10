"""Decimal-safe pricing: rounding, totals, parsing and storage round trips (no database)."""

from decimal import Decimal

import pytest
from bson.decimal128 import Decimal128

from app import money
from app.models import ChargeIn, QuotationLineIn

D = Decimal


@pytest.mark.parametrize(
    ("quantity", "unit_price", "expected"),
    [
        (3, "0.3333", "1.00"),  # 0.9999 rounds half-up to the cent
        (1, "0.125", "0.13"),  # half-up, not banker's rounding
        (1, "0.005", "0.01"),
        (7, "0.0145", "0.10"),  # 0.1015
        (10, "12.3456", "123.46"),
        (1000, "0.0450", "45.00"),
        (10_000_000, "1000000", "10000000000000.00"),  # largest line: exact
    ],
)
def test_line_totals_round_half_up_to_cents(quantity, unit_price, expected):
    assert money.money_str(money.line_total(quantity, D(unit_price), "USD"), "USD") == expected


def test_totals_are_exact_sums_of_rounded_lines():
    # Three lines of 0.333 each round to 0.33, so the subtotal is 0.99: what the buyer sees adds up.
    lines = [money.line_total(1, D("0.333"), "USD") for _ in range(3)]
    sums = money.totals(lines, [D("0.10"), D("0.20")], "USD")
    assert {k: str(v) for k, v in sums.items()} == {"subtotal": "0.99", "charges_total": "0.30", "total": "1.29"}


def test_binary_float_artefacts_cannot_appear():
    sums = money.totals([], [D("0.1"), D("0.2")], "USD")
    assert sums["total"] == D("0.30")  # with floats this would be 0.30000000000000004


@pytest.mark.parametrize("value", [1.5, True, "-1", "abc", "NaN", "Infinity", "1.23456", "1000000.01"])
def test_unit_price_parsing_refuses_unsafe_values(value):
    with pytest.raises(ValueError):
        money.parse(value, places=money.UNIT_PRICE_PLACES, maximum=money.MAX_UNIT_PRICE)


def test_unit_price_parsing_accepts_strings_and_ints():
    assert money.parse(" 0.0450 ", places=4, maximum=money.MAX_UNIT_PRICE) == D("0.0450")
    assert money.parse(12, places=4, maximum=money.MAX_UNIT_PRICE) == D(12)


@pytest.mark.parametrize(("value", "expected"), [("0.0345", "0.0345"), ("2.5", "2.50"), ("12", "12.00"), ("1.2000", "1.20")])
def test_unit_prices_keep_their_precision_but_at_least_cents(value, expected):
    assert money.price_str(D(value), "USD") == expected


def test_decimal128_round_trip_is_exact():
    value = D("123456789012.3456")
    stored = money.to_bson(value)
    assert isinstance(stored, Decimal128)
    assert money.from_bson(stored) == value
    assert money.to_bson(None) is None and money.from_bson(None) is None


def test_currency_registry_is_the_only_source_of_minor_units():
    assert money.currency("USD").minor_units == 2
    with pytest.raises(ValueError):
        money.currency("EUR")  # not enabled yet; adding it to CURRENCIES is all that is needed


def test_request_models_refuse_float_amounts():
    with pytest.raises(ValueError):
        QuotationLineIn(product_id="0" * 24, quantity=1, unit="packs", packaging="Box of 10", unit_price=1.5)
    with pytest.raises(ValueError):
        ChargeIn(label="Freight", amount=25.0)
    with pytest.raises(ValueError):
        ChargeIn(label="Freight", amount="25.001")  # charges are whole cents
    assert ChargeIn(label="Freight", amount="25.00").value == D("25.00")

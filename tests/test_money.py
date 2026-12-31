from decimal import Decimal

import pytest

from monthly_spend_report.core.dates import DateError, parse_date
from monthly_spend_report.core.money import MoneyError, format_inr, parse_amount


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("₹1,23,456.78", "123456.78"),
        ("1,234.5", "1234.50"),
        ("250.00", "250.00"),
        ("(250.00)", "-250.00"),
        ("-250.00", "-250.00"),
        ("250.00 Dr", "-250.00"),
        ("250.00 Cr", "250.00"),
        ("Rs. 99", "99.00"),
        ("−10.10", "-10.10"),
        ("₹ 0.05", "0.05"),
    ],
)
def test_parse_amount(text: str, expected: str) -> None:
    assert parse_amount(text) == Decimal(expected)


@pytest.mark.parametrize("text", ["", "abc", "1.234", "1,2,3.45.6"])
def test_parse_amount_rejects_bad_input(text: str) -> None:
    with pytest.raises(MoneyError):
        parse_amount(text)


def test_parse_amount_never_returns_float() -> None:
    assert isinstance(parse_amount("0.10"), Decimal)


@pytest.mark.parametrize(
    ("amount", "expected"),
    [
        (Decimal("123456.78"), "₹1,23,456.78"),
        (Decimal("1234567.00"), "₹12,34,567.00"),
        (Decimal("999.5"), "₹999.50"),
        (Decimal("-1000"), "-₹1,000.00"),
        (Decimal("0"), "₹0.00"),
    ],
)
def test_format_inr(amount: Decimal, expected: str) -> None:
    assert format_inr(amount) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("05/11/2026", (2026, 11, 5)),
        ("5-11-2026", (2026, 11, 5)),
        ("05.11.26", (2026, 11, 5)),
        ("05 Nov 2026", (2026, 11, 5)),
        ("05-Nov-26", (2026, 11, 5)),
        ("2026-11-05", (2026, 11, 5)),
    ],
)
def test_parse_date_indian_formats(text: str, expected: tuple[int, int, int]) -> None:
    d = parse_date(text)
    assert (d.year, d.month, d.day) == expected


def test_parse_date_day_first_is_the_default() -> None:
    assert parse_date("03/04/2026").month == 4


@pytest.mark.parametrize("text", ["31/02/2026", "soon", ""])
def test_parse_date_rejects_bad_input(text: str) -> None:
    with pytest.raises(DateError):
        parse_date(text)

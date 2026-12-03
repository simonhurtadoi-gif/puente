from decimal import Decimal

import pytest

from puente import normalize as n


@pytest.mark.parametrize("raw, expected", [
    (" Tavin.Nambrel@Gmail.com ", "tavin.nambrel@gmail.com"),
    ("merek cozta@yahoo.es", "merekcozta@yahoo.es"),
    ("", None),
    ("not-an-email", None),
])
def test_normalize_email(raw, expected):
    assert n.normalize_email(raw) == expected


def test_email_key_ignores_dots_only_for_gmail():
    assert n.email_key("Tavin.Nambrel@gmail.com") == n.email_key("tavinnambrel@gmail.com")
    assert n.email_key("a.b@yahoo.es") != n.email_key("ab@yahoo.es")


@pytest.mark.parametrize("raw, expected", [
    ("+34 634 741 267", "634741267"),
    ("0034659020357", "659020357"),
    ("676-991-507", "676991507"),
    ("622506348", "622506348"),
    ("346123456", "346123456"),    # starts with 34 but is not a country code
    ("+33 612 345 678", None),     # foreign number
    ("12345", None),
    ("call me 622506348", None),
    ("", None),
])
def test_normalize_phone(raw, expected):
    assert n.normalize_phone(raw) == expected


@pytest.mark.parametrize("raw, expected", [
    ("KORVIN SMORTH", ("Korvin", "Smorth")),
    ("Quira Ravessi Vexol", ("Quira", "Ravessi Vexol")),
    ("Nambrel Ferváldez, Èlvan", ("Èlvan", "Nambrel Ferváldez")),
    ("ZORVEL, YSEL", ("Ysel", "Zorvel")),
    ("  seldo   dralt ", ("Seldo", "Dralt")),
    ("Madonna", ("Madonna", "")),
    ("", None),
])
def test_split_name(raw, expected):
    assert n.split_name(raw) == expected


def test_name_key_ignores_order_accents_and_case():
    assert n.name_key("Nambrel Ferváldez, Èlvan") == n.name_key("ELVAN NAMBREL FERVALDEZ")
    assert n.name_key("Ysel Zorvel") != n.name_key("Ysel Vexol")
    assert n.name_key("  ") is None


def test_dates_are_read_day_first():
    assert n.parse_date("10-08-2026") == "2026-08-10"
    assert n.parse_date("2026-08-10") == "2026-08-10"
    assert n.parse_date("31-02-2026") is None
    assert n.parse_datetime("26/06/2026 08:41") == "2026-06-26 08:41"
    assert n.parse_datetime("26/06/2026") is None


@pytest.mark.parametrize("raw, expected", [
    ("25,00 €", Decimal("25.00")),
    ("32 €", Decimal("32.00")),
    ("55.5", Decimal("55.50")),
    ("1.250,00 €", Decimal("1250.00")),
    ("1.250", None),               # ambiguous
    ("-5,00 €", None),
    ("free", None),
    ("", None),
])
def test_parse_price(raw, expected):
    assert n.parse_price(raw) == expected


def test_enums():
    assert n.normalize_ticket_type("Anticipada") == "early_bird"
    assert n.normalize_ticket_type("VIP") == "vip"
    assert n.normalize_status(" Devuelto ") == "refunded"
    assert n.normalize_channel("App") == "web"
    assert n.normalize_channel("Taquilla") == "box_office"
    assert n.normalize_channel("Fax") is None

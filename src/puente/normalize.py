"""
Deterministic cleaning of source values into the target formats.

Every function returns None when a value is empty or cannot be read safely.
It never guesses: the caller has to report those cases.

Functions ending in _key build values used only to compare records, never to store.
"""

import re
import unicodedata
from datetime import datetime
from decimal import Decimal

GMAIL_DOMAINS = {"gmail.com", "googlemail.com"}

TICKET_TYPES = {"general": "general", "anticipada": "early_bird",
                "early_bird": "early_bird", "vip": "vip"}
STATUSES = {"pagado": "valid", "valid": "valid",
            "devuelto": "refunded", "refunded": "refunded"}
# "App" -> "web" is a business assumption: the target model has no app channel.
CHANNELS = {"web": "web", "app": "web", "taquilla": "box_office",
            "box_office": "box_office", "partner": "partner"}


def strip_accents(text):
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def normalize_email(value):
    """Lowercase and remove all whitespace. Dots are kept: this is the stored form."""
    email = re.sub(r"\s", "", value or "").lower()
    if not re.fullmatch(r"[^@]+@[^@]+\.[^@]+", email):
        return None
    return email


def email_key(value):
    """Comparison form: Gmail ignores dots before the @, so we do too."""
    email = normalize_email(value)
    if email is None:
        return None
    user, domain = email.split("@")
    if domain in GMAIL_DOMAINS:
        user = user.replace(".", "")
        domain = "gmail.com"
    return f"{user}@{domain}"


def normalize_phone(value):
    """Return the 9 digits of a Spanish number, without the country code."""
    text = (value or "").strip()
    if not re.fullmatch(r"\+?[\d\s().-]+", text):
        return None
    digits = re.sub(r"\D", "", text)
    for prefix in ("0034", "34"):
        if digits.startswith(prefix) and len(digits) == len(prefix) + 9:
            digits = digits[len(prefix):]
            break
    else:
        if text.startswith("+"):  # a foreign country code
            return None
    return digits if len(digits) == 9 else None


def fix_case(text):
    """Title-case text written all in capitals or all in lowercase; leave the rest."""
    if text.isupper() or text.islower():
        return text.title()
    return text


def split_name(value):
    """
    Split a full name into (first_name, last_name).

    "Last, First" is split at the comma. Otherwise the first word is the first name
    and the rest is the last name, so compound first names will be split wrongly.
    """
    text = " ".join((value or "").split())
    if "," in text:
        last, _, first = text.partition(",")
    else:
        first, _, last = text.partition(" ")
    first, last = first.strip(), last.strip()
    if not first and not last:
        return None
    return fix_case(first), fix_case(last)


def full_name(value):
    """Return 'First Last', whatever order the source used."""
    parts = split_name(value)
    if parts is None:
        return None
    return " ".join(p for p in parts if p)


def name_key(value):
    """Comparison form: no accents, no case, word order ignored."""
    words = re.findall(r"[^\W\d_]+", strip_accents(value or "").lower())
    return " ".join(sorted(words)) or None


def code_key(value):
    """A code as letters and digits only, upper case. '04:a3-f2 ' -> '04A3F2'."""
    return re.sub(r"[^0-9A-Z]", "", (value or "").upper()) or None


def parse_date(value):
    """Read DD-MM-YYYY, DD/MM/YYYY or YYYY-MM-DD and return YYYY-MM-DD. Day comes first."""
    return _parse(value, ("%d-%m-%Y", "%d/%m/%Y", "%Y-%m-%d"), "%Y-%m-%d")


def parse_datetime(value):
    """Read a day-first or ISO date and time, with or without seconds."""
    formats = ("%d/%m/%Y %H:%M", "%d-%m-%Y %H:%M", "%Y-%m-%d %H:%M")
    return _parse(value, formats + tuple(f + ":%S" for f in formats), "%Y-%m-%d %H:%M")


def _parse(value, input_formats, output_format):
    text = (value or "").strip()
    for input_format in input_formats:
        try:
            return datetime.strptime(text, input_format).strftime(output_format)
        except ValueError:
            continue
    return None


def normalize_city(value):
    text = " ".join((value or "").split())
    return fix_case(text) or None


def normalize_birth_year(value):
    text = (value or "").strip()
    if re.fullmatch(r"\d{4}", text) and 1900 <= int(text) <= datetime.now().year:
        return text
    return None


def parse_price(value):
    """
    Return the price as a Decimal with two decimals. '25,00 €' -> Decimal('25.00').

    Decimal, not float, so that sums of money stay exact.
    """
    text = re.sub(r"€|EUR|\s", "", value or "", flags=re.IGNORECASE)
    if re.fullmatch(r"(\d{1,3}(\.\d{3})+|\d+)(,\d{1,2})?", text) and (
            "," in text or "." not in text):
        text = text.replace(".", "").replace(",", ".")
    elif not re.fullmatch(r"\d+\.\d{1,2}", text):
        return None  # includes '1.250', which could mean two different amounts
    return Decimal(text).quantize(Decimal("0.01"))


def _lookup(value, table):
    return table.get(strip_accents((value or "").strip()).lower())


def normalize_ticket_type(value):
    return _lookup(value, TICKET_TYPES)


def normalize_status(value):
    return _lookup(value, STATUSES)


def normalize_channel(value):
    return _lookup(value, CHANNELS)

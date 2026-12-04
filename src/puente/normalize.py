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


# What people type when a form insists on an email they do not have.
PLACEHOLDER_USERS = {"keine", "kein", "noemail", "nomail", "sinemail", "notiene", "none"}


def normalize_email(value):
    """Lowercase and remove all whitespace. Dots are kept: this is the stored form."""
    email = re.sub(r"\s", "", value or "").lower().removeprefix("mailto:")
    if not re.fullmatch(r"[^@:]+@[^@]+\.[^@]+", email):
        return None
    if email.split("@")[0].replace("-", "").replace(".", "") in PLACEHOLDER_USERS:
        return None
    return email


def email_key(value):
    """Comparison form: Gmail ignores dots and "+anything" before the @, so we do too."""
    email = normalize_email(value)
    if email is None:
        return None
    user, domain = email.split("@")
    if domain in GMAIL_DOMAINS:
        user = user.split("+")[0].replace(".", "")
        domain = "gmail.com"
    return f"{user}@{domain}"


def normalize_phone(value):
    """Return the 9 digits of a Spanish number, without the country code."""
    text = (value or "").strip().lstrip("'")  # spreadsheets add it to keep text
    text = re.sub(r"^\(\s*(\+\d+)\s*\)", r"\1", text)             # (+34) 600...
    text = re.sub(r"^((?:\+|00)\d{2})\s*\(0\)", r"\1", text)      # +34 (0) 600...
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
    text = re.sub(r"^(herr|frau|sr\.|sra\.)\s+", "", text, flags=re.IGNORECASE)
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


GERMAN_MONTHS = ("januar", "februar", "maerz", "april", "mai", "juni", "juli",
                 "august", "september", "oktober", "november", "dezember")
DATE_FORMATS = ("%d-%m-%Y", "%d/%m/%Y", "%Y-%m-%d", "%d.%m.%Y", "%d.%m.%y")  # day first
DATETIME_FORMATS = tuple(f"{d} %H:%M{s}" for d in DATE_FORMATS for s in ("", ":%S"))


def plain_date_text(value):
    """
    Remove what surrounds a date written in words: a weekday in front, "Uhr" behind,
    and turn a German month name into its number. '9. Juli 2026' -> '9.7.2026'.
    """
    text = " ".join((value or "").split())
    text = re.sub(r"^(mo|di|mi|do|fr|sa|so)\.?,\s*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s*uhr$", "", text, flags=re.IGNORECASE)
    text = re.sub(r",?\s*\bgodz\.\s*(?=\d{1,2}:)", " ", text, flags=re.IGNORECASE)  # Polish
    text = re.sub(r",\s*(?=\d{1,2}:)", " ", text)

    def numbered(match):
        word = match[2].lower().replace("ä", "ae")
        if word not in GERMAN_MONTHS:
            return match[0]
        return f"{match[1]}.{GERMAN_MONTHS.index(word) + 1}.{match[3]}"
    return re.sub(r"^(\d{1,2})\.\s*([^\W\d_]+)\s+(\d{4})", numbered, text)


def is_time(value):
    """A time of day on its own, with or without seconds."""
    return bool(re.fullmatch(r"([01]?\d|2[0-3]):[0-5]\d(:[0-5]\d)?", (value or "").strip()))


def read_formats(value, input_formats, output_format):
    """Try each format in turn. A time after a date is ignored when only dates are read."""
    text = plain_date_text(value)
    if not any("%H" in f for f in input_formats):
        text = re.sub(r"\s+\d{1,2}:\d{2}(:\d{2})?$", "", text)
    for input_format in input_formats:
        try:
            return datetime.strptime(text, input_format).strftime(output_format)
        except ValueError:
            continue
    return None


def parse_date(value):
    """Read a day-first or ISO date and return YYYY-MM-DD."""
    return read_formats(value, DATE_FORMATS, "%Y-%m-%d")


def parse_datetime(value):
    """Read a day-first or ISO date and time, with or without seconds."""
    return read_formats(value, DATETIME_FORMATS, "%Y-%m-%d %H:%M")


def normalize_city(value):
    text = " ".join((value or "").split())
    return fix_case(text) or None


def normalize_birth_year(value):
    """A year, or the year of a day-first birth date."""
    text = (value or "").strip()
    this_year = datetime.now().year
    if not re.fullmatch(r"\d{4}", text):
        born = parse_date(text)
        if born is None:
            return None
        year = int(born[:4])
        if year > this_year:  # '10.3.67' was read as 2067
            year -= 100
        text = str(year)
    return text if 1900 <= int(text) <= this_year else None


def parse_price(value):
    """
    Return the price as a Decimal with two decimals. '25,00 €' -> Decimal('25.00').

    Decimal, not float, so that sums of money stay exact.
    """
    text = re.sub(r"€|EUR|\s", "", value or "", flags=re.IGNORECASE)
    text = re.sub(r",[-–—]+$", "", text)  # '65,-' means 65 euros and no cents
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

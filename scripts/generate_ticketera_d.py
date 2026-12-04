"""Generate a synthetic export from a German ticketing platform ("ticketera D").

Writes:
  data/source/ticketera_d_export.csv   the export, as the platform would deliver it
  data/ground_truth/ticketera_d/       the correct answers (for evaluation only)

SPOILER: reading this file reveals everything about the export. If you want to
test the pipeline blind, run it without reading on.

Only the standard library is used. All names, artists and venues are invented.
"""

import csv
import io
import json
import random
import re
import unicodedata
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path

SEED = 4242
ROOT = Path(__file__).resolve().parents[1]
TARGET_DIR = ROOT / "data" / "target"
EXPORT_PATH = ROOT / "data" / "source" / "ticketera_d_export.csv"
TRUTH_DIR = ROOT / "data" / "ground_truth" / "ticketera_d"
ENCODING = "cp1252"
SOURCE_SYSTEM = "ticketera_d"

COLUMNS = [
    "Bestellnummer", "Bestelldatum", "Ticketcode", "Veranstaltung", "Künstler",
    "Spielstätte", "Veranstaltungsdatum", "Einlass", "Preiskategorie", "Preis",
    "VVK-Gebühr", "Zahlungsart", "Status", "Vertriebsweg", "Käufer", "E-Mail",
    "Telefon", "Geburtsdatum", "PLZ", "Wohnort", "Ticketinhaber", "Newsletter",
    "Anmerkung",
]

COLUMN_MAPPING = {
    "Bestellnummer": ["orders.source_order_ref"],
    "Bestelldatum": ["orders.order_datetime"],
    "Ticketcode": ["tickets.source_ticket_ref"],
    "Veranstaltung": ["events.event_name"],
    "Künstler": ["events.artist"],
    "Spielstätte": ["events.venue"],
    "Veranstaltungsdatum": ["events.event_date"],
    "Einlass": [],
    "Preiskategorie": ["tickets.ticket_type"],
    "Preis": ["tickets.price_eur"],
    "VVK-Gebühr": [],
    "Zahlungsart": [],
    "Status": ["tickets.status"],
    "Vertriebsweg": ["orders.channel"],
    "Käufer": ["individuals.first_name", "individuals.last_name"],
    "E-Mail": ["individuals.email"],
    "Telefon": ["individuals.phone"],
    "Geburtsdatum": ["individuals.birth_year"],
    "PLZ": [],
    "Wohnort": ["individuals.city"],
    "Ticketinhaber": ["tickets.attendee_name"],
    "Newsletter": [],
    "Anmerkung": [],
}

# ---------------------------------------------------------------------------
# Events
# ---------------------------------------------------------------------------

NEW_EVENTS = [
    # key, name, series, artist, venue, date
    ("NEW-E1", "Festival Marea 2027 · Día 1", "Festival Marea", "Varios",
     "Parc del Fòrum", "2027-07-08"),
    ("NEW-E2", "Lúa Norte · Berlin", "Lúa Norte Tour", "Lúa Norte",
     "Kesselwerk Droven", "2026-10-17"),
    ("NEW-E3", "Ciclo Faro 2026 · Extra · Die Quarzlinge", "Ciclo Faro",
     "Die Quarzlinge", "Jardins del Castell", "2026-07-23"),
    ("NEW-E4", "Mondrost Quintett · Live", "Mondrost Quintett",
     "Mondrost Quintett", "Halle Vrentor", "2026-07-17"),
]

MAREA_TITLES = [
    "Festival Marea {year} - Tag {day}", "Festival Marea {year} – Tag {day}",
    "FESTIVAL MAREA {year} TAG {day}", "Marea Festival {year} (Tag {day})",
    "Festival Marea {year}, {day}. Tag", "Marea {year} Tagesticket Tag {day}",
]
FARO_TITLES = [
    "Ciclo Faro {year}: {artist}", "{artist} (Ciclo Faro)",
    "CICLO FARO - {upper}", "{artist} | Faro-Konzertreihe {year}",
    "Ciclo Faro {year} Nacht {night} - {artist}",
]
NEW_TITLES = {
    "NEW-E2": ["Lúa Norte - Live in Berlin", "LUA NORTE Tour 2026",
               "Lúa Norte | Berlin", "Lua Norte (Zusatzkonzert Berlin)"],
    "NEW-E3": ["Ciclo Faro 2026: Die Quarzlinge", "Die Quarzlinge (Ciclo Faro)",
               "CICLO FARO - DIE QUARZLINGE", "Die Quarzlinge - Sonderkonzert"],
    "NEW-E4": ["Mondrost Quintett live", "MONDROST QUINTETT",
               "Mondrost Quintett – Releasekonzert"],
}
VENUE_VARIANTS = {
    "Parc del Fòrum": ["Parc del Fòrum", "Parc del Forum, Barcelona",
                       "PARC DEL FORUM", "Parc del Fòrum (Barcelona)"],
    "Jardins del Castell": ["Jardins del Castell", "Jardins del Castell ",
                            "JARDINS DEL CASTELL", "Jardins d. Castell"],
    "Kesselwerk Droven": ["Kesselwerk Droven", "Kesselwerk Droven, Berlin",
                          "KESSELWERK DROVEN"],
    "Halle Vrentor": ["Halle Vrentor", "Vrentor-Halle", "Halle Vrentor Berlin"],
}
EVENT_WEIGHTS = {
    "EVT-0004": 14, "EVT-0005": 14, "EVT-0006": 12, "EVT-0007": 6,
    "EVT-0008": 5, "EVT-0009": 5, "EVT-0010": 4, "EVT-0011": 4,
    "NEW-E1": 12, "NEW-E2": 10, "NEW-E3": 6, "NEW-E4": 7,
}

# ---------------------------------------------------------------------------
# Source vocabularies
# ---------------------------------------------------------------------------

CATEGORIES = {
    "general": ["Normalpreis", "Normalpreis", "Stehplatz", "Regulär",
                "STEHPLATZ", "Regulaer", "Normal"],
    "early_bird": ["Frühbucher", "Frühbucher", "Early Bird",
                   "Fruehbucher", "Frühbucherticket"],
    "vip": ["VIP", "VIP", "V.I.P.", "VIP-Ticket", "VIP Paket"],
}
UNMAPPABLE_CATEGORIES = ["Ermäßigt", "Freikarte", "Presse", "Begleitperson"]
BASE_PRICES = {"general": 65.0, "early_bird": 49.0, "vip": 120.0}
STATUS_VALID = ["Bezahlt", "Bezahlt", "Bezahlt", "bezahlt", "BEZAHLT",
                "Gültig", "Eingelöst"]
STATUS_REFUNDED = ["Erstattet", "Rückerstattet", "Storniert", "erstattet"]
STATUS_PENDING = ["Reserviert", "Zahlung offen"]
CHANNELS = {
    "web": ["Online", "Webshop", "Onlineshop", "App", "online"],
    "box_office": ["Abendkasse", "Tageskasse", "AK"],
    "partner": ["Vorverkaufsstelle", "VVK-Partner", "Reseller"],
}
PAYMENTS = ["PayPal", "Kreditkarte", "SEPA-Lastschrift", "Klarna", "Bar",
            "Sofortüberweisung"]
CITIES = [("Berlin", "10"), ("Hamburg", "20"), ("München", "80"),
          ("Köln", "50"), ("Leipzig", "04"), ("Düsseldorf", "40"),
          ("Barcelona", "08"), ("Girona", "17")]
NEW_FIRST = ["Jörmund", "Anneke-Lu", "Tjelva", "Brünja", "Faelko", "Mirsa",
             "Dovan", "Quira", "Sönke-Vel", "Ylvara", "Korvin", "Nuvi",
             "Häska", "Odrés", "Lumía", "Teyo", "Velten-Jo", "Isvel"]
NEW_LAST = ["Grüvenholt", "Kalmöhr", "Tüsvald", "Ösmarr", "Vrenzik",
            "Haßlveck", "Weißdorn-Krell", "von Brelk", "de Vexol",
            "Quellmatz", "Dörrvanger", "Fosk", "Smorth", "Büllor",
            "Mervínez", "Pflüvert", "Zankow-Ruvik", "Strößner-Vahl"]
NOTES = ["", "", "", "", "", "", "", "", "", "", "Gutschein eingelöst",
         "Rollstuhlplatz; Begleitung folgt", "Kunde wünscht Rechnung",
         'Name auf Ticket "wie Ausweis"', "Umtausch angefragt",
         "Abholung vor Ort\nbitte Ausweis prüfen"]

# ---------------------------------------------------------------------------
# Text helpers
# ---------------------------------------------------------------------------


def strip_accents(text):
    decomposed = unicodedata.normalize("NFKD", text.replace("ß", "ss"))
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def german_translit(text):
    for old, new in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss"),
                     ("Ä", "Ae"), ("Ö", "Oe"), ("Ü", "Ue")):
        text = text.replace(old, new)
    return strip_accents(text)


def email_slug(text):
    return re.sub(r"[^a-z]", "", german_translit(text).lower())


def mojibake(text):
    """UTF-8 bytes read as cp1252. Returns the text unchanged if not possible."""
    try:
        return text.encode("utf-8").decode("cp1252")
    except UnicodeDecodeError:
        return text


def german_number(value):
    text = f"{value:,.2f}"
    return text.replace(",", "#").replace(".", ",").replace("#", ".")


# ---------------------------------------------------------------------------
# People
# ---------------------------------------------------------------------------


def read_table(name):
    with open(TARGET_DIR / f"{name}.csv", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def gmail_key(email):
    local, _, domain = email.partition("@")
    if domain == "gmail.com":
        local = local.replace(".", "")
    return f"{local}@{domain}"


def new_phone(rng, used):
    while True:
        phone = str(rng.choice([6, 7])) + f"{rng.randrange(10**8):08d}"
        if phone not in used:
            used.add(phone)
            return phone


def german_phone(rng):
    prefix = rng.choice(["151", "160", "171", "176"])
    number = f"{rng.randrange(10**7, 10**8)}"
    return rng.choice([f"+49 {prefix} {number}", f"0{prefix}/{number}",
                       f"0049{prefix}{number}", f"0{prefix} {number}"])


class PeopleFactory:
    """Creates the buyers. Each buyer is a dict with the truth and a scenario."""

    def __init__(self, rng, individuals):
        self.rng = rng
        name_count = Counter(self.name_key(p) for p in individuals)
        phone_count = Counter(p["phone"] for p in individuals)
        mail_count = Counter(gmail_key(p["email"]) for p in individuals)
        # Only people who can be identified without doubt are reused.
        self.pool = [p for p in individuals
                     if name_count[self.name_key(p)] == 1
                     and phone_count[p["phone"]] == 1
                     and mail_count[gmail_key(p["email"])] == 1]
        rng.shuffle(self.pool)
        self.used_phones = set(phone_count)
        self.used_mails = set(mail_count)
        self.used_names = set(name_count)
        self.people = []

    @staticmethod
    def name_key(person):
        full = f"{person['first_name']} {person['last_name']}"
        return strip_accents(full).lower()

    def add(self, **person):
        person["key"] = f"P{len(self.people) + 1:04d}"
        self.people.append(person)
        return person

    def new_email(self, first, last):
        domain = self.rng.choice(["gmx.de", "web.de", "gmail.com",
                                  "t-online.de", "posteo.de", "outlook.de"])
        while True:
            sep = self.rng.choice([".", "", "_", "-"])
            number = self.rng.choice(["", "", str(self.rng.randrange(1, 99))])
            mail = f"{email_slug(first)}{sep}{email_slug(last)}{number}@{domain}"
            if gmail_key(mail) not in self.used_mails:
                self.used_mails.add(gmail_key(mail))
                return mail

    def unused_name(self, last=None):
        """A name no one has yet, so two new people are never alike by chance."""
        while True:
            first = self.rng.choice(NEW_FIRST)
            surname = last or self.rng.choice(NEW_LAST)
            key = strip_accents(f"{first} {surname}").lower()
            if key not in self.used_names:
                self.used_names.add(key)
                return first, surname

    def existing(self, scenario):
        row = self.pool.pop()
        mail = row["email"]
        if scenario in ("changed_email", "name_only"):
            mail = self.new_email(row["first_name"], row["last_name"])
        if scenario == "no_email":
            mail = ""
        evidence = {"same_email": "email", "changed_email": "phone+name",
                    "no_email": "phone+name", "typo_domain": "phone+name",
                    "name_only": "name_only"}[scenario]
        return self.add(
            individual_id=row["individual_id"], first=row["first_name"],
            last=row["last_name"], email=mail,
            phone="" if scenario == "name_only" else row["phone"],
            foreign_phone="", birth_year=row["birth_year"], city=row["city"],
            scenario=scenario, evidence=evidence, warehouse=row)

    def newcomer(self, scenario, first=None, last=None, phone=None,
                 email=None):
        rng = self.rng
        if first is None:
            first, last = self.unused_name()
        foreign = ""
        if phone is None:
            if rng.random() < 0.55:
                phone, foreign = "", german_phone(rng)
            else:
                phone = new_phone(rng, self.used_phones)
        if scenario == "new_no_email":
            email = ""
            phone, foreign = phone or new_phone(rng, self.used_phones), ""
        elif email is None:
            email = self.new_email(first, last)
        return self.add(
            individual_id="", first=first, last=last, email=email,
            phone=phone, foreign_phone=foreign,
            birth_year=str(rng.randrange(1962, 2008)) if rng.random() < 0.7 else "",
            city=rng.choice(CITIES)[0] if rng.random() < 0.85 else "",
            scenario=scenario, evidence="none", warehouse=None)


def build_people(rng, individuals):
    factory = PeopleFactory(rng, individuals)
    for scenario, count in (("same_email", 95), ("changed_email", 18),
                            ("no_email", 10), ("typo_domain", 5),
                            ("name_only", 6)):
        for _ in range(count):
            factory.existing(scenario)
    for _ in range(105):
        factory.newcomer("new")
    for _ in range(14):
        factory.newcomer("new_no_email")
    # Same name as someone in the warehouse, but a different person.
    for _ in range(6):
        row = factory.pool.pop()
        factory.newcomer("new_namesake", row["first_name"], row["last_name"],
                         phone=new_phone(rng, factory.used_phones))
    # Relative of a warehouse customer: same phone and surname, other first name.
    for _ in range(6):
        row = factory.pool.pop()
        factory.newcomer("new_shared_phone",
                         *factory.unused_name(row["last_name"]),
                         phone=row["phone"])
    # Someone else buying with a warehouse customer's mailbox.
    for _ in range(3):
        row = factory.pool.pop()
        factory.newcomer("new_shared_email", *factory.unused_name(),
                         email=row["email"],
                         phone=new_phone(rng, factory.used_phones))
    return factory.people


# ---------------------------------------------------------------------------
# Rendering buyer fields the way the platform stores them
# ---------------------------------------------------------------------------


def render_name(rng, person):
    first, last = person["first"], person["last"]
    styles = ["plain"] * 8 + ["comma"] * 6 + ["upper", "lower", "ascii",
                                              "translit", "title", "spaces",
                                              "comma_upper", "mojibake"]
    # Surname first without a comma is only solvable when the email identifies.
    if person["evidence"] == "email":
        styles.append("reversed")
    style = rng.choice(styles)
    if style == "comma":
        return f"{last}, {first}"
    if style == "upper":
        return f"{first} {last}".upper().replace("ẞ", "SS")
    if style == "comma_upper":
        return f"{last.upper()}, {first}"
    if style == "lower":
        return f"{first} {last}".lower()
    if style == "ascii":
        return strip_accents(f"{first} {last}")
    if style == "translit":
        return german_translit(f"{last}, {first}")
    if style == "title":
        return f"{rng.choice(['Herr', 'Frau', 'Dr.'])} {first} {last}"
    if style == "spaces":
        return f"  {first}   {last} "
    if style == "mojibake":
        return mojibake(f"{first} {last}")
    if style == "reversed":
        return f"{last} {first}"
    return f"{first} {last}"


def render_email(rng, person):
    mail = person["email"]
    if not mail:
        return rng.choice(["", "", "", "-", "k.A.", "keine@angabe.de"])
    local, domain = mail.split("@")
    if person["scenario"] == "typo_domain":
        wrong = {"gmail.com": "gmial.com", "hotmail.com": "hotmial.com",
                 "outlook.com": "outlok.com", "yahoo.es": "yahooo.es",
                 "protonmail.com": "protonmai.com"}
        return f"{local}@{wrong.get(domain, domain + 'm')}"
    roll = rng.random()
    if roll < 0.10:
        return mail.upper()
    if roll < 0.17:
        return f"  {mail} "
    if roll < 0.23:
        return mail.title()
    if roll < 0.32 and domain == "gmail.com":
        bare = local.replace(".", "")
        cut = len(bare) // 2
        return f"{bare[:cut]}.{bare[cut:]}@{domain}"
    if roll < 0.36 and domain == "gmail.com":
        return f"{local}+tickets@{domain}"
    if roll < 0.39:
        return f"mailto:{mail}"
    return mail


def render_phone(rng, person):
    phone = person["phone"]
    if not phone:
        if person["foreign_phone"]:
            return person["foreign_phone"]
        return rng.choice(["", "", "-", "0"])
    a, b, c = phone[:3], phone[3:6], phone[6:]
    options = [phone, f"+34 {a} {b} {c}", f"0034{phone}", f"+34{phone}",
               f"{a}-{b}-{c}", f"{a} {phone[3:5]} {phone[5:7]} {phone[7:]}",
               f"(+34) {phone}", f"'+34 {phone}", f"34{phone}",
               f"+34 (0) {a} {b} {c}"]
    # Spreadsheet damage loses digits, so only use it when email identifies.
    if person["evidence"] == "email" and rng.random() < 0.05:
        return f"3,4{phone[:3]}E+10"
    return rng.choice(options)


def render_birthdate(rng, person):
    year = person["birth_year"]
    if not year:
        return rng.choice(["", "", "", "01.01.1900", "00.00.0000"])
    if rng.random() < 0.25:
        return ""
    month, day = rng.randrange(1, 13), rng.randrange(1, 29)
    if rng.random() < 0.08:
        return f"{day}.{month}.{year[2:]}"
    return f"{day:02d}.{month:02d}.{year}"


def render_buyer(rng, person):
    plz = ""
    city = person["city"]
    if city:
        prefix = dict(CITIES).get(city, "0")
        plz = (prefix + f"{rng.randrange(1000):03d}")[:5].ljust(5, "0")
        city = rng.choice([city, city, city, city.upper(), f"{city} "])
    return {
        "Käufer": render_name(rng, person),
        "E-Mail": render_email(rng, person),
        "Telefon": render_phone(rng, person),
        "Geburtsdatum": render_birthdate(rng, person),
        "PLZ": plz,
        "Wohnort": city,
        "Newsletter": rng.choice(["Ja", "Nein", "J", "N", "", "x"]),
    }


def render_event(rng, event):
    key = event["key"]
    when = date.fromisoformat(event["event_date"])
    if event["series"] == "Festival Marea":
        day = event["event_name"].rsplit(" ", 1)[1]
        title = rng.choice(MAREA_TITLES).format(year=when.year, day=day)
        artist = rng.choice(["Verschiedene Künstler", "Diverse", "Div. Interpreten",
                             "Varios", "V.A.", ""])
    else:
        artist = event["artist"]
        if key in NEW_TITLES:
            title = rng.choice(NEW_TITLES[key])
        else:
            night = re.search(r"Noche (\d)", event["event_name"]).group(1)
            title = rng.choice(FARO_TITLES).format(
                year=when.year, artist=artist, upper=artist.upper(), night=night)
        artist = rng.choice([artist, artist, artist, artist.upper(),
                             strip_accents(artist), f"{artist} "])
    months = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli",
              "August", "September", "Oktober", "November", "Dezember"]
    weekdays = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"]
    plain = when.strftime("%d.%m.%Y")
    shown = rng.choice([plain] * 8 + [
        when.strftime("%d.%m.%y"),
        f"{when.day}.{when.month}.{when.year}",
        f"{weekdays[when.weekday()]}, {plain}",
        f"{when.day}. {months[when.month - 1]} {when.year}",
        f"{plain} 19:00"])
    return {
        "Veranstaltung": title,
        "Künstler": artist,
        "Spielstätte": rng.choice(VENUE_VARIANTS[event["venue"]]),
        "Veranstaltungsdatum": shown,
        "Einlass": rng.choice(["18:00", "18:00 Uhr", "19.00", "17:30", ""]),
    }


def render_price(rng, value):
    text = german_number(value)
    options = [text] * 6 + [f"{text} €", f"€ {text}", f"EUR {text}", f"{text}€"]
    if value == int(value):
        options.append(f"{int(value)},-")
    return rng.choice(options)


# ---------------------------------------------------------------------------
# Orders and tickets
# ---------------------------------------------------------------------------


class Numbering:
    def __init__(self):
        self.order = 4100
        self.ticket = 88000

    def order_ref(self, year):
        self.order += 1
        return f"DE{year % 100}-{self.order:06d}"

    def ticket_ref(self):
        self.ticket += 1
        return f"{self.ticket:010d}"


def order_moment(rng, event_date, channel):
    show = datetime.fromisoformat(event_date)
    if channel == "box_office":
        # Box office sales happen on the night itself, never in the future.
        if show.date() < date(2026, 12, 1):
            return show.replace(hour=rng.randrange(17, 23), minute=rng.randrange(60))
    latest = min(show - timedelta(days=1), datetime(2026, 11, 28))
    moment = latest - timedelta(days=rng.randrange(0, 150))
    return moment.replace(hour=rng.randrange(7, 24), minute=rng.randrange(60))


def render_order_moment(rng, moment):
    return rng.choice(
        [moment.strftime("%d.%m.%Y %H:%M")] * 7
        + [moment.strftime("%d.%m.%Y %H:%M:%S"),
           moment.strftime("%d.%m.%Y, %H:%M Uhr"),
           moment.strftime("%d.%m.%y %H:%M")])


def make_order(rng, numbers, person, events):
    """Return the rows of one order, each with its correct answer attached."""
    event = rng.choices(events, [EVENT_WEIGHTS[e["key"]] for e in events])[0]
    future = event["event_date"] > "2026-12-04"
    if future:
        channel = rng.choice(["web", "web", "web", "partner"])
    else:
        channel = rng.choices(["web", "box_office", "partner"], [7, 1, 2])[0]
    moment = order_moment(rng, event["event_date"], channel)
    order_ref = numbers.order_ref(moment.year)
    shared = {
        "Bestellnummer": order_ref,
        "Bestelldatum": render_order_moment(rng, moment),
        "Vertriebsweg": rng.choice(CHANNELS[channel]),
        "Zahlungsart": rng.choice(PAYMENTS),
        **render_buyer(rng, person),
    }
    rows = []
    event_fields = render_event(rng, event)
    for position in range(rng.choices([1, 2, 3, 4, 6], [45, 32, 12, 8, 3])[0]):
        ticket_type = rng.choices(["general", "early_bird", "vip"], [55, 25, 20])[0]
        price = BASE_PRICES[ticket_type]
        if event["key"].startswith("NEW"):
            price += rng.choice([0, 3.5, 4.9])
        refunded = rng.random() < 0.06
        attendee, shown_attendee = "", rng.choice(["", "", "", "-"])
        if position and rng.random() < 0.5:
            attendee = f"{rng.choice(NEW_FIRST)} {rng.choice(NEW_LAST)}"
            shown_attendee = attendee
        ticket_ref = numbers.ticket_ref()
        fields = {
            **shared, **event_fields,
            "Ticketcode": ticket_ref,
            "Preiskategorie": rng.choice(CATEGORIES[ticket_type]),
            "Preis": render_price(rng, price),
            "VVK-Gebühr": german_number(round(price * 0.08, 2)),
            "Status": rng.choice(STATUS_REFUNDED if refunded else STATUS_VALID),
            "Ticketinhaber": shown_attendee,
            "Anmerkung": rng.choice(NOTES),
        }
        truth = {
            "outcome": "load", "reason": "", "person": person["key"],
            "event": event["key"], "order_ref": order_ref,
            "ticket_ref": ticket_ref,
            "order": {"order_datetime": moment.strftime("%Y-%m-%d %H:%M"),
                      "channel": channel},
            "ticket": {"attendee_name": attendee, "ticket_type": ticket_type,
                       "price_eur": f"{price:.2f}",
                       "status": "refunded" if refunded else "valid"},
        }
        rows.append({"fields": fields, "truth": truth})
    return rows


def build_orders(rng, numbers, people, events):
    orders = []
    for person in people:
        count = rng.choices([1, 2, 3], [74, 20, 6])[0]
        for index in range(count):
            buyer = person
            # Some newcomers change mailbox between purchases; phone stays.
            if (index and person["scenario"] == "new" and person["phone"]
                    and rng.random() < 0.4):
                local = person["email"].split("@")[0]
                buyer = {**person, "email": f"{local}.privat@posteo.de"}
            orders.append(make_order(rng, numbers, buyer, events))
    return orders


# ---------------------------------------------------------------------------
# Problem rows
# ---------------------------------------------------------------------------


def mark(row, outcome, reason):
    row["truth"].update(outcome=outcome, reason=reason)


def make_unresolved(rng, orders):
    """Turn some single-ticket orders into rows that cannot be loaded safely."""
    singles = [o[0] for o in orders if len(o) == 1]
    rng.shuffle(singles)

    def take(count):
        return [singles.pop() for _ in range(count)]

    for row in take(7):
        row["fields"]["Preiskategorie"] = rng.choice(UNMAPPABLE_CATEGORIES)
        if row["fields"]["Preiskategorie"] == "Freikarte":
            row["fields"]["Preis"] = "0,00"
        mark(row, "unresolved", "ticket_type_has_no_allowed_value")
    for row in take(5):
        row["fields"]["Status"] = rng.choice(STATUS_PENDING)
        mark(row, "unresolved", "payment_pending_no_allowed_status")
    for row in take(4):
        row["fields"]["Preis"] = rng.choice(["", "n/a", "#WERT!"])
        mark(row, "unresolved", "price_missing_or_unreadable")
    for row in take(4):
        row["fields"].update({
            "Käufer": rng.choice(["", "Abendkasse", "Barverkauf"]),
            "E-Mail": "", "Telefon": "", "Geburtsdatum": "", "PLZ": "",
            "Wohnort": "", "Vertriebsweg": "Abendkasse", "Zahlungsart": "Bar"})
        mark(row, "unresolved", "buyer_unknown")
        row["truth"]["person"] = ""
    for row in take(5):
        row["fields"].update({
            "Veranstaltung": "Festival Marea 2026 - 3-Tages-Pass",
            "Künstler": "Diverse", "Spielstätte": "Parc del Fòrum",
            "Veranstaltungsdatum": "09.07.2026 - 11.07.2026",
            "Preiskategorie": "Normalpreis", "Preis": "165,00"})
        mark(row, "unresolved", "multi_day_pass_covers_several_events")
        row["truth"]["event"] = ""
    for row in take(4):
        row["fields"].update({
            "Veranstaltung": "Festival Marea 2026", "Künstler": "Diverse",
            "Spielstätte": "Parc del Fòrum",
            "Veranstaltungsdatum": rng.choice(["", "TBA", "31.06.2026"])})
        mark(row, "unresolved", "event_day_cannot_be_determined")
        row["truth"]["event"] = ""


def add_storno_pairs(rng, orders):
    """A cancellation delivered as a second row with a negative price."""
    candidates = [row for order in orders for row in order
                  if row["truth"]["outcome"] == "load"
                  and row["truth"]["ticket"]["status"] == "valid"]
    extra = []
    for row in rng.sample(candidates, 14):
        row["truth"]["ticket"]["status"] = "refunded"
        row["fields"]["Status"] = "Bezahlt"
        price = float(row["truth"]["ticket"]["price_eur"])
        fields = {**row["fields"], "Preis": "-" + german_number(price),
                  "VVK-Gebühr": "0,00", "Status": "Storno",
                  "Anmerkung": "Stornobuchung"}
        truth = {**row["truth"], "outcome": "merge_into_ticket",
                 "reason": "cancellation_line_sets_ticket_refunded"}
        extra.append({"fields": fields, "truth": truth})
    return extra


def blank_truth(outcome, reason, order_ref="", ticket_ref=""):
    return {"outcome": outcome, "reason": reason, "person": "", "event": "",
            "order_ref": order_ref, "ticket_ref": ticket_ref}


def add_non_ticket_rows(rng, numbers, orders):
    items = [("Parkticket Gelände", "12,00"), ("T-Shirt Gr. M", "25,00"),
             ("Geschenkgutschein 50 EUR", "50,00"), ("Versandkosten", "4,90"),
             ("Ticketversicherung", "3,50")]
    extra = []
    for order in rng.sample(orders, 12):
        source = order[0]
        item, price = rng.choice(items)
        ticket_ref = numbers.ticket_ref()
        fields = {**source["fields"], "Ticketcode": ticket_ref,
                  "Veranstaltung": item, "Künstler": "", "Preiskategorie": "Zusatzartikel",
                  "Preis": price, "VVK-Gebühr": "0,00", "Ticketinhaber": "",
                  "Status": "Bezahlt", "Anmerkung": ""}
        truth = blank_truth("exclude", "not_a_ticket",
                            source["truth"]["order_ref"], ticket_ref)
        extra.append({"fields": fields, "truth": truth})
    return extra


def add_test_rows(numbers):
    buyers = [("Test Test", "test@test.de"), ("TESTBESTELLUNG", "qa@example.com"),
              ("Max Testkunde", "test+1@example.com"), ("asdf asdf", "asdf@asdf.de")]
    extra = []
    for index, (name, mail) in enumerate(buyers):
        order_ref = f"TEST-{index + 1:04d}"
        ticket_ref = numbers.ticket_ref()
        fields = {
            "Bestellnummer": order_ref, "Bestelldatum": f"0{index + 2}.03.2026 10:00",
            "Ticketcode": ticket_ref, "Veranstaltung": "TEST - bitte ignorieren",
            "Künstler": "Test", "Spielstätte": "Testhalle",
            "Veranstaltungsdatum": "01.01.2030", "Preiskategorie": "Normalpreis",
            "Preis": "0,01", "VVK-Gebühr": "0,00", "Zahlungsart": "Test",
            "Status": "Bezahlt", "Vertriebsweg": "Online", "Käufer": name,
            "E-Mail": mail, "Telefon": "000000000", "Anmerkung": "Testbuchung"}
        extra.append({"fields": fields,
                      "truth": blank_truth("exclude", "test_order", order_ref,
                                           ticket_ref)})
    return extra


def add_duplicates(rng, rows):
    """Copy loaded rows; the copy lands a few lines below the original."""
    originals = [r for r in rows if r["truth"]["outcome"] == "load"]
    for row in rng.sample(originals, 30):
        fields = dict(row["fields"])
        reason = "exact_duplicate_row"
        if rng.random() < 0.3:
            fields["Käufer"] = fields["Käufer"] + " "
            fields["Veranstaltung"] = fields["Veranstaltung"] + "  "
            reason = "duplicate_row_differing_only_in_whitespace"
        truth = {**row["truth"], "outcome": "duplicate", "reason": reason}
        position = next(i for i, r in enumerate(rows) if r is row)
        rows.insert(position + rng.randrange(1, 25),
                    {"fields": fields, "truth": truth})


def add_structural_rows(rng, numbers, rows):
    """Lines that break the table shape: empty line, shifted row, total line."""
    blank = {"fields": {}, "truth": blank_truth("exclude", "empty_line")}
    rows.insert(rng.randrange(100, len(rows) - 100), blank)

    source = next(r for r in rows[200:] if r["truth"]["outcome"] == "load")
    ticket_ref = numbers.ticket_ref()
    values = [source["fields"].get(c, "") for c in COLUMNS]
    values[COLUMNS.index("Ticketcode")] = ticket_ref
    values.insert(COLUMNS.index("Spielstätte"), "Support: Velvra")
    shifted = {"raw": values, "fields": {},
               "truth": blank_truth("unresolved", "row_has_wrong_number_of_fields",
                                    source["truth"]["order_ref"], ticket_ref)}
    rows.insert(rng.randrange(100, len(rows) - 100), shifted)

    total = 0.0
    for row in rows:
        text = re.sub(r"[^\d,-]", "", row["fields"].get("Preis", "")).rstrip("-")
        if re.fullmatch(r"-?\d+(,\d*)?", text):
            total += float(text.replace(",", "."))
    footer = {"Bestellnummer": "Summe", "Preis": f"{german_number(total)} €"}
    rows.append({"fields": footer, "truth": blank_truth("exclude", "total_line")})


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------


def write_csv(path, header, rows):
    with open(path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=header)
        writer.writeheader()
        writer.writerows(rows)


def write_export(rows):
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";", lineterminator="\r\n")
    writer.writerow(COLUMNS)
    for row in rows:
        writer.writerow(row.get("raw") or [row["fields"].get(c, "") for c in COLUMNS])
    EXPORT_PATH.write_bytes(buffer.getvalue().encode(ENCODING))


def expected_individual(person):
    base = person["warehouse"]
    if base:
        values = {k: base[k] for k in ("first_name", "last_name", "email",
                                       "phone", "birth_year", "city")}
    else:
        values = {"first_name": person["first"], "last_name": person["last"],
                  "email": person["email"], "phone": person["phone"],
                  "birth_year": person["birth_year"], "city": person["city"]}
    return {
        "person_key": person["key"],
        "existing_individual_id": person["individual_id"],
        "action": "match_existing" if base else "create",
        "scenario": person["scenario"],
        "match_evidence": person["evidence"],
        **values,
        "source_email": person["email"],
        "foreign_phone_not_loadable": person["foreign_phone"],
    }


def write_truth(rows, people, events):
    TRUTH_DIR.mkdir(parents=True, exist_ok=True)
    row_truth, tickets, orders = [], [], {}
    for number, row in enumerate(rows, start=1):
        truth = row["truth"]
        row_truth.append({
            "row_number": number, "source_order_ref": truth["order_ref"],
            "source_ticket_ref": truth["ticket_ref"],
            "outcome": truth["outcome"], "reason": truth["reason"],
            "person_key": truth["person"], "event_key": truth["event"]})
        if truth["outcome"] != "load":
            continue
        tickets.append({
            "source_ticket_ref": truth["ticket_ref"],
            "source_order_ref": truth["order_ref"],
            "event_key": truth["event"], "person_key": truth["person"],
            **truth["ticket"]})
        orders[truth["order_ref"]] = {
            "source_order_ref": truth["order_ref"], "person_key": truth["person"],
            **truth["order"], "source_system": SOURCE_SYSTEM}

    loaded_people = {t["person_key"] for t in tickets}
    individuals = [expected_individual(p) for p in people if p["key"] in loaded_people]
    loaded_events = {t["event_key"] for t in tickets}
    event_rows = [{
        "event_key": e["key"],
        "existing_event_id": "" if e["key"].startswith("NEW") else e["key"],
        "action": "create" if e["key"].startswith("NEW") else "match_existing",
        **{k: e[k] for k in ("event_name", "series", "artist", "venue", "event_date")},
    } for e in events if e["key"] in loaded_events]

    write_csv(TRUTH_DIR / "rows.csv", list(row_truth[0]), row_truth)
    write_csv(TRUTH_DIR / "individuals.csv", list(individuals[0]), individuals)
    write_csv(TRUTH_DIR / "events.csv", list(event_rows[0]), event_rows)
    write_csv(TRUTH_DIR / "orders.csv", list(next(iter(orders.values()))),
              list(orders.values()))
    write_csv(TRUTH_DIR / "tickets.csv", list(tickets[0]), tickets)

    mapping = {"delimiter": ";", "encoding": ENCODING, "columns": COLUMN_MAPPING}
    (TRUTH_DIR / "column_mapping.json").write_text(
        json.dumps(mapping, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    summary = {
        "rows": len(rows),
        "rows_by_outcome": dict(Counter(r["outcome"] for r in row_truth)),
        "rows_by_reason": dict(Counter(r["reason"] for r in row_truth if r["reason"])),
        "tickets_expected": len(tickets),
        "orders_expected": len(orders),
        "individuals_by_action": dict(Counter(i["action"] for i in individuals)),
        "individuals_by_scenario": dict(Counter(i["scenario"] for i in individuals)),
        "events_by_action": dict(Counter(e["action"] for e in event_rows)),
    }
    (TRUTH_DIR / "summary.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    (TRUTH_DIR / "README.md").write_text(TRUTH_README, encoding="utf-8")


TRUTH_README = """# Ground truth for ticketera D

SPOILER. Only for evaluation. The pipeline must never read this folder.
All files here are UTF-8 with comma separators.

| File | Content |
|---|---|
| `column_mapping.json` | Delimiter, encoding and the target field(s) of each source column. An empty list means no target field. |
| `rows.csv` | One line per record of the export (`row_number` 1 = first record after the header, counted by a CSV parser, not by text lines). |
| `individuals.csv` | Every person who should end up with a loaded ticket. |
| `events.csv` | Every event with a loaded ticket: existing ID or to be created. |
| `orders.csv` | Orders expected in the load. |
| `tickets.csv` | Tickets expected in the load. |
| `summary.json` | Counts. |

`outcome` in `rows.csv`: `load`, `duplicate`, `merge_into_ticket`,
`unresolved` (must appear in the report), `exclude` (not a ticket; should be
reported, not loaded).

`person_key` and `event_key` join the files. Existing events use their
warehouse ID as key. New IDs are not fixed: compare through the source refs.

## Judgement calls (open to disagreement)

- `match_evidence = name_only`: really the same person, but with a new email and
  no phone. A name alone is weak evidence, so sending it to review is a
  reasonable answer. Score these separately.
- `scenario = new_shared_phone` / `new_shared_email`: different people who share
  a contact detail with a warehouse customer. The names differ.
- `scenario = new_namesake`: same name as a warehouse customer, different email
  and phone.
- The target phone field only holds Spanish mobiles, so German numbers are
  expected to stay empty (kept in `foreign_phone_not_loadable`).
- Matched individuals show the current warehouse values; the export is not
  expected to overwrite them.
- For new individuals, compare names ignoring case, accents and umlaut
  spelling: some rows have lost that information. The same person may appear
  with two emails; `email` is the first one.
- People, orders and events that only occur in unresolved rows are not expected.
- Unmapped categories and pending payments are left unresolved because the
  schema has no allowed value for them.
"""


def main():
    rng = random.Random(SEED)
    warehouse_events = [{"key": e["event_id"], **e} for e in read_table("events")
                        if e["event_id"] in EVENT_WEIGHTS]
    fields = ("key", "event_name", "series", "artist", "venue", "event_date")
    events = warehouse_events + [dict(zip(fields, e)) for e in NEW_EVENTS]

    people = build_people(rng, read_table("individuals"))
    numbers = Numbering()
    orders = build_orders(rng, numbers, people, events)
    make_unresolved(rng, orders)

    extra = (add_storno_pairs(rng, orders)
             + add_non_ticket_rows(rng, numbers, orders)
             + add_test_rows(numbers))
    rows = [row for order in orders for row in order] + extra
    # The export is sorted by order number, like a platform would do.
    rows.sort(key=lambda r: (r["truth"]["order_ref"][-6:], r["truth"]["ticket_ref"]))
    add_duplicates(rng, rows)
    add_structural_rows(rng, numbers, rows)

    write_export(rows)
    write_truth(rows, people, events)
    print(f"Wrote {EXPORT_PATH.relative_to(ROOT)} ({len(rows)} records)")
    print(f"Wrote {TRUTH_DIR.relative_to(ROOT)}")


if __name__ == "__main__":
    main()

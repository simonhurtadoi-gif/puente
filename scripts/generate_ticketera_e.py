"""
Generate the synthetic export of a fifth ticketing platform ("ticketera_e", in Polish),
meant as a blind test.

SPOILER: this file describes how the export is built. Whoever is working on the pipeline
should not read it before the test has been run.

Creates:
  data/source/ticketera_e_export.csv   the export
  data/ground_truth/ticketera_e/       the correct answers, only for evaluation

Reads data/target/ (the existing warehouse) and never changes it. All person names are
invented words. Only the Python standard library, fixed seed. Run:
  python scripts/generate_ticketera_e.py
"""

import csv
import io
import json
import random
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path

from generate_data import FIRST_NAMES, LAST_NAMES, strip_accents

SEED = 5150
PLATFORM = "ticketera_e"
ENCODING = "utf-8-sig"
DELIMITER = "\t"
EXPORT_DATE = datetime(2026, 11, 30, 8, 15)

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / "data" / "target"
EXPORT = ROOT / "data" / "source" / f"{PLATFORM}_export.csv"
TRUTH = ROOT / "data" / "ground_truth" / PLATFORM

PREAMBLE = [
    "Raport sprzedaży biletów",
    "Organizator: Faro i Marea (konto partnerskie)",
    "Wygenerowano: " + EXPORT_DATE.strftime("%d.%m.%Y %H:%M"),
    "",
]

# Source column -> target field(s). An empty list means there is no target field.
COLUMNS = {
    "Nr zamówienia": ["orders.source_order_ref"],
    "Data zakupu": ["orders.order_datetime"],
    "Godzina zakupu": ["orders.order_datetime"],
    "Kod biletu": ["tickets.source_ticket_ref"],
    "Nazwa wydarzenia": ["events.event_name", "events.artist"],
    "Obiekt": ["events.venue"],
    "Termin": ["events.event_date"],
    "Sektor": [],
    "Rodzaj biletu": ["tickets.ticket_type"],
    "Cena brutto": ["tickets.price_eur"],
    "Waluta": [],
    "Opłata serwisowa": [],
    "Kod rabatowy": [],
    "Metoda płatności": [],
    "Status płatności": ["tickets.status"],
    "Data zwrotu": ["tickets.status"],
    "Kanał sprzedaży": ["orders.channel"],
    "Nazwisko kupującego": ["individuals.last_name"],
    "Imię kupującego": ["individuals.first_name"],
    "Adres e-mail": ["individuals.email"],
    "Nr telefonu": ["individuals.phone"],
    "Rok urodzenia": ["individuals.birth_year"],
    "Miejscowość": ["individuals.city"],
    "Posiadacz biletu": ["tickets.attendee_name"],
    "Zgoda marketingowa": [],
    "Uwagi": [],
}
HEADER = list(COLUMNS)

# Invented names for people who are not in the warehouse yet.
NEW_FIRST = ["Żelvia", "Borvyn", "Kazrel", "Milvena", "Dorvek", "Łusja", "Hostiv", "Ewrisa",
             "Radzvil", "Ośka", "Velmira", "Czesbor"]
NEW_LAST = ["Zorvelski", "Brumatek", "Quellwicz", "Telvorska", "Foskowiak", "Dralczyk",
            "Vexolska", "Nambrelak", "Źdźbrovel", "Kurvanek", "Smorthowicz", "Łovrzyk"]

# City as written in the export -> city as expected in the warehouse.
CITIES = [("Barcelona", "Barcelona"), ("Girona", "Girona"), ("Sabadell", "Sabadell"),
          ("Madryt", "Madrid"), ("Walencja", "Valencia"), ("Paryż", "Paris"),
          ("Berlin", "Berlin"), ("Warszawa", "Warszawa"), ("Kraków", "Kraków"), ("", "")]

PRICES = {
    "festival": {"general": 65, "early_bird": 49, "vip": 120},
    "cycle": {"general": 32, "early_bird": 25, "vip": 55},
    "club": {"general": 22, "early_bird": 18, "vip": 40},
}
TYPE_LABELS = {
    "general": ["Normalny", "Normalny", "Normalny", "Bilet normalny", "NORMALNY"],
    "early_bird": ["Przedsprzedaż", "Przedsprzedaż", "Early Bird"],
    "vip": ["VIP", "VIP", "Bilet VIP"],
}
CHANNELS = [("Internet", "web"), ("Internet", "web"), ("Internet", "web"),
            ("Aplikacja mobilna", "web"), ("Kasa", "box_office"),
            ("Sprzedawca partnerski", "partner")]

# How many people of each kind buy tickets in this export.
SCENARIOS = {
    "same_email": 92, "changed_email": 12, "no_email": 9, "typo_domain": 5, "name_only": 5,
    "new": 104, "new_no_email": 11, "new_namesake": 6, "new_shared_phone": 5, "new_shared_email": 4,
}
EVIDENCE = {"same_email": "email", "changed_email": "phone+name", "no_email": "phone+name",
            "typo_domain": "phone+name", "name_only": "name_only"}


def read_target(name):
    with open(TARGET / f"{name}.csv", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def name_key(first, last):
    """Name without case, accents or word order, to find people who could be confused."""
    text = strip_accents(f"{first} {last}").lower().replace("ł", "l")
    return " ".join(sorted(text.split()))


def plain(text):
    """Lowercase ASCII, as used inside invented email addresses."""
    return strip_accents(text).lower().replace("ł", "l").replace(" ", "")


# ---------- events ----------

def build_events(warehouse_events):
    events = {}
    for row in warehouse_events:
        if row["event_date"].startswith("2026"):
            kind = "festival" if row["series"] == "Festival Marea" else "cycle"
            events[row["event_id"]] = {**row, "action": "match_existing", "kind": kind}

    new = [
        ("NEW-E1", "Ciclo Faro 2026 · Noche 6 · Ámbar Völt", "Ciclo Faro", "Ámbar Völt",
         "Jardins del Castell", "2026-08-06", "cycle"),
        ("NEW-E2", "Ciclo Faro 2026 · Noche 7 · Duo Brisa", "Ciclo Faro", "Duo Brisa",
         "Jardins del Castell", "2026-08-10", "cycle"),
        ("NEW-E3", "Ciclo Faro 2026 · Noche 8 · El Faro Big Band", "Ciclo Faro", "El Faro Big Band",
         "Jardins del Castell", "2026-08-14", "cycle"),
        ("NEW-E4", "Marea Afterparty · Vexa Orlín", "Marea Afterparty", "Vexa Orlín",
         "Sala Vidriera", "2026-07-10", "club"),
        ("NEW-E5", "Lúa Norte · Sala Vidriera", "Lúa Norte", "Lúa Norte",
         "Sala Vidriera", "2026-11-06", "club"),
        ("NEW-E6", "Festival Marea 2027 · Día 1", "Festival Marea", "Varios",
         "Parc del Fòrum", "2027-07-08", "festival"),
    ]
    for key, name, series, artist, venue, day, kind in new:
        events[key] = {"event_id": "", "event_name": name, "series": series, "artist": artist,
                       "venue": venue, "event_date": day, "action": "create", "kind": kind}
    return events


def event_labels(key, event):
    """The ways the export writes one event."""
    artist = event["artist"]
    bare = strip_accents(artist)
    if event["series"] == "Festival Marea":
        year = event["event_date"][:4]
        if year == "2027":
            return ["Festiwal Marea 2027 – dzień 1", "Marea 2027 (dzień pierwszy)"]
        day = int(event["event_date"][-2:]) - 8
        weekday = {1: "czwartek", 2: "piątek", 3: "sobota"}[day]
        return [f"Festiwal Marea {year} – dzień {day}", f"Marea {year} | {weekday}",
                f"FESTIWAL MAREA - DZIEŃ {day}"]
    if event["series"] == "Ciclo Faro":
        return [f"Cykl Faro: {artist}", f"FARO 2026 / {bare.upper()}", f"{artist} (Cykl Faro)",
                f"Cykl Faro – koncert: {bare}"]
    if event["series"] == "Marea Afterparty":
        return [f"Marea Afterparty: {artist}", f"AFTERPARTY MAREA / {bare.upper()}"]
    return [f"{artist} – koncert klubowy", f"{bare} | Sala Vidriera"]


def venue_label(venue, rng):
    variants = {
        "Parc del Fòrum": ["Parc del Fòrum", "Parc del Forum, Barcelona", "Forum Park (Barcelona)"],
        "Jardins del Castell": ["Jardins del Castell", "Ogrody Zamkowe (Jardins del Castell)",
                                "Jardins del Castell, Barcelona"],
        "Sala Vidriera": ["Sala Vidriera", "Klub Sala Vidriera"],
    }
    return rng.choice(variants[venue])


# ---------- people ----------

class People:
    """Creates the buyers and remembers names, emails and phones already taken."""

    def __init__(self, warehouse, rng):
        self.rng = rng
        self.counts = Counter(name_key(p["first_name"], p["last_name"]) for p in warehouse)
        self.names = set(self.counts)
        self.emails = {p["email"].replace(".", "") for p in warehouse}
        self.phones = {p["phone"] for p in warehouse}
        pool = list(warehouse)
        rng.shuffle(pool)
        self.pool = pool

    def take_existing(self):
        """A warehouse person, not used before, whose name is unique in the warehouse."""
        while True:
            p = self.pool.pop()
            if self.counts[name_key(p["first_name"], p["last_name"])] == 1:
                return p

    def new_name(self):
        while True:
            first = self.rng.choice(FIRST_NAMES + NEW_FIRST * 3)
            last = self.rng.choice(LAST_NAMES + NEW_LAST * 3)
            if self.rng.random() < 0.15:
                last = f"{last}-{self.rng.choice(NEW_LAST)}"
            if name_key(first, last) not in self.names:
                self.names.add(name_key(first, last))
                return first, last

    def new_email(self, first, last, domains=("gmail.com", "wp.pl", "onet.pl", "o2.pl", "hotmail.com")):
        base = f"{plain(first)}.{plain(last)}"
        while True:
            email = f"{base}{self.rng.randint(1, 999)}@{self.rng.choice(domains)}"
            if email.replace(".", "") not in self.emails:
                self.emails.add(email.replace(".", ""))
                return email

    def new_phone(self, prefix="6"):
        while True:
            phone = prefix + "".join(str(self.rng.randint(0, 9)) for _ in range(9 - len(prefix)))
            if phone not in self.phones:
                self.phones.add(phone)
                return phone

    def make(self, scenario):
        rng = self.rng
        if scenario in EVIDENCE:
            w = self.take_existing()
            person = {**w, "existing_id": w["individual_id"], "scenario": scenario,
                      "src_email": w["email"], "src_phone": w["phone"], "foreign": ""}
            local, domain = w["email"].split("@")
            if scenario == "changed_email":
                person["src_email"] = self.new_email(w["first_name"], w["last_name"])
            elif scenario == "no_email":
                person["src_email"] = ""
            elif scenario == "typo_domain":
                typo = {"gmail.com": "gmial.com", "hotmail.com": "hotmial.com", "yahoo.es": "yaho.es",
                        "outlook.com": "outlok.com", "protonmail.com": "protonmai.com"}
                person["src_email"] = f"{local}@{typo[domain]}"
            elif scenario == "name_only":
                person["src_email"] = self.new_email(w["first_name"], w["last_name"])
                person["src_phone"] = ""
            elif rng.random() < 0.35:
                person["src_phone"] = ""  # email is enough to identify them
            person["src_city"] = next((src for src, dst in CITIES if dst == w["city"]), w["city"])
            return person

        city_src, city = rng.choice(CITIES)
        birth = rng.choice(["", "", *[str(y) for y in range(1968, 2008)]])
        person = {"existing_id": "", "scenario": scenario, "foreign": "", "city": city,
                  "src_city": city_src, "birth_year": birth}

        if scenario == "new_namesake":
            w = self.take_existing()
            first, last = w["first_name"], w["last_name"]
        elif scenario == "new_shared_email":
            w = self.take_existing()
            surname = w["last_name"].split()[0]
            while True:
                first = rng.choice(FIRST_NAMES)
                if first != w["first_name"] and name_key(first, surname) not in self.names:
                    break
            self.names.add(name_key(first, surname))
            last = surname
        else:
            first, last = self.new_name()

        email = self.new_email(first, last)
        phone = self.new_phone()
        if scenario == "new_no_email":
            email = ""
        elif scenario == "new_shared_phone":
            phone = self.take_existing()["phone"]
        elif scenario == "new_shared_email":
            email = w["email"]
        elif scenario == "new" and rng.random() < 0.2:
            # Polish mobile: nine digits after +48, so it can look Spanish once the prefix is gone.
            phone, person["foreign"] = "", "+48" + self.new_phone(rng.choice(["5", "6", "7"]))
        person.update(first_name=first, last_name=last, email=email, phone=phone,
                      src_email=email, src_phone=phone)
        return person


# ---------- how values are written in the export ----------

def write_email(email, rng):
    if not email:
        return rng.choice(["", "", "brak"])
    r = rng.random()
    if r < 0.10:
        return email.upper()
    if r < 0.16:
        return f" {email} "
    if r < 0.21:
        return f"mailto:{email}"
    local, domain = email.split("@")
    if r < 0.30 and domain == "gmail.com":
        return f"{local.replace('.', '')}@{domain}"
    if r < 0.34 and domain == "gmail.com":
        return f"{local}+bilety@{domain}"
    return email


def write_phone(person, rng, may_be_destroyed):
    if person["foreign"]:
        n = person["foreign"][3:]
        return rng.choice([f"+48 {n[:3]} {n[3:6]} {n[6:]}", f"48{n}", f"+48{n}"])
    n = person["src_phone"]
    if not n:
        return ""
    if may_be_destroyed and rng.random() < 0.05:
        return f"3,4{n[:3]}E+10"  # spreadsheet damage: the number is lost
    return rng.choice([n, f"{n[:3]} {n[3:6]} {n[6:]}", f"+34{n}", f"34{n}",
                       f"(+34) {n[:3]}-{n[3:6]}-{n[6:]}", f"0034 {n}", f"'{n}"])


def write_name(first, last, rng):
    """Returns (surname column, first name column)."""
    r = rng.random()
    if r < 0.12:
        return last.upper(), first
    if r < 0.24:
        return strip_accents(last), strip_accents(first)
    if r < 0.29:
        return first, last  # columns swapped
    if r < 0.33:
        return f"{first} {last}", ""  # whole name in one column
    if r < 0.38:
        return f" {last.lower()} ", first.lower()
    return last, first


# ---------- orders and tickets ----------

class Builder:
    def __init__(self, events, rng):
        self.events = events
        self.rng = rng
        self.next_code = 7300100

    def ticket_code(self):
        self.next_code += self.rng.randint(1, 9)
        return f"FM-{self.next_code}"

    def order(self, person, event_key=None):
        """One purchase: a list of records, one per ticket."""
        rng = self.rng
        key = event_key or rng.choice(list(self.events))
        event = self.events[key]
        day = date.fromisoformat(event["event_date"])
        latest = min(datetime(day.year, day.month, day.day), EXPORT_DATE) - timedelta(days=1)
        bought = latest.replace(hour=0, minute=0) - timedelta(days=rng.randint(0, 120))
        bought += timedelta(hours=rng.randint(7, 23), minutes=rng.randint(0, 59))
        channel_src, channel = rng.choice(CHANNELS)

        surname, first = write_name(person["first_name"], person["last_name"], rng)
        iso_date = channel_src == "Aplikacja mobilna"
        may_destroy = person["scenario"] in ("same_email", "new") and bool(person["src_email"])
        shared = {
            "Data zakupu": bought.strftime("%Y-%m-%d" if iso_date else "%d.%m.%Y"),
            "Godzina zakupu": bought.strftime("%H:%M:%S" if iso_date else "%H:%M"),
            "Metoda płatności": rng.choice(["BLIK", "Karta", "Przelew", "Gotówka", "PayPal"]),
            "Kanał sprzedaży": channel_src,
            "Nazwisko kupującego": surname,
            "Imię kupującego": first,
            "Adres e-mail": write_email(person["src_email"], rng),
            "Nr telefonu": write_phone(person, rng, may_destroy),
            "Rok urodzenia": person["birth_year"] if rng.random() < 0.85 else "",
            "Miejscowość": person["src_city"],
            "Zgoda marketingowa": rng.choice(["TAK", "NIE", ""]),
        }
        if shared["Miejscowość"] and rng.random() < 0.1:
            shared["Miejscowość"] = shared["Miejscowość"].upper()
        label = rng.choice(event_labels(key, event))
        venue = venue_label(event["venue"], rng)
        show_time = "23:30" if event["series"] == "Marea Afterparty" else "21:00"
        term = f"{day.strftime('%d.%m.%Y')}, godz. {show_time}"
        if event["series"] == "Ciclo Faro" and rng.random() < 0.04:
            term = ""  # the artist in the event name still identifies the night

        records = []
        count = rng.choice([1, 1, 1, 2, 2, 3, 4])
        for i in range(count):
            ttype = rng.choice(["general", "general", "general", "early_bird", "vip"])
            price = PRICES[event["kind"]][ttype]
            attendee = ""
            if i > 0 and rng.random() < 0.7:
                attendee = f"{rng.choice(FIRST_NAMES + NEW_FIRST)} {rng.choice(LAST_NAMES + NEW_LAST)}"
            elif i == 0 and rng.random() < 0.4:
                attendee = f"{person['first_name']} {person['last_name']}"
            refunded = rng.random() < 0.04
            refund_date = ""
            status = "Opłacone"
            if refunded:
                refund_day = min(bought + timedelta(days=rng.randint(1, 20)), EXPORT_DATE)
                refund_date = refund_day.strftime("%d.%m.%Y")
                status = rng.choice(["Zwrócone", "Zwrócone", "Opłacone"])
            row = {
                **shared,
                "Kod biletu": self.ticket_code(),
                "Nazwa wydarzenia": label,
                "Obiekt": venue,
                "Termin": term,
                "Sektor": rng.choice(["Płyta", "Płyta", "Trybuna A", "Trybuna B", ""]),
                "Rodzaj biletu": rng.choice(TYPE_LABELS[ttype]),
                "Cena brutto": f"{price},00",
                "Waluta": "EUR",
                "Opłata serwisowa": rng.choice(["1,50", "2,50", "0,00"]),
                "Kod rabatowy": rng.choice([""] * 9 + ["LATO10"]),
                "Status płatności": status,
                "Data zwrotu": refund_date,
                "Posiadacz biletu": attendee,
                "Uwagi": rng.choice([""] * 30 + [
                    "Proszę o fakturę", "Wejście dla osoby z niepełnosprawnością",
                    "Zmiana danych po zakupie;\nsprawdzone przez obsługę", 'Prezent "niespodzianka"']),
            }
            records.append({
                "row": row, "outcome": "load", "reason": "", "person": person, "event": key,
                "bought": bought, "channel": channel,
                "ticket": {"attendee_name": attendee, "ticket_type": ttype,
                           "price_eur": f"{price:.2f}", "status": "refunded" if refunded else "valid"},
            })
        return records


# ---------- planted problems at row level ----------

def unresolved(record, reason, keep_event=True, keep_person=True):
    record.update(outcome="unresolved", reason=reason)
    if not keep_event:
        record["event"] = ""
    if not keep_person:
        record["person"] = None


def plant_unresolved(records, rng):
    """Turn some tickets into cases that cannot be loaded and must be reported."""
    free = [r for r in records if r["ticket"]["status"] == "valid"]
    rng.shuffle(free)

    def take(n, condition=lambda r: True):
        chosen = [r for r in free if condition(r)][:n]
        for r in chosen:
            free.remove(r)
        return chosen

    for r in take(7):
        r["row"]["Rodzaj biletu"] = rng.choice(["Ulgowy", "Dziecięcy"])
        unresolved(r, "ticket_type_has_no_allowed_value")
    for r in take(3):
        r["row"].update({"Rodzaj biletu": "Zaproszenie", "Cena brutto": "0,00"})
        unresolved(r, "ticket_type_has_no_allowed_value")
    for r in take(5):
        r["row"]["Status płatności"] = "Oczekuje na płatność"
        unresolved(r, "payment_pending_no_allowed_status")
    for r in take(3):
        r["row"]["Status płatności"] = "Anulowane – brak wpłaty"
        unresolved(r, "never_paid_no_allowed_status")
    for r in take(4):
        r["row"]["Cena brutto"] = rng.choice(["", "???", "#ARG!"])
        unresolved(r, "price_missing_or_unreadable")
    for r in take(6):
        r["row"].update({"Cena brutto": f"{int(r['ticket']['price_eur'][:-3]) * 4 + 9},00", "Waluta": "PLN"})
        unresolved(r, "price_not_in_eur")
    for r in take(5, lambda r: r["event"] in ("EVT-0004", "EVT-0005", "EVT-0006")):
        r["row"].update({"Nazwa wydarzenia": "Festiwal Marea 2026 – karnet 3-dniowy",
                         "Termin": "09.07.2026 – 11.07.2026", "Rodzaj biletu": "Karnet", "Cena brutto": "149,00"})
        unresolved(r, "multi_day_pass_covers_several_events", keep_event=False)
    for r in take(4, lambda r: r["event"] in ("EVT-0004", "EVT-0005", "EVT-0006")):
        r["row"].update({"Nazwa wydarzenia": "Festiwal Marea 2026", "Termin": "lipiec 2026"})
        unresolved(r, "event_day_cannot_be_determined", keep_event=False)
    tickets_in_order = Counter(r["row"]["Nr zamówienia"] for r in records)
    for r in take(4, lambda r: tickets_in_order[r["row"]["Nr zamówienia"]] == 1):
        r["row"].update({"Nazwisko kupującego": rng.choice(["", "-", "Klient kasowy"]), "Imię kupującego": "",
                         "Adres e-mail": "", "Nr telefonu": "", "Rok urodzenia": "", "Miejscowość": "",
                         "Posiadacz biletu": "", "Kanał sprzedaży": "Kasa"})
        unresolved(r, "buyer_unknown", keep_person=False)


def extra_row(base, reason, outcome, changes):
    """A record that is not a ticket of its own, built from an existing one."""
    return {"row": {**base["row"], **changes}, "outcome": outcome, "reason": reason,
            "person": None, "event": ""}


def non_ticket_rows(records, builder, rng):
    items = [("Parking – Parc del Fòrum", "Parking", "12,00"), ("Koszulka festiwalowa (L)", "Gadżet", "25,00"),
             ("Karta podarunkowa 50 EUR", "Voucher", "50,00"), ("Opłata za wysyłkę", "Usługa", "6,50")]
    rows = []
    for base in rng.sample(records, 14):
        name, kind, price = rng.choice(items)
        rows.append(extra_row(base, "not_a_ticket", "exclude", {
            "Kod biletu": builder.ticket_code(), "Nazwa wydarzenia": name, "Rodzaj biletu": kind,
            "Cena brutto": price, "Sektor": "", "Posiadacz biletu": "", "Opłata serwisowa": "0,00"}))
    return rows


def test_rows(records, builder, rng):
    rows = []
    for n, base in enumerate(rng.sample(records, 4), start=1):
        rows.append(extra_row(base, "test_order", "exclude", {
            "Nr zamówienia": f"TEST-{n:03d}", "Kod biletu": builder.ticket_code(),
            "Nazwisko kupującego": "Testowy", "Imię kupującego": "Test",
            "Adres e-mail": "test@example.com", "Nr telefonu": "000000000", "Cena brutto": "0,01",
            "Posiadacz biletu": "", "Uwagi": "TEST – nie liczyć"}))
    return rows


def insert_later(sequence, original, new, rng, spread):
    at = sequence.index(original) + 1 + rng.randint(0, spread)
    sequence.insert(min(at, len(sequence)), new)


def plant_refund_lines(sequence, rng):
    """A second line for a sold ticket, saying that it was refunded."""
    sold = [r for r in sequence if r["outcome"] == "load" and r["ticket"]["status"] == "valid"]
    for original in rng.sample(sold, 13):
        refund_day = min(original["bought"] + timedelta(days=rng.randint(2, 25)), EXPORT_DATE)
        line = {**original, "outcome": "merge_into_ticket", "reason": "refund_line_sets_ticket_refunded",
                "row": {**original["row"], "Status płatności": "Zwrócone",
                        "Cena brutto": "-" + original["row"]["Cena brutto"], "Opłata serwisowa": "0,00",
                        "Data zwrotu": refund_day.strftime("%d.%m.%Y")}}
        original["ticket"] = {**original["ticket"], "status": "refunded"}
        insert_later(sequence, original, line, rng, 120)


def plant_duplicates(sequence, rng):
    sold = [r for r in sequence if r["outcome"] == "load" and r["ticket"]["status"] == "valid"]
    chosen = rng.sample(sold, 31)
    for original in chosen[:17]:
        copy = {**original, "outcome": "duplicate", "reason": "exact_duplicate_row"}
        insert_later(sequence, original, copy, rng, 4)
    for original in chosen[17:]:
        row = dict(original["row"])
        row["Nazwa wydarzenia"] = f"{row['Nazwa wydarzenia']}  "
        row["Adres e-mail"] = row["Adres e-mail"].strip().upper() if "@" in row["Adres e-mail"] else row["Adres e-mail"]
        row["Obiekt"] = f" {row['Obiekt']}"
        copy = {**original, "row": row, "outcome": "duplicate",
                "reason": "duplicate_row_differing_only_in_case_or_whitespace"}
        insert_later(sequence, original, copy, rng, 150)


def structural_rows(sequence, rng):
    """Damage to the file itself: repeated header, empty line, broken row, totals line."""
    def special(reason, cells, outcome="exclude"):
        return {"cells": cells, "row": {}, "outcome": outcome, "reason": reason, "person": None, "event": ""}

    for fraction in (0.33, 0.67):
        sequence.insert(int(len(sequence) * fraction), special("repeated_header_line", HEADER))
    sequence.insert(rng.randrange(50, len(sequence) - 50), special("empty_line", [""] * len(HEADER)))

    # One row lost a column: its tab was replaced by a space.
    lines_per_code = Counter(r["row"].get("Kod biletu") for r in sequence if r["row"])
    candidates = [r for r in sequence if r["outcome"] == "load" and lines_per_code[r["row"]["Kod biletu"]] == 1
                  and "\n" not in r["row"]["Uwagi"]]
    for broken in rng.sample(candidates, 2):
        cells = [broken["row"][c] for c in HEADER]
        cells[5:7] = [f"{cells[5]} {cells[6]}"]
        broken.update(outcome="unresolved", reason="row_has_wrong_number_of_fields",
                      cells=cells, person=None, event="")

    total = [""] * len(HEADER)
    total[0] = "RAZEM"
    total[HEADER.index("Kod biletu")] = f"{sum(1 for r in sequence if r['outcome'] == 'load')} szt."
    paid = sum(int(r["ticket"]["price_eur"][:-3]) for r in sequence if r["outcome"] == "load")
    total[HEADER.index("Cena brutto")] = f"{paid},00"
    sequence.append(special("total_line", total))


# ---------- output ----------

def csv_line(cells):
    buffer = io.StringIO()
    csv.writer(buffer, delimiter=DELIMITER, lineterminator="\r\n").writerow(cells)
    return buffer.getvalue()[:-2]


def write_export(sequence):
    lines = PREAMBLE + [csv_line(HEADER)]
    lines += [csv_line(r.get("cells") or [r["row"][c] for c in HEADER]) for r in sequence]
    EXPORT.parent.mkdir(parents=True, exist_ok=True)
    EXPORT.write_bytes(("\r\n".join(lines) + "\r\n").encode(ENCODING))


def write_truth_csv(name, rows, fields):
    with open(TRUTH / name, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def write_truth(sequence, events):
    loaded = [r for r in sequence if r["outcome"] == "load"]

    keys, people = {}, {}
    for r in sequence:
        if r["person"] is not None and any(r["person"] is x["person"] for x in loaded):
            if id(r["person"]) not in keys:
                keys[id(r["person"])] = f"P{len(keys) + 1:04d}"
                people[keys[id(r["person"])]] = r["person"]

    def person_key(record):
        return keys.get(id(record["person"]), "") if record["person"] is not None else ""

    rows = []
    for number, r in enumerate(sequence, start=1):
        real = r["reason"] not in ("repeated_header_line", "empty_line", "total_line")
        row = r["row"] if real else {}
        rows.append({"row_number": number, "source_order_ref": row.get("Nr zamówienia", ""),
                     "source_ticket_ref": row.get("Kod biletu", ""), "outcome": r["outcome"],
                     "reason": r["reason"], "person_key": person_key(r), "event_key": r["event"]})

    individuals = []
    for key, p in people.items():
        mine = [r["row"] for r in loaded if r["person"] is p]
        existing = bool(p["existing_id"])
        values = {f: p[f] for f in ("first_name", "last_name", "email", "phone", "birth_year", "city")}
        if not existing:
            # Only what the loaded rows really contain can be expected.
            if not any(row["Rok urodzenia"] for row in mine):
                values["birth_year"] = ""
            if not any(any(c.isdigit() for c in row["Nr telefonu"]) and "E+" not in row["Nr telefonu"]
                       for row in mine) or p["foreign"]:
                values["phone"] = ""
        individuals.append({
            "person_key": key, "existing_individual_id": p["existing_id"],
            "action": "match_existing" if existing else "create", "scenario": p["scenario"],
            "match_evidence": EVIDENCE.get(p["scenario"], "none"), **values,
            "source_email": p["src_email"], "foreign_phone_not_loadable": p["foreign"]})

    used_events = [k for k in events if any(r["event"] == k for r in loaded)]
    event_rows = [{"event_key": k, "existing_event_id": events[k]["event_id"], "action": events[k]["action"],
                   **{f: events[k][f] for f in ("event_name", "series", "artist", "venue", "event_date")}}
                  for k in used_events]

    orders, tickets = {}, []
    for r in loaded:
        ref = r["row"]["Nr zamówienia"]
        orders.setdefault(ref, {"source_order_ref": ref, "person_key": person_key(r),
                                "order_datetime": r["bought"].strftime("%Y-%m-%d %H:%M"),
                                "channel": r["channel"], "source_system": PLATFORM})
        tickets.append({"source_ticket_ref": r["row"]["Kod biletu"], "source_order_ref": ref,
                        "event_key": r["event"], "person_key": person_key(r), **r["ticket"]})

    TRUTH.mkdir(parents=True, exist_ok=True)
    write_truth_csv("rows.csv", rows, list(rows[0]))
    write_truth_csv("individuals.csv", individuals, list(individuals[0]))
    write_truth_csv("events.csv", event_rows, list(event_rows[0]))
    write_truth_csv("orders.csv", list(orders.values()), list(next(iter(orders.values()))))
    write_truth_csv("tickets.csv", tickets, list(tickets[0]))

    mapping = {"delimiter": DELIMITER, "encoding": ENCODING, "lines_before_header": len(PREAMBLE),
               "columns": COLUMNS}
    summary = {
        "rows": len(rows),
        "rows_by_outcome": dict(Counter(r["outcome"] for r in rows)),
        "rows_by_reason": dict(Counter(r["reason"] for r in rows if r["reason"])),
        "tickets_expected": len(tickets),
        "orders_expected": len(orders),
        "individuals_by_action": dict(Counter(p["action"] for p in individuals)),
        "individuals_by_scenario": dict(Counter(p["scenario"] for p in individuals)),
        "events_by_action": dict(Counter(e["action"] for e in event_rows)),
    }
    for name, content in (("column_mapping.json", mapping), ("summary.json", summary)):
        (TRUTH / name).write_text(json.dumps(content, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (TRUTH / "README.md").write_text(README, encoding="utf-8")
    return summary


README = """# Ground truth for ticketera E

SPOILER. Only for evaluation. The pipeline must never read this folder.
All files here are UTF-8 with comma separators.
Generated by `scripts/generate_ticketera_e.py` (fixed seed).

The export is a Polish report: UTF-8 with BOM, tab separated, with four lines
(title, organiser, export time, blank) before the header.

| File | Content |
|---|---|
| `column_mapping.json` | Delimiter, encoding, lines before the header and the target field(s) of each source column. An empty list means no target field. |
| `rows.csv` | One line per record of the export (`row_number` 1 = first record after the header, counted by a CSV parser, not by text lines: some notes contain line breaks). |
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
  a contact detail with a warehouse customer. The names differ (with a shared
  email, the surname may be partly the same, as in a family).
- `scenario = new_namesake`: same name as a warehouse customer, different email
  and phone.
- The target phone field only holds Spanish mobiles, so Polish numbers are
  expected to stay empty (kept in `foreign_phone_not_loadable`). Numbers damaged
  into scientific notation are lost.
- Matched individuals show the current warehouse values; the export is not
  expected to overwrite them.
- For new individuals, compare names ignoring case and accents (including the
  Polish letters): some rows have lost that information, and some have the two
  name columns swapped or the whole name in one column.
- `city` is given in the warehouse spelling (Madrid, not Madryt). Keeping the
  Polish spelling is a minor error, best scored separately. Casing is ignored.
- Dots or `+something` before the @ in a Gmail address and a `mailto:` prefix do
  not make a different email; compare emails accordingly.
- A ticket is refunded if its status says so, if it has a refund date, or if a
  later refund line (negative price) exists. Its price stays positive.
- A Ciclo Faro row without an event date is loadable: the artist identifies the
  night.
- Series and event names of new events are suggestions; compare new events by
  date, venue and artist.
- Unmapped categories, passes, pending or never-paid tickets and prices in PLN
  are left unresolved because the schema has no allowed value or field for them.
- People, orders and events that only occur in unresolved rows are not expected.
- `source_system` is the platform label `ticketera_e`; it is not in the export.
"""


def main():
    rng = random.Random(SEED)
    events = build_events(read_target("events"))
    people = People(read_target("individuals"), rng)
    builder = Builder(events, rng)

    buyers = [people.make(s) for s, n in SCENARIOS.items() for _ in range(n)]
    purchases = []
    for person in buyers:
        extra = rng.choice([0, 0, 0, 0, 1, 1, 2])
        if person["scenario"] in ("new_no_email", "no_email"):
            extra = max(extra, rng.choice([0, 1]))
        orders = [builder.order(person) for _ in range(1 + extra)]
        purchases.extend(orders)
    # Make sure every new event sells.
    for key in [k for k in events if k.startswith("NEW")]:
        for person in rng.sample([b for b in buyers if b["scenario"] == "same_email"], 4):
            purchases.append(builder.order(person, key))

    purchases.sort(key=lambda records: records[0]["bought"])
    for number, records in enumerate(purchases, start=1):
        for r in records:
            r["row"]["Nr zamówienia"] = f"PL/26/{number * 3 + 10400:06d}"
    sequence = [r for records in purchases for r in records]

    plant_unresolved(sequence, rng)
    clean = [r for r in sequence if r["outcome"] == "load"]
    for new in non_ticket_rows(clean, builder, rng) + test_rows(clean, builder, rng):
        sequence.insert(rng.randrange(len(sequence)), new)
    plant_refund_lines(sequence, rng)
    plant_duplicates(sequence, rng)
    structural_rows(sequence, rng)

    write_export(sequence)
    summary = write_truth(sequence, events)

    print(f"Export: {EXPORT.relative_to(ROOT).as_posix()}  ({summary['rows']} records after the header)")
    print(f"Ground truth: {TRUTH.relative_to(ROOT).as_posix()}/")
    print(f"  expected tickets {summary['tickets_expected']}, orders {summary['orders_expected']}")
    print(f"  individuals {summary['individuals_by_action']}")
    print(f"  events {summary['events_by_action']}")


if __name__ == "__main__":
    main()

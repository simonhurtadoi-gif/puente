"""
Generate synthetic data for Puente.

Creates three things:
  data/target/        the existing company data warehouse (individuals, events, orders, tickets)
  data/source/        a new export from a second ticketing platform, with a different structure
  data/ground_truth/  the correct answers, used only to measure how well the agent did

Everything is fictional: person names are invented words, not real names. Run:  python scripts/generate_data.py
Only uses the Python standard library. Same seed, same data.
"""

import csv
import json
import random
import unicodedata
from datetime import datetime, timedelta
from pathlib import Path

SEED = 42
N_EXISTING_INDIVIDUALS = 2000
N_SOURCE_ORDERS = 1100

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / "data" / "target"
SOURCE = ROOT / "data" / "source"
TRUTH = ROOT / "data" / "ground_truth"

FIRST_NAMES = [
    "Zilka", "Orvo", "Neria", "Tavin", "Búvia", "Èlvan", "Cressa", "Dovan", "Vúlia", "Merek",
    "Solía", "Jorvan", "Lumía", "Pexel", "Elvra", "Korvin", "Ysel", "Mivel", "Pavra", "Seldo",
    "Quira", "Lumo", "Emrel", "Jovik", "Lirel", "Tobren", "Sanvi", "Brin", "Inèl", "Huvo",
    "Valdra", "Teyo", "Calvia", "Dreno", "Isvel", "Odrés", "Nuvi", "Orvel", "Mirsa", "Avna",
]
LAST_NAMES = [
    "Zorvel", "Brumat", "Quindar", "Telvor", "Fosk", "Kurvan", "Dralt", "Vexol", "Nambrel", "Ostiva",
    "Garvía", "Mervínez", "Lóvek", "Sánvex", "Pérvil", "Gómbar", "Ferváldez", "Ruvik", "Díprax", "Morvano",
    "Ravessi", "Büllor", "Skorvat", "Duvrel", "Smorth", "Brelk", "Novrik", "Silvark", "Cozta", "Hulvado",
]
CITIES = ["Barcelona", "Badalona", "Sabadell", "Girona", "Terrassa", "Madrid", "Valencia", "Paris", "Berlin", ""]
DOMAINS = ["gmail.com", "gmail.com", "gmail.com", "hotmail.com", "yahoo.es", "outlook.com", "protonmail.com"]

SERIES_FESTIVAL = "Festival Marea"
SERIES_CYCLE = "Ciclo Faro"
VENUE_FESTIVAL = "Parc del Fòrum"
VENUE_CYCLE = "Jardins del Castell"
CYCLE_ARTISTS = [
    "Lúa Norte", "Los Ríos Lentos", "Trío Niebla Azul", "Cobre Lunar",
    "Banda Sal", "Ámbar Völt", "Duo Brisa", "El Faro Big Band",
]


def strip_accents(text):
    return "".join(c for c in unicodedata.normalize("NFD", text) if unicodedata.category(c) != "Mn")


USED_EMAILS = set()


def make_email(first, last, rng):
    """Unique email: two different people never share an address (that would break the ground truth)."""
    base = f"{strip_accents(first)}.{strip_accents(last)}".lower().replace(" ", "")
    domain = rng.choice(DOMAINS)
    candidate = f"{base}@{domain}" if rng.random() < 0.5 else f"{base}{rng.randint(1, 99)}@{domain}"
    while candidate.replace(".", "") in USED_EMAILS:
        candidate = f"{base}{rng.randint(100, 9999)}@{domain}"
    USED_EMAILS.add(candidate.replace(".", ""))
    return candidate


def make_phone(rng):
    return "6" + "".join(str(rng.randint(0, 9)) for _ in range(8))


def make_person(rng):
    first = rng.choice(FIRST_NAMES)
    last = rng.choice(LAST_NAMES)
    if rng.random() < 0.4:
        last = f"{last} {rng.choice(LAST_NAMES)}"
    return {
        "first_name": first,
        "last_name": last,
        "email": make_email(first, last, rng),
        "phone": make_phone(rng),
        "birth_year": rng.choice([""] + list(range(1965, 2006))),
        "city": rng.choice(CITIES),
    }


def write_csv(path, rows, fieldnames):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


# ---------- messy-data helpers for the source export ----------

def messy_email(email, rng):
    """Same person, email written differently: case, spaces, gmail dots."""
    choice = rng.random()
    if choice < 0.35:
        return email.upper() if rng.random() < 0.3 else email.capitalize()
    if choice < 0.6:
        return f" {email} "
    if choice < 0.8 and email.endswith("@gmail.com"):
        local = email.split("@")[0].replace(".", "")
        return f"{local}@gmail.com"
    return email


def messy_phone(phone, rng):
    choice = rng.random()
    if choice < 0.3:
        return f"+34 {phone[:3]} {phone[3:6]} {phone[6:]}"
    if choice < 0.5:
        return f"0034{phone}"
    if choice < 0.7:
        return f"{phone[:3]}-{phone[3:6]}-{phone[6:]}"
    return phone


def messy_name(first, last, rng):
    full = f"{first} {last}"
    choice = rng.random()
    if choice < 0.2:
        return full.upper()
    if choice < 0.35:
        return strip_accents(full)
    if choice < 0.45:
        return f"{last}, {first}"
    return full


def main():
    rng = random.Random(SEED)

    # ---------- target: individuals ----------
    individuals = []
    for i in range(1, N_EXISTING_INDIVIDUALS + 1):
        p = make_person(rng)
        individuals.append({"individual_id": f"IND-{i:06d}", **p})

    # ---------- target: events ----------
    events = []
    eid = 1
    for year, base in [(2025, datetime(2025, 7, 10)), (2026, datetime(2026, 7, 9))]:
        for day in range(3):
            d = base + timedelta(days=day)
            events.append({
                "event_id": f"EVT-{eid:04d}",
                "event_name": f"{SERIES_FESTIVAL} {year} · Día {day + 1}",
                "series": SERIES_FESTIVAL,
                "artist": "Varios",
                "venue": VENUE_FESTIVAL,
                "event_date": d.strftime("%Y-%m-%d"),
            })
            eid += 1
    # Ciclo Faro 2026: 8 concerts in reality, only the first 5 already exist in the warehouse
    cycle_dates = [datetime(2026, 7, 17) + timedelta(days=4 * k) for k in range(8)]
    cycle_event_ids = {}
    for k in range(5):
        events.append({
            "event_id": f"EVT-{eid:04d}",
            "event_name": f"{SERIES_CYCLE} 2026 · Noche {k + 1} · {CYCLE_ARTISTS[k]}",
            "series": SERIES_CYCLE,
            "artist": CYCLE_ARTISTS[k],
            "venue": VENUE_CYCLE,
            "event_date": cycle_dates[k].strftime("%Y-%m-%d"),
        })
        cycle_event_ids[k] = f"EVT-{eid:04d}"
        eid += 1

    # ---------- target: orders and tickets (history from the main platform) ----------
    orders, tickets = [], []
    oid, tid = 1, 1
    history_events = [e for e in events if e["series"] == SERIES_FESTIVAL]
    for _ in range(3000):
        buyer = rng.choice(individuals)
        ev = rng.choice(history_events)
        ev_date = datetime.strptime(ev["event_date"], "%Y-%m-%d")
        order_dt = ev_date - timedelta(days=rng.randint(1, 150), minutes=rng.randint(0, 1440))
        order_id = f"ORD-{oid:07d}"
        orders.append({
            "order_id": order_id,
            "individual_id": buyer["individual_id"],
            "order_datetime": order_dt.strftime("%Y-%m-%d %H:%M"),
            "channel": rng.choice(["web", "web", "web", "box_office", "partner"]),
            "source_system": "main_platform",
            "source_order_ref": f"MP{100000 + oid}",
        })
        for _ in range(rng.choice([1, 1, 2, 2, 3])):
            ttype = rng.choice(["general", "general", "early_bird", "vip"])
            price = {"general": 65.0, "early_bird": 49.0, "vip": 120.0}[ttype]
            tickets.append({
                "ticket_id": f"TKT-{tid:07d}",
                "order_id": order_id,
                "event_id": ev["event_id"],
                "individual_id": buyer["individual_id"],
                "attendee_name": "",
                "ticket_type": ttype,
                "price_eur": f"{price:.2f}",
                "status": "refunded" if rng.random() < 0.03 else "valid",
                "source_ticket_ref": f"MPT{500000 + tid}",
            })
            tid += 1
        oid += 1

    write_csv(TARGET / "individuals.csv", individuals, list(individuals[0].keys()))
    write_csv(TARGET / "events.csv", events, list(events[0].keys()))
    write_csv(TARGET / "orders.csv", orders, list(orders[0].keys()))
    write_csv(TARGET / "tickets.csv", tickets, list(tickets[0].keys()))

    # ---------- source: export from the second ticketing platform (Ciclo Faro 2026) ----------
    # One row per ticket. Different columns, Spanish headers, other formats, planted problems.
    source_rows, truth_rows = [], []
    new_people = []          # people not in the warehouse; some buy more than once
    new_event_truth = {k: f"NEW-EVENT-{k - 4}" for k in range(5, 8)}
    ticket_code = 880000

    for n in range(N_SOURCE_ORDERS):
        r = rng.random()
        if r < 0.38:
            # existing person, same email written differently
            person = rng.choice(individuals)
            true_ind = person["individual_id"]
            email = messy_email(person["email"], rng)
            case = "existing_messy_email"
        elif r < 0.45:
            # existing person, DIFFERENT email, same name and phone: hard case
            person = rng.choice(individuals)
            true_ind = person["individual_id"]
            email = make_email(person["first_name"], person["last_name"] + "x", rng)
            case = "existing_new_email"
        elif r < 0.48:
            # existing person, no email at all, only phone
            person = rng.choice(individuals)
            true_ind = person["individual_id"]
            email = ""
            case = "existing_no_email"
        elif r < 0.58 and new_people:
            # a NEW person buying again: must become ONE new individual, not two
            person, true_ind = rng.choice(new_people)
            email = messy_email(person["email"], rng)
            case = "new_repeat_buyer"
        else:
            person = make_person(rng)
            true_ind = f"NEW-PERSON-{len(new_people) + 1:05d}"
            new_people.append((person, true_ind))
            email = person["email"]
            case = "new_person"

        k = rng.randrange(8)
        ev_date = cycle_dates[k]
        true_event = cycle_event_ids.get(k, new_event_truth.get(k))
        order_dt = ev_date - timedelta(days=rng.randint(1, 90), minutes=rng.randint(0, 1440))
        order_ref = f"B-{24000 + n}"
        buyer_name = messy_name(person["first_name"], person["last_name"], rng)
        event_label = rng.choice([
            f"CICLO FARO 26 - {CYCLE_ARTISTS[k].upper()}",
            f"Ciclo Faro: {CYCLE_ARTISTS[k]}",
            f"{CYCLE_ARTISTS[k]} en Ciclo Faro",
        ])
        n_tickets = rng.choice([1, 1, 1, 2, 2, 3, 4])
        refunded_order = rng.random() < 0.05

        for t in range(n_tickets):
            ttype = rng.choice(["General", "General", "Anticipada", "VIP"])
            price = {"General": 32.0, "Anticipada": 25.0, "VIP": 55.0}[ttype]
            attendee = buyer_name if t == 0 else f"{rng.choice(FIRST_NAMES)} {rng.choice(LAST_NAMES)}"
            ticket_code += 1
            row = {
                "Nº Pedido": order_ref,
                "Fecha compra": order_dt.strftime("%d/%m/%Y %H:%M"),
                "Nombre comprador": buyer_name,
                "Email": email,
                "Teléfono": messy_phone(person["phone"], rng),
                "Evento": event_label,
                "Fecha evento": ev_date.strftime("%d-%m-%Y"),
                "Recinto": rng.choice([VENUE_CYCLE, "Castell (Jardins)", "Jardines del Castillo"]),
                "Tipo entrada": ttype,
                "Precio": f"{price:.2f}".replace(".", ",") + " €",
                "Nombre asistente": attendee,
                "Estado": "Devuelto" if refunded_order else "Pagado",
                "Código entrada": f"CF{ticket_code}",
                "Canal": rng.choice(["Web", "Web", "App", "Taquilla"]),
                "Acepta newsletter": rng.choice(["Sí", "No", ""]),
            }
            source_rows.append(row)
            truth_rows.append({
                "source_ticket_ref": row["Código entrada"],
                "true_individual": true_ind,
                "true_event": true_event,
                "case": case,
                "is_duplicate_row": "false",
            })

    # exact duplicate rows (export glitch): about 1%
    for _ in range(int(len(source_rows) * 0.01)):
        idx = rng.randrange(len(source_rows))
        source_rows.append(dict(source_rows[idx]))
        dup_truth = dict(truth_rows[idx])
        dup_truth["is_duplicate_row"] = "true"
        truth_rows.append(dup_truth)

    # shuffle rows and truth together
    paired = list(zip(source_rows, truth_rows))
    rng.shuffle(paired)
    source_rows = [p[0] for p in paired]
    truth_rows = [dict(p[1], source_row_number=i + 1) for i, p in enumerate(paired)]

    write_csv(SOURCE / "ticketera_b_export.csv", source_rows, list(source_rows[0].keys()))
    write_csv(TRUTH / "row_truth.csv", truth_rows,
              ["source_row_number", "source_ticket_ref", "true_individual", "true_event", "case", "is_duplicate_row"])

    column_truth = {
        "Nº Pedido": "orders.source_order_ref",
        "Fecha compra": "orders.order_datetime",
        "Nombre comprador": "individuals.first_name + individuals.last_name (split needed)",
        "Email": "individuals.email",
        "Teléfono": "individuals.phone",
        "Evento": "events.event_name (used to match artist / series)",
        "Fecha evento": "events.event_date",
        "Recinto": "events.venue",
        "Tipo entrada": "tickets.ticket_type (General->general, Anticipada->early_bird, VIP->vip)",
        "Precio": "tickets.price_eur (convert '25,00 €' -> 25.00)",
        "Nombre asistente": "tickets.attendee_name",
        "Estado": "tickets.status (Pagado->valid, Devuelto->refunded)",
        "Código entrada": "tickets.source_ticket_ref",
        "Canal": "orders.channel (Web/App->web, Taquilla->box_office)",
        "Acepta newsletter": "NO TARGET FIELD (should be flagged as unmapped, not invented)",
    }
    (TRUTH / "column_mapping_truth.json").write_text(json.dumps(column_truth, ensure_ascii=False, indent=2), encoding="utf-8")

    # summary
    cases = {}
    for t in truth_rows:
        cases[t["case"]] = cases.get(t["case"], 0) + 1
    print("Target:")
    print(f"  individuals {len(individuals)}, events {len(events)}, orders {len(orders)}, tickets {len(tickets)}")
    print("Source export (ticketera B):")
    print(f"  rows {len(source_rows)} (one per ticket), orders {N_SOURCE_ORDERS}")
    print(f"  new people in truth: {len(new_people)}, new events in truth: {len(new_event_truth)}")
    print("  rows by case:", json.dumps(cases))


if __name__ == "__main__":
    main()

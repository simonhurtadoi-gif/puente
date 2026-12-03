"""
Generate a second test export, from an invented "ticketing platform C".

It is built to differ from platform B: English headers, first name and surname in two
columns, other date and price formats, other category words, a city column, and a
festival that does not exist in the warehouse.

Reads the existing warehouse in data/target/ and changes nothing there or in B.
Writes:
  data/source/ticketera_c_export.csv
  data/ground_truth/ticketera_c/   the correct answers, only for eval/

Run:  python scripts/generate_ticketera_c.py
Only uses the Python standard library. Same seed, same data.
"""

import csv
import json
import random
from datetime import datetime, timedelta

from generate_data import (CITIES, FIRST_NAMES, LAST_NAMES, ROOT, SOURCE, TARGET,
                           USED_EMAILS, make_email, make_person, messy_email,
                           strip_accents, write_csv)

SEED = 7
N_ORDERS = 600
TRUTH = ROOT / "data" / "ground_truth" / "ticketera_c"

NEW_SERIES = "Sons de Cala"
NEW_ARTISTS = ["Vela Parda", "Orbe Calmo", "Nácar Dos", "Los Teldros"]
NEW_VENUE = "Moll de la Cala"

PRICES = {"Standard": 38.0, "Early Bird": 29.0, "VIP": 70.0}


def read_target(name):
    with open(TARGET / f"{name}.csv", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def event_catalogue():
    """The events platform C sells: some already in the warehouse, some new."""
    existing = read_target("events")
    catalogue = []
    # Three days of the 2026 main festival and two concerts of the cycle: already loaded.
    for event in existing:
        festival_2026 = event["series"] == "Festival Marea" and event["event_date"].startswith("2026")
        cycle = event["series"] == "Ciclo Faro" and event["artist"] in ("Banda Sal", "Cobre Lunar")
        if not (festival_2026 or cycle):
            continue
        if festival_2026:
            day = event["event_name"].rsplit(" ", 1)[1]
            titles = [f"Festival Marea 2026 - Day {day}", f"MAREA FESTIVAL 2026 (DAY {day})"]
        else:
            titles = [f"{event['artist']} @ Ciclo Faro", f"Ciclo Faro - {event['artist']}"]
        catalogue.append({"truth": event["event_id"], "titles": titles,
                          "date": datetime.strptime(event["event_date"], "%Y-%m-%d"),
                          "venues": [event["venue"], event["venue"].upper()]})
    # A festival the warehouse has never seen.
    for number, artist in enumerate(NEW_ARTISTS, start=1):
        catalogue.append({
            "truth": f"NEW-EVENT-{number}",
            "titles": [f"{NEW_SERIES}: {artist}", f"{artist} | {NEW_SERIES} 2026",
                       f"{NEW_SERIES.upper()} - {artist.upper()}"],
            "date": datetime(2026, 8, 20) + timedelta(days=number - 1),
            "venues": [NEW_VENUE, "Moll de la Cala (Port)"],
        })
    return catalogue


def phone_text(phone, rng):
    return rng.choice([f"+34 {phone[:3]} {phone[3:6]} {phone[6:]}", f"+34{phone}",
                       f"{phone[:3]} {phone[3:5]} {phone[5:7]} {phone[7:]}", phone])


def name_parts(person, rng):
    first, last = person["first_name"], person["last_name"]
    choice = rng.random()
    if choice < 0.15:
        return first.upper(), last.upper()
    if choice < 0.30:
        return strip_accents(first), strip_accents(last)
    if choice < 0.40:
        return first.lower(), last.lower()
    return first, last


def main():
    rng = random.Random(SEED)
    individuals = read_target("individuals")
    USED_EMAILS.update(p["email"].replace(".", "") for p in individuals)
    catalogue = event_catalogue()

    rows, truth = [], []
    new_people = []
    barcode = 410000
    for n in range(N_ORDERS):
        r = rng.random()
        if r < 0.30:
            person = rng.choice(individuals)
            true_id, case = person["individual_id"], "existing_messy_email"
            email = messy_email(person["email"], rng)
        elif r < 0.37:
            person = rng.choice(individuals)
            true_id, case = person["individual_id"], "existing_new_email"
            email = make_email(person["first_name"], person["last_name"] + "z", rng)
        elif r < 0.41:
            person = rng.choice(individuals)
            true_id, case, email = person["individual_id"], "existing_no_email", ""
        elif r < 0.52 and new_people:
            person, true_id = rng.choice(new_people)
            case, email = "new_repeat_buyer", messy_email(person["email"], rng)
        else:
            person = make_person(rng)
            true_id = f"NEW-PERSON-C{len(new_people) + 1:05d}"
            new_people.append((person, true_id))
            case, email = "new_person", person["email"]

        event = rng.choice(catalogue)
        booked = event["date"] - timedelta(days=rng.randint(1, 90),
                                           seconds=rng.randint(0, 86399))
        first, last = name_parts(person, rng)
        title, venue = rng.choice(event["titles"]), rng.choice(event["venues"])
        state = "Refunded" if rng.random() < 0.05 else "Paid"
        sales_point = rng.choice(["Online", "Online", "Online", "Box Office", "Reseller"])
        city = person["city"] or rng.choice(CITIES)
        opt_in = rng.choice(["Yes", "No"])

        for ticket in range(rng.choice([1, 1, 2, 2, 3])):
            admission = rng.choice(["Standard", "Standard", "Early Bird", "VIP"])
            holder = (f"{first} {last}" if ticket == 0
                      else f"{rng.choice(FIRST_NAMES)} {rng.choice(LAST_NAMES)}")
            barcode += 1
            code = f"SCT{barcode}"
            rows.append({
                "Booking Ref": f"SC-{7000 + n}",
                "Booked At": booked.strftime("%Y-%m-%d %H:%M:%S"),
                "First Name": first,
                "Surname": last,
                "E-mail": email,
                "Mobile": phone_text(person["phone"], rng),
                "City": city,
                "Show": title,
                "Show Date": event["date"].strftime("%d/%m/%Y"),
                "Location": venue,
                "Admission": admission,
                "Amount": f"{PRICES[admission]:.2f}",
                "Currency": "EUR",
                "Ticket Holder": holder,
                "Payment State": state,
                "Barcode": code,
                "Sales Point": sales_point,
                "Marketing Opt-in": opt_in,
            })
            truth.append({"source_ticket_ref": code, "true_individual": true_id,
                          "true_event": event["truth"], "case": case,
                          "is_duplicate_row": "false"})

    for _ in range(len(rows) // 100):  # export glitch: exact duplicate rows
        index = rng.randrange(len(truth))
        rows.append(dict(rows[index]))
        truth.append(dict(truth[index], is_duplicate_row="true"))

    paired = list(zip(rows, truth))
    rng.shuffle(paired)
    rows = [row for row, _ in paired]
    truth = [dict(answer, source_row_number=i) for i, (_, answer) in enumerate(paired, start=1)]

    write_csv(SOURCE / "ticketera_c_export.csv", rows, list(rows[0]))
    write_csv(TRUTH / "row_truth.csv", truth,
              ["source_row_number", "source_ticket_ref", "true_individual", "true_event",
               "case", "is_duplicate_row"])
    column_truth = {
        "Booking Ref": "orders.source_order_ref",
        "Booked At": "orders.order_datetime",
        "First Name": "individuals.first_name",
        "Surname": "individuals.last_name",
        "E-mail": "individuals.email",
        "Mobile": "individuals.phone",
        "City": "individuals.city",
        "Show": "events.event_name",
        "Show Date": "events.event_date",
        "Location": "events.venue",
        "Admission": "tickets.ticket_type",
        "Amount": "tickets.price_eur",
        "Currency": "NO TARGET FIELD",
        "Ticket Holder": "tickets.attendee_name",
        "Payment State": "tickets.status",
        "Barcode": "tickets.source_ticket_ref",
        "Sales Point": "orders.channel",
        "Marketing Opt-in": "NO TARGET FIELD",
    }
    (TRUTH / "column_mapping_truth.json").write_text(
        json.dumps(column_truth, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"Platform C export: {len(rows)} rows, {N_ORDERS} orders")
    print(f"  new people in truth: {len(new_people)}, new events: {len(NEW_ARTISTS)}, "
          f"events already in the warehouse: {len(catalogue) - len(NEW_ARTISTS)}")


if __name__ == "__main__":
    main()

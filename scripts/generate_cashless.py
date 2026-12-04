"""
Generate synthetic cashless data for the three days of Festival Marea 2026.

Reads data/target/ (and changes nothing there). Writes:
  data/source/cashless_transactions.csv   one row per top-up or purchase of a wristband
  data/source/cashless_activations.csv    wristband and ticket code, only for some
  data/ground_truth/cashless/             who really wore each wristband

Planted problems: wristband and ticket codes written differently, wristbands never
activated, activated against two tickets, against a ticket that does not exist, was
refunded or is for another day, typing errors that land on somebody else's ticket,
replacement wristbands, repeated rows.

Run:  python scripts/generate_cashless.py
Only uses the Python standard library. Same seed, same data.
"""

import csv
import random
from datetime import datetime, timedelta

from generate_data import ROOT, SOURCE, TARGET, TRUTH

SEED = 2026
DAYS = {"EVT-0004": "2026-07-09", "EVT-0005": "2026-07-10", "EVT-0006": "2026-07-11"}
BARS = ["Barra Escenario", "Barra Mar", "Barra Central", "Food Court", "Barra VIP"]
PRICES = ["3,00", "4,50", "6,00", "7,50", "9,00", "11,00", "13,50"]
TOP_UPS = ["10,00", "20,00", "30,00", "50,00"]

SHARE_WITH_WRISTBAND = 0.7
SHARE_ACTIVATED = 0.65
PLANTED = {"two_tickets": 15, "unknown_ticket": 20, "refunded_ticket": 12,
           "wrong_day": 15, "typo_on_other_ticket": 12, "replacement": 20}
REPEATED_ACTIVATIONS = 25
REPEATED_TRANSACTIONS = 60


def read(name):
    with open(TARGET / f"{name}.csv", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def write(path, rows, columns, delimiter=";"):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, columns, delimiter=delimiter)
        writer.writeheader()
        writer.writerows(rows)


def new_uid(rng, used):
    while True:
        uid = "04" + "".join(rng.choice("0123456789ABCDEF") for _ in range(8))
        if uid not in used:
            used.add(uid)
            return uid


def as_reader_writes_it(uid):
    """The activation desk writes the same wristband in another way."""
    return ":".join(uid[i:i + 2] for i in range(0, len(uid), 2)).lower()


def as_typed(code, rng):
    """A ticket code typed by hand."""
    choice = rng.random()
    if choice < 0.08:
        return code.lower()
    if choice < 0.14:
        return f"{code[:3]}-{code[3:]}"
    if choice < 0.20:
        return f" {code[:3]} {code[3:]} "
    return code


def visit(rng, day, start_hour, end_hour):
    """Sorted moments of one festival day, between two hours counted from midnight."""
    midnight = datetime.fromisoformat(day)
    count = rng.randint(1, 3) + rng.randint(2, 8)
    return sorted(midnight + timedelta(seconds=rng.randint(start_hour * 3600, end_hour * 3600))
                  for _ in range(count))


def purchases(rng, uid, moments):
    rows = []
    for number, moment in enumerate(moments):
        top_up = number == 0 or rng.random() < 0.12
        rows.append({"Id operación": None, "Pulsera": uid,
                     "Fecha hora": moment.strftime("%d/%m/%Y %H:%M:%S"),
                     "Barra": "Punto de recarga" if top_up else rng.choice(BARS),
                     "Importe": rng.choice(TOP_UPS if top_up else PRICES),
                     "Tipo": "Recarga" if top_up else "Consumo", "_time": moment})
    return rows


def main():
    rng = random.Random(SEED)
    tickets = [t for t in read("tickets") if t["event_id"] in DAYS]
    valid = [t for t in tickets if t["status"] == "valid"]
    refunded = [t for t in tickets if t["status"] == "refunded"]
    by_ref = {t["source_ticket_ref"]: t for t in valid}
    wearers = rng.sample(valid, int(len(valid) * SHARE_WITH_WRISTBAND))
    activated = set(rng.sample(range(len(wearers)), int(len(wearers) * SHARE_ACTIVATED)))

    # Which activated wearers get which problem.
    pool = rng.sample(sorted(activated), sum(PLANTED.values()))
    case_of = {}
    for case, count in PLANTED.items():
        for _ in range(count):
            case_of[pool.pop()] = case

    used, transactions, activations, truth_bands = set(), [], [], []
    for index, ticket in enumerate(wearers):
        day, ref = DAYS[ticket["event_id"]], ticket["source_ticket_ref"]
        case = case_of.get(index, "clean" if index in activated else "never_activated")
        uid = new_uid(rng, used)
        if case == "replacement":  # the first wristband stops before the second starts
            second = new_uid(rng, used)
            bands = [(uid, visit(rng, day, 16, 20)), (second, visit(rng, day, 21, 27))]
        else:
            bands = [(uid, visit(rng, day, 16, 27))]
        for band, moments in bands:
            transactions += purchases(rng, band, moments)
            truth_bands.append((band, ref, case))
            if index not in activated:
                continue
            typed = ref
            if case == "unknown_ticket":
                typed = f"MPT9{rng.randint(10000, 99999)}"
            elif case == "refunded_ticket":
                typed = rng.choice(refunded)["source_ticket_ref"]
            elif case == "wrong_day":
                typed = rng.choice([t for t in valid if t["event_id"] != ticket["event_id"]
                                    ])["source_ticket_ref"]
            elif case == "typo_on_other_ticket":
                typed = rng.choice([r for r, t in by_ref.items()
                                    if t["event_id"] == ticket["event_id"] and r != ref])
            row = {"UID pulsera": as_reader_writes_it(band),
                   "Código entrada": as_typed(typed, rng),
                   "Fecha activación": moments[0].strftime("%d/%m/%Y %H:%M")}
            activations.append(row)
            if case == "two_tickets":
                other = rng.choice([r for r in by_ref if r != ref])
                activations.append({**row, "Código entrada": other})

    activations += [dict(row) for row in rng.sample(activations, REPEATED_ACTIVATIONS)]
    rng.shuffle(activations)

    transactions.sort(key=lambda r: (r["_time"], r["Pulsera"]))
    for number, row in enumerate(transactions, start=1):
        row["Id operación"] = f"OP{number:07d}"
    owner = {band: (ref, case) for band, ref, case in truth_bands}
    truth = [{"operation_id": r["Id operación"], "true_ticket_ref": owner[r["Pulsera"]][0],
              "case": owner[r["Pulsera"]][1]} for r in transactions]
    for row in rng.sample(transactions, REPEATED_TRANSACTIONS):
        transactions.insert(transactions.index(row), dict(row))
    for row in transactions:
        row.pop("_time", None)

    write(SOURCE / "cashless_transactions.csv", transactions,
          ["Id operación", "Pulsera", "Fecha hora", "Barra", "Importe", "Tipo"])
    write(SOURCE / "cashless_activations.csv", activations,
          ["UID pulsera", "Código entrada", "Fecha activación"])
    write(TRUTH / "cashless" / "transactions_truth.csv", truth,
          ["operation_id", "true_ticket_ref", "case"], delimiter=",")
    print(f"{len(transactions)} transaction rows ({REPEATED_TRANSACTIONS} repeated), "
          f"{len(truth_bands)} wristbands, {len(activations)} activation rows")
    print(f"Written to {SOURCE.relative_to(ROOT)} and {TRUTH.relative_to(ROOT)}/cashless")


if __name__ == "__main__":
    main()

"""
Make a harder copy of the warehouse for schema discovery: trap columns whose numbers
overlap by chance, so that looking at matching values is not enough.

Reads data/target/ and changes nothing there. Writes data/target_hard/. The correct
model is still schema/target_schema.json: no trap column is a key or a reference.

Run:  python scripts/generate_hard_warehouse.py
Only uses the Python standard library. Same input, same output.
"""

import csv
import random

from generate_data import ROOT, TARGET, write_csv

SEED = 13
HARD = ROOT / "data" / "target_hard"


def read(name):
    with open(TARGET / f"{name}.csv", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def main():
    rng = random.Random(SEED)
    tables = {name: read(name) for name in ("individuals", "events", "orders", "tickets")}

    # A unique number per person, and per event: both look like keys.
    numbers = rng.sample(range(1, len(tables["individuals"]) + 1), len(tables["individuals"]))
    for row, number in zip(tables["individuals"], numbers):
        row["loyalty_number"] = number
    positions = rng.sample(range(1, len(tables["events"]) + 1), len(tables["events"]))
    for row, position in zip(tables["events"], positions):
        row["listing_position"] = position

    # Plain numbers elsewhere that fall entirely inside those two ranges.
    for row in tables["tickets"]:
        row["seat_number"] = rng.randint(1, 400)
        row["gate"] = rng.randint(1, 8)
    for row in tables["orders"]:
        row["queue_position"] = rng.randint(1, 1500)

    for name, rows in tables.items():
        write_csv(HARD / f"{name}.csv", rows, list(rows[0]))
    print(f"Harder warehouse written to {HARD}: 5 trap columns added")


if __name__ == "__main__":
    main()

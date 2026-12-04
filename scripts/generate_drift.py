"""
Generate version 2 of the platform B export, with known format changes.

It reads data/source/ticketera_b_export.csv and changes nothing in it. The rows keep
their order, so the correct answers of platform B also hold for version 2.

Writes:
  data/source/ticketera_b_export_v2.csv
  data/ground_truth/drift_truth.json    the changes and how they should be classified

Run:  python scripts/generate_drift.py
Only uses the Python standard library. Same input, same output.
"""

import csv
import json
import random
from datetime import datetime

from generate_data import SOURCE, TRUTH, write_csv

SEED = 11
NEW_TYPE = "Último minuto"
SHARE_NEW_TYPE = 0.04
PROMO_CODES = ["VERANO10", "FARO15", "AMIGOS2X1"]

CHANGES = [
    {"kind": "renamed_column", "column": "Email", "new_name": "Correo electrónico",
     "risk": "needs review"},
    {"kind": "new_column", "column": "Código promocional", "risk": "compatible"},
    {"kind": "format_change", "column": "Fecha compra", "risk": "breaking"},
    {"kind": "new_category", "column": "Tipo entrada", "value": NEW_TYPE,
     "risk": "needs review"},
    {"kind": "missing_column", "column": "Canal", "risk": "breaking"},
]


def main():
    rng = random.Random(SEED)
    with open(SOURCE / "ticketera_b_export.csv", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))

    # Decided per ticket code, so that exact duplicate rows stay identical.
    codes = list(dict.fromkeys(row["Código entrada"] for row in rows))
    new_type = set(rng.sample(codes, int(len(codes) * SHARE_NEW_TYPE)))
    promo = {code: rng.choice(PROMO_CODES) if rng.random() < 0.2 else "" for code in codes}

    changed = []
    for row in rows:
        code = row["Código entrada"]
        out = {}
        for column, value in row.items():
            if column == "Canal":
                continue
            if column == "Email":
                column = "Correo electrónico"
            if column == "Fecha compra":
                value = datetime.strptime(value, "%d/%m/%Y %H:%M").strftime("%Y-%m-%d %H:%M:%S")
            if column == "Tipo entrada" and code in new_type:
                value = NEW_TYPE
            out[column] = value
        out["Código promocional"] = promo[code]
        changed.append(out)

    write_csv(SOURCE / "ticketera_b_export_v2.csv", changed, list(changed[0]))
    TRUTH.mkdir(parents=True, exist_ok=True)
    (TRUTH / "drift_truth.json").write_text(
        json.dumps({"file": "ticketera_b_export_v2.csv", "recipe_of": "ticketera_b",
                    "overall_risk": "breaking", "changes": CHANGES},
                   ensure_ascii=False, indent=2), encoding="utf-8")
    affected = sum(row["Tipo entrada"] == NEW_TYPE for row in changed)
    print(f"Platform B version 2: {len(changed)} rows, {len(CHANGES)} planted changes, "
          f"{affected} rows with the new ticket type")


if __name__ == "__main__":
    main()

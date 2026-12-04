"""
Measure the blind ticketera_e run. The run read the file with the wrong delimiter, so
its record numbers do not match the correct answers. This script reads the export the
right way and follows each ticket code into what the run held back or removed.

Run (from the project folder, with $env:PYTHONPATH="src"):
    python eval/compare_ticketera_e.py

It reads the file the way the checked-out code does, so it needs the code of the run.
"""

import csv
import io
import json
import re
import sys
from collections import Counter
from pathlib import Path

from puente.profile import read_rows

ROOT = Path(__file__).resolve().parent.parent
TRUTH = ROOT / "data" / "ground_truth" / "ticketera_e"
OUTPUT = ROOT / "output" / "ticketera_e"
SOURCE = ROOT / "data" / "source" / "ticketera_e_export.csv"
CODE = re.compile(r"FM-\d{7}")


def read(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def true_records(layout):
    """The export read correctly: skip the title lines, split on tabs."""
    text = SOURCE.read_bytes().decode(layout["encoding"])
    table = "".join(io.StringIO(text, newline="").readlines()[layout["lines_before_header"]:])
    rows = list(csv.reader(io.StringIO(table, newline=""), delimiter=layout["delimiter"]))
    return rows[0], rows[1:]


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    layout = json.loads((TRUTH / "column_mapping.json").read_text(encoding="utf-8"))
    truth = read(TRUTH / "rows.csv")
    summary = json.loads((OUTPUT / "run_summary.json").read_text(encoding="utf-8"))
    proposal = json.loads((OUTPUT / "mapping_as_proposed.json").read_text(encoding="utf-8"))

    proposed = {m["source_column"]: sorted(m["target_fields"]) for m in proposal["mappings"]}
    columns = layout["columns"]
    exact = sum(proposed.get(name) == sorted(fields) for name, fields in columns.items())
    expected_fields = {f for fields in columns.values() for f in fields}
    found_fields = {f for fields in proposed.values() for f in fields}
    print(f"COLUMNS IN THE EXPORT: {len(columns)}, columns seen by the run: {len(proposed)}")
    print(f"Columns mapped exactly right: {exact} of {len(columns)}")
    print(f"Target fields found: {len(expected_fields & found_fields)} of {len(expected_fields)}")

    header, records = true_records(layout)
    print(f"\nRECORDS read correctly: {len(records)} (answers have {len(truth)}); "
          f"the run counted {summary['source_rows']}")

    _, run_rows = read_rows(SOURCE)
    texts = [" ".join(str(v) for v in row.values()) for row in run_rows]
    removed = set(summary["duplicate_row_numbers"])
    held = {int(r["source_row"]) for r in read(OUTPUT / "unresolved_rows.csv")}
    every = set(range(1, len(run_rows) + 1))
    print(f"Run records: {len(held)} held back, {len(removed)} removed as duplicates, "
          f"{len(every - held - removed)} neither")

    # Where did each ticket code of the export end up?
    in_export = Counter(code for row in records for code in set(CODE.findall("\t".join(row))))
    in_held, in_removed = Counter(), Counter()
    for number, text in enumerate(texts, start=1):
        target = in_removed if number in removed else in_held
        target.update(set(CODE.findall(text)))
    lost = {c for c in in_export if not in_held[c] and not in_removed[c]}
    print(f"\nTicket codes in the export: {len(in_export)}, "
          f"absent from both held and removed: {len(lost)}")

    expected_copies = Counter(r["source_ticket_ref"] for r in truth
                              if r["outcome"] == "duplicate" and r["source_ticket_ref"])
    wrong = {c: n for c, n in in_removed.items() if n > expected_copies[c]}
    print(f"Removed records with a ticket code: {sum(in_removed.values())}, "
          f"of them not a duplicate in the answers: {sum(wrong.values())}")
    print(f"Removed records without a ticket code: "
          f"{sum(not CODE.search(texts[n - 1]) for n in removed)}")
    for number in sorted(removed):
        if not CODE.search(texts[number - 1]):
            print(f"   record {number}: {texts[number - 1][:70]!r}")

    reasons = Counter((r["outcome"], r["reason"] or "-") for r in truth)
    print("\nEXPECTED OUTCOMES (nothing was loaded)")
    for (outcome, reason), count in sorted(reasons.items()):
        print(f"   {count:>4}  {outcome:<18}{reason}")
    for reason in ("exact_duplicate_row", "duplicate_row_differing_only_in_case_or_whitespace"):
        codes = [r["source_ticket_ref"] for r in truth if r["reason"] == reason]
        caught = sum(in_removed[c] > 0 for c in set(codes))
        print(f"Ticket codes with a '{reason}' where a copy was removed: "
              f"{caught} of {len(set(codes))}")

    tickets = read(TRUTH / "tickets.csv")
    people = read(TRUTH / "individuals.csv")
    events = read(TRUTH / "events.csv")
    print(f"\nTickets built: {summary['created']['tickets']} of {len(tickets)}")
    print(f"New people created: {summary['created']['individuals']} of "
          f"{sum(p['action'] == 'create' for p in people)}")
    print(f"Existing people matched: 0 of {sum(p['action'] == 'match_existing' for p in people)}")
    print(f"New events created: {summary['created']['events']} of "
          f"{sum(e['action'] == 'create' for e in events)}")
    print(f"Checks passed: {summary['checks_passed']} of {summary['checks_total']}, "
          f"ready to load: {summary['ready_to_load']}")


if __name__ == "__main__":
    main()

"""
Recognise events and people that already exist in the warehouse.

Events are handled in events.py, people in people.py.

Run (from the project folder):
    $env:PYTHONPATH="src"; .\\.venv\\Scripts\\python.exe -m puente.resolve
"""

import json
from collections import Counter
from pathlib import Path

from puente.events import resolve_events
from puente.people import resolve_people
from puente.profile import DEFAULT_SOURCE, read_rows
from puente.records import load_mapping, load_records

ROOT = Path(__file__).resolve().parents[2]
TARGET = ROOT / "data" / "target"
OUTPUT = ROOT / "output" / "resolution.json"

METHODS = ["email", "phone", "model", "new", "unresolved"]


def resolve(source=DEFAULT_SOURCE, client=None, mapping=None, event_decisions=None,
            records=None, use_model=True):
    mapping = mapping or load_mapping()
    records = load_records(mapping, source) if records is None else records
    _, events = read_rows(TARGET / "events.csv")
    _, individuals = read_rows(TARGET / "individuals.csv")
    return {
        "source_file": Path(source).name,
        "mapping_approved": mapping["approved"],
        "events": resolve_events(records, events, event_decisions),
        "people": resolve_people(records, individuals, client, use_model),
    }


def print_resolution(result):
    print("EVENTS")
    for e in result["events"]:
        print(f"   {e['event_date']}  {e['artist']:<20} {e['method']:<10} "
              f"{e['event_id'] or '-':<9} {len(e['rows'])} rows")
    counts = Counter(e["method"] for e in result["events"])
    print("   " + ", ".join(f"{method}: {count}" for method, count in counts.items()))

    people = result["people"]
    buyers = Counter(p["method"] for p in people)
    rows = Counter()
    for p in people:
        rows[p["method"]] += len(p["rows"])
    print(f"\nPEOPLE ({len(people)} distinct buyers in the export)")
    print(f"   {'decided by':<12}{'buyers':>8}{'rows':>8}")
    for method in METHODS:
        print(f"   {method:<12}{buyers[method]:>8}{rows[method]:>8}")
    flagged = sum(1 for p in people if p["method"] == "new" and p["possible_duplicate_of"])
    repeat = sum(1 for p in people if p["method"] == "new" and len(p["rows"]) > 1)
    print(f"\n   new buyers with more than one row: {repeat}")
    print(f"   new buyers flagged as possible duplicates: {flagged}")


def main():
    result = resolve()
    print_resolution(result)
    OUTPUT.parent.mkdir(exist_ok=True)
    OUTPUT.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nSaved to {OUTPUT}")


if __name__ == "__main__":
    main()

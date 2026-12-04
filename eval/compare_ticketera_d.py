"""
Measure a ticketera_d run against its correct answers, whose format differs from the
one eval/evaluate.py reads. The metrics themselves are reused from evaluate.py.
CLEANED VALUES are recomputed with the current code; the rest comes from the run.

Run (from the project folder, with $env:PYTHONPATH="src"):
    python eval/compare_ticketera_d.py              (the blind run)
    python eval/compare_ticketera_d.py output/ticketera_d/after_fixes --original
"""

import csv
import json
import sys
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

import evaluate as ev
from puente import normalize as n
from puente import records

ROOT = Path(__file__).resolve().parent.parent
TRUTH = ROOT / "data" / "ground_truth" / "ticketera_d"
OUTPUT = ROOT / "output" / "ticketera_d"
SOURCE = OUTPUT / "input" / "ticketera_d_export_minus1.csv"
PROPOSAL = OUTPUT / "mapping_proposal.json"
REMOVED_RECORD = 599  # the malformed record that was taken out of the copy


def read(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def copy_number(original):
    """Record number in the file that was run (None if it was not in it)."""
    if REMOVED_RECORD is None:
        return original
    if original == REMOVED_RECORD:
        return None
    return original if original < REMOVED_RECORD else original - 1


def load_truth():
    people = {p["person_key"]: p for p in read(TRUTH / "individuals.csv")}
    rows = read(TRUTH / "rows.csv")
    for row in rows:
        row["number"] = copy_number(int(row["row_number"]))
    return {"rows": rows, "people": people,
            "events": {e["event_key"]: e for e in read(TRUTH / "events.csv")},
            "orders": {o["source_order_ref"]: o for o in read(TRUTH / "orders.csv")},
            "tickets": {t["source_ticket_ref"]: t for t in read(TRUTH / "tickets.csv")}}


def mapping_report(proposal):
    truth = json.loads((TRUTH / "column_mapping.json").read_text(encoding="utf-8"))
    described = {column: " + ".join(fields) for column, fields in truth["columns"].items()}
    ev.print_mapping_report(ev.evaluate_mapping(proposal, described))


def translation_report(proposal, truth):
    """For each source word: what did the loaded tickets with that word expect?"""
    source = ev_source_rows()
    columns = {"tickets.ticket_type": "ticket_type", "tickets.status": "status",
               "orders.channel": "channel"}
    print("\nCATEGORY WORDS (judged on rows that should load as written)")
    for field, name in columns.items():
        column = records.column_for(proposal, field)
        expected = defaultdict(Counter)
        for row in truth["rows"]:
            if row["outcome"] != "load" or row["number"] is None:
                continue
            ticket = truth["tickets"][row["source_ticket_ref"]]
            value = (ticket[name] if name != "channel"
                     else truth["orders"][ticket["source_order_ref"]][name])
            expected[source[row["number"] - 1][column].strip()][value] += 1
        counts = Counter()
        for word, found in sorted(expected.items()):
            proposed = proposal["value_translations"][field].get(word)
            right = found.most_common(1)[0][0]
            verdict = "unresolved" if not proposed else "right" if proposed == right else "wrong"
            counts[verdict] += 1
            if verdict != "right":
                print(f"   {verdict}: {field} {word!r}: proposed {proposed}, "
                      f"expected {dict(found)}")
        print(f"{field}: {dict(counts)} words")


def ev_source_rows():
    from puente.profile import read_rows
    return read_rows(SOURCE)[1]


def cleaning_report(proposal, truth):
    """Which cleaned values are right, on the rows that should load?"""
    cleaned = records.load_records({**proposal, "approved": True}, SOURCE)
    hits, total = Counter(), Counter()
    for row in truth["rows"]:
        if row["outcome"] != "load" or row["number"] is None:
            continue
        record = cleaned[row["number"] - 1]
        ticket = truth["tickets"][row["source_ticket_ref"]]
        order = truth["orders"][ticket["source_order_ref"]]
        expected = {"order_datetime": order["order_datetime"], "channel": order["channel"],
                    "event_date": truth["events"][ticket["event_key"]]["event_date"],
                    "ticket_type": ticket["ticket_type"], "status": ticket["status"],
                    "price": Decimal(ticket["price_eur"])}
        for name, value in expected.items():
            total[name] += 1
            hits[name] += record[name] == value
    print("\nCLEANED VALUES (rows that should load)")
    for name in total:
        print(f"   {name:<16}{ev.ratio(hits[name], total[name])}")


def rows_report(truth):
    summary = json.loads((OUTPUT / "run_summary.json").read_text(encoding="utf-8"))
    held = {int(r["source_row"]) for r in read(OUTPUT / "unresolved_rows.csv")}
    removed = set(summary["duplicate_row_numbers"])
    table = Counter()
    for row in truth["rows"]:
        number = row["number"]
        did = ("not in the file that was run" if number is None else
               "removed as duplicate" if number in removed else
               "held back" if number in held else "built")
        table[(row["outcome"], row["reason"] or "-", did)] += 1
    print("\nROWS: expected outcome, reason, what the pipeline did")
    for (outcome, reason, did), count in sorted(table.items()):
        print(f"   {count:>4}  {outcome:<18}{reason:<42}{did}")


def matching_report(resolution, truth):
    rows = []
    for row in truth["rows"]:
        if row["outcome"] != "load" or row["number"] is None:
            continue
        person = truth["people"][row["person_key"]]
        rows.append({"source_row_number": row["number"], "true_event": row["event_key"],
                     "true_individual": person["existing_individual_id"] or row["person_key"],
                     "case": person["scenario"]})
    events = ev.evaluate_events(resolution, rows)
    ev.print_resolution_report(events, ev.evaluate_people(resolution, rows))
    ev.print_flags_report(ev.evaluate_flags(resolution, rows))
    print(f"\nEvent groups proposed for the whole file: {len(resolution['events'])} "
          f"(true events: {len(truth['events'])})")
    print("Event methods:", dict(Counter(e["method"] for e in resolution["events"])))


def majority(pairs):
    """{our new ID: the true key most of its tickets belong to}."""
    found = defaultdict(Counter)
    for ours, true in pairs:
        found[ours][true] += 1
    return {ours: counts.most_common(1)[0][0] for ours, counts in found.items()}


def tickets_report(truth):
    """Compare the load files with the expected tickets, joined by source ticket code."""
    load = OUTPUT / "load"
    files = {name.split("_", 1)[-1]: read(load / name) for name in
             ("1_individuals.csv", "2_events.csv", "3_orders.csv", "4_tickets.csv")
             if (load / name).exists()}
    built = files.get("tickets.csv", [])
    print("\nLOAD FILES")
    print(f"Tickets built: {len(built)} (expected {len(truth['tickets'])})")
    if not built:
        return
    orders = {o["order_id"]: o for o in files["orders.csv"]}
    known = [t for t in built if t["source_ticket_ref"] in truth["tickets"]]
    extra = [t for t in built if t["source_ticket_ref"] not in truth["tickets"]]
    print(f"Built tickets that are expected: {len(known)}, not expected: {len(extra)}")
    for t in extra[:10]:
        reason = next((r["reason"] for r in truth["rows"]
                       if r["source_ticket_ref"] == t["source_ticket_ref"]), "?")
        print(f"   unexpected {t['source_ticket_ref']}: {reason}")

    new_individuals = {i["individual_id"] for i in files["individuals.csv"]}
    new_events = {e["event_id"] for e in files["events.csv"]}
    pairs = [(t, truth["tickets"][t["source_ticket_ref"]]) for t in known]
    person_of = majority((orders[t["order_id"]]["individual_id"], x["person_key"])
                         for t, x in pairs)
    event_of = majority((t["event_id"], x["event_key"]) for t, x in pairs)
    hits = Counter()
    for t, x in pairs:
        order = orders[t["order_id"]]
        expected = truth["orders"][x["source_order_ref"]]
        person = truth["people"][x["person_key"]]
        ours = order["individual_id"]
        hits["event"] += (person_of is not None and (
            event_of[t["event_id"]] == x["event_key"] if t["event_id"] in new_events
            else t["event_id"] == x["event_key"]))
        hits["buyer"] += (person_of[ours] == x["person_key"]
                          and person["action"] == "create" if ours in new_individuals
                          else ours == person["existing_individual_id"])
        hits["ticket_type"] += t["ticket_type"] == x["ticket_type"]
        hits["status"] += t["status"] == x["status"]
        hits["price"] += Decimal(t["price_eur"]) == Decimal(x["price_eur"])
        hits["channel"] += order["channel"] == expected["channel"]
        hits["order_datetime"] += order["order_datetime"] == expected["order_datetime"]
        hits["attendee_name"] += (n.name_key(t["attendee_name"])
                                  == n.name_key(x["attendee_name"]))
    for name, count in hits.items():
        print(f"   {name:<16}{ev.ratio(count, len(pairs))}")
    true_new = sum(e["action"] == "create" for e in truth["events"].values())
    print(f"New events in the load files: {len(new_events)} (expected {true_new})")
    expected_new = sum(p["action"] == "create" for p in truth["people"].values())
    print(f"New individuals in the load files: {len(new_individuals)} (expected {expected_new})")


def main():
    global OUTPUT, SOURCE, REMOVED_RECORD
    arguments = [a for a in sys.argv[1:] if a != "--original"]
    if arguments:
        OUTPUT = Path(arguments[0]).resolve()
    if "--original" in sys.argv:
        SOURCE, REMOVED_RECORD = ROOT / "data" / "source" / "ticketera_d_export.csv", None
    sys.stdout.reconfigure(encoding="utf-8")
    proposal = records.load_mapping(PROPOSAL)
    resolution = json.loads((OUTPUT / "resolution.json").read_text(encoding="utf-8"))
    truth = load_truth()
    mapping_report(proposal)
    translation_report(proposal, truth)
    cleaning_report(proposal, truth)
    rows_report(truth)
    matching_report(resolution, truth)
    tickets_report(truth)


if __name__ == "__main__":
    main()

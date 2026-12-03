"""
Measure the pipeline's output against the correct answers.

This is the only code allowed to read data/ground_truth.
It measures the column mapping, the event matching and the person matching.

Run:  python eval/evaluate.py              (platform B)
      python eval/evaluate.py ticketera_c  (outputs in output/ticketera_c)
"""

import csv
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROPOSAL = ROOT / "output" / "mapping_proposal.json"
MAPPING_TRUTH = ROOT / "data" / "ground_truth" / "column_mapping_truth.json"

RESOLUTION = ROOT / "output" / "resolution.json"
RUN_SUMMARY = ROOT / "output" / "run_summary.json"
ROW_TRUTH = ROOT / "data" / "ground_truth" / "row_truth.csv"

TARGET_FIELD = r"\b(?:individuals|events|orders|tickets)\.\w+"


def expected_fields(description):
    """Read the target fields from a truth entry, ignoring the notes in brackets."""
    return set(re.findall(TARGET_FIELD, description.split("(")[0]))


def judge(expected, proposed):
    if proposed == expected:
        return "correct"
    if proposed & expected:
        return "partial"
    return "wrong"


def evaluate_mapping(proposal, truth):
    """Compare proposed and expected target fields, column by column."""
    proposed_by_column = {m["source_column"]: m for m in proposal["mappings"]}
    columns = []
    for column, description in truth.items():
        mapping = proposed_by_column.get(column)
        expected = expected_fields(description)
        proposed = set(mapping["target_fields"]) if mapping else set()
        columns.append({
            "column": column,
            # A column missing from the proposal is wrong, even if it has no target.
            "verdict": judge(expected, proposed) if mapping else "wrong",
            "expected": expected,
            "proposed": proposed,
            "confidence": mapping["confidence"] if mapping else None,
            "reason": mapping["reason"] if mapping else "column missing from the proposal",
        })

    hits = sum(len(c["expected"] & c["proposed"]) for c in columns)
    n_proposed = sum(len(c["proposed"]) for c in columns)
    n_expected = sum(len(c["expected"]) for c in columns)
    return {
        "columns": columns,
        "correct": sum(c["verdict"] == "correct" for c in columns),
        "total": len(columns),
        "field_hits": hits,
        "fields_proposed": n_proposed,
        "fields_expected": n_expected,
        "precision": hits / n_proposed if n_proposed else 0.0,
        "recall": hits / n_expected if n_expected else 0.0,
    }


def describe(fields):
    return " + ".join(sorted(fields)) or "(no target)"


def print_mapping_report(result):
    print("COLUMN MAPPING")
    print(f"Columns exactly right: {result['correct']} of {result['total']} "
          f"({result['correct'] / result['total']:.0%})")
    print(f"Field precision: {result['precision']:.0%} "
          f"({result['field_hits']} of {result['fields_proposed']} proposed fields are right)")
    print(f"Field recall:    {result['recall']:.0%} "
          f"({result['field_hits']} of {result['fields_expected']} expected fields were found)")

    misses = [c for c in result["columns"] if c["verdict"] != "correct"]
    if not misses:
        print("\nNo mistakes.")
    for c in misses:
        print(f"\n{c['verdict'].upper()}: {c['column']}")
        print(f"   expected:   {describe(c['expected'])}")
        print(f"   proposed:   {describe(c['proposed'])}")
        print(f"   confidence: {c['confidence']}")
        print(f"   reason:     {c['reason']}")


def ratio(hits, total):
    return f"{hits / total:.1%} ({hits} of {total})" if total else "n/a (0 cases)"


def predictions_by_row(groups):
    """Map each source row (numbered from 1, as in the truth file) to its group."""
    return {row + 1: group for group in groups for row in group["rows"]}


def evaluate_events(resolution, truth):
    """A row is right if it points to the true event, or to a new group that stands for it."""
    predicted = predictions_by_row(resolution["events"])
    new_groups = defaultdict(Counter)
    for row in truth:
        group = predicted[int(row["source_row_number"])]
        if group["method"] == "new":
            new_groups[group["key"]][row["true_event"]] += 1
    # Each new group stands for the true event most of its rows belong to, once.
    stands_for, taken = {}, set()
    for key, counts in sorted(new_groups.items(), key=lambda kv: -sum(kv[1].values())):
        best = next((e for e, _ in counts.most_common() if e.startswith("NEW") and e not in taken), None)
        stands_for[key] = best
        taken.add(best)

    right = 0
    for row in truth:
        group = predicted[int(row["source_row_number"])]
        answer = group["event_id"] or stands_for.get(group["key"])
        right += answer == row["true_event"]
    true_new = {r["true_event"] for r in truth if r["true_event"].startswith("NEW")}
    return {"rows_right": right, "rows": len(truth),
            "new_true": len(true_new), "new_proposed": len(new_groups),
            "new_found": len(true_new & taken)}


def evaluate_people(resolution, truth):
    predicted = predictions_by_row(resolution["people"])
    merged = merged_right = existing = existing_found = 0
    by_method, by_case = defaultdict(Counter), defaultdict(Counter)
    errors = []
    true_rows, group_rows = defaultdict(set), defaultdict(set)

    for row in truth:
        number = int(row["source_row_number"])
        person = predicted[number]
        actual, guess = row["true_individual"], person["individual_id"]
        is_existing = actual.startswith("IND-")
        if guess:
            merged += 1
            merged_right += guess == actual
            by_method[person["method"]]["total"] += 1
            by_method[person["method"]]["right"] += guess == actual
        if is_existing:
            existing += 1
            existing_found += guess == actual
        else:
            true_rows[actual].add(number)
        if not guess:
            group_rows[person["key"]].add(number)

        right = guess == actual if is_existing else guess is None
        by_case[row["case"]]["total"] += 1
        by_case[row["case"]]["right"] += right
        if not right:
            kind = ("existing person missed" if not guess
                    else "merged with the wrong person" if is_existing
                    else "new person merged with an existing one")
            errors.append({"kind": kind, "case": row["case"], "row": number,
                           "truth": actual, "got": guess or "new", "person": person})

    # A new person is well grouped if one new group holds exactly their rows.
    groups = {frozenset(rows) for rows in group_rows.values()}
    well_grouped = [p for p, rows in true_rows.items() if frozenset(rows) in groups]
    repeat = [p for p, rows in true_rows.items() if len(rows) > 1]
    return {"merged": merged, "merged_right": merged_right,
            "existing": existing, "existing_found": existing_found,
            "by_method": by_method, "by_case": by_case, "errors": errors,
            "new_people": len(true_rows), "new_well_grouped": len(well_grouped),
            "new_groups_proposed": len(group_rows),
            "repeat": len(repeat), "repeat_well_grouped": len(set(repeat) & set(well_grouped))}


def print_resolution_report(events, people):
    print("\nEVENT MATCHING")
    print(f"Rows with the right event: {ratio(events['rows_right'], events['rows'])}")
    print(f"New events found: {events['new_found']} of {events['new_true']} "
          f"({events['new_proposed']} proposed)")

    print("\nPERSON MATCHING (rows, exact duplicate rows left out)")
    print(f"Precision of merges with existing people: {ratio(people['merged_right'], people['merged'])}")
    print(f"Recall of existing people:                {ratio(people['existing_found'], people['existing'])}")
    for method, count in people["by_method"].items():
        print(f"   merged by {method}: {ratio(count['right'], count['total'])} right")
    print("Rows handled correctly, by kind of case:")
    for case, count in sorted(people["by_case"].items()):
        print(f"   {case:<22}{ratio(count['right'], count['total'])}")
    print(f"New people grouped exactly right: "
          f"{ratio(people['new_well_grouped'], people['new_people'])}, "
          f"{people['new_groups_proposed']} new groups proposed")
    print(f"   of those who bought more than once: "
          f"{ratio(people['repeat_well_grouped'], people['repeat'])}")

    kinds = Counter((e["kind"], e["case"]) for e in people["errors"])
    print(f"\nERRORS: {len(people['errors'])} rows")
    for (kind, case), count in kinds.most_common():
        print(f"   {count:>4}  {kind} [{case}]")
    shown = set()
    for error in people["errors"]:
        key = error["person"]["key"]
        if key in shown or len(shown) == 3:
            continue
        shown.add(key)
        person = error["person"]
        print(f"\nExample, row {error['row']}: {error['kind']}")
        print(f"   buyer:  {person['names']} {person['emails']} {person['phones']}")
        print(f"   truth:  {error['truth']}   got: {error['got']} (by {person['method']})")
        print(f"   reason: {person['reason']}")


def evaluate_flags(resolution, truth):
    """How useful is the list of possible duplicates that a human has to review?"""
    actual = {int(r["source_row_number"]) - 1: r["true_individual"] for r in truth}
    flagged = useful = 0
    for person in resolution["people"]:
        if person["individual_id"] or not person["possible_duplicate_of"]:
            continue
        flagged += 1
        useful += any(actual.get(row) in person["possible_duplicate_of"] for row in person["rows"])
    sent = sum(1 for p in resolution["people"] if p["confidence"] is not None)
    return {"flagged": flagged, "useful": useful, "sent_to_model": sent,
            "merged_by_model": sum(p["method"] == "model" for p in resolution["people"])}


def print_flags_report(flags):
    print("\nREVIEW LOAD")
    print(f"New buyers flagged as possible duplicates: {flags['flagged']}")
    print(f"   flags that point to the right person:   {ratio(flags['useful'], flags['flagged'])}")
    print(f"Buyers sent to the model: {flags['sent_to_model']}, "
          f"merged by it: {flags['merged_by_model']}")


def load_truth_rows(duplicates=False):
    wanted = "true" if duplicates else "false"
    with open(ROW_TRUTH, encoding="utf-8-sig", newline="") as f:
        return [r for r in csv.DictReader(f) if r["is_duplicate_row"] == wanted]


def print_duplicates_report():
    if not RUN_SUMMARY.exists():
        print("\nDUPLICATES: not measured. Run puente.run first.")
        return
    removed = json.loads(RUN_SUMMARY.read_text(encoding="utf-8"))["duplicate_row_numbers"]
    refs = {int(r["source_row_number"]): r["source_ticket_ref"]
            for r in load_truth_rows() + load_truth_rows(duplicates=True)}
    # Twin rows are identical, so it does not matter which copy was removed:
    # compare how many copies of each ticket were removed.
    got = Counter(refs[number] for number in removed)
    true = Counter(r["source_ticket_ref"] for r in load_truth_rows(duplicates=True))
    print("\nDUPLICATE ROWS")
    print(f"True duplicates removed: {ratio(sum((got & true).values()), sum(true.values()))}")
    print(f"Rows removed that were not duplicates: {sum((got - true).values())}")


def use_platform(name):
    """Point at the files of another test platform, e.g. ticketera_c."""
    global PROPOSAL, RESOLUTION, RUN_SUMMARY, MAPPING_TRUTH, ROW_TRUTH
    output, truth = ROOT / "output" / name, ROOT / "data" / "ground_truth" / name
    PROPOSAL, RESOLUTION = output / PROPOSAL.name, output / RESOLUTION.name
    RUN_SUMMARY = output / RUN_SUMMARY.name
    MAPPING_TRUTH, ROW_TRUTH = truth / MAPPING_TRUTH.name, truth / ROW_TRUTH.name


def main():
    if len(sys.argv) > 1:
        use_platform(sys.argv[1])
    if not PROPOSAL.exists():
        sys.exit(f"{PROPOSAL} not found. Run the mapping step first (puente.mapping).")
    proposal = json.loads(PROPOSAL.read_text(encoding="utf-8"))
    truth = json.loads(MAPPING_TRUTH.read_text(encoding="utf-8"))
    print_mapping_report(evaluate_mapping(proposal, truth))

    if not RESOLUTION.exists():
        sys.exit(f"\n{RESOLUTION} not found. Run puente.resolve to measure matching.")
    resolution = json.loads(RESOLUTION.read_text(encoding="utf-8"))
    rows = load_truth_rows()
    print_resolution_report(evaluate_events(resolution, rows), evaluate_people(resolution, rows))
    print_flags_report(evaluate_flags(resolution, rows))
    print_duplicates_report()


if __name__ == "__main__":
    main()

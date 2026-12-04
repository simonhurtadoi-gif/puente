"""
Run the whole pipeline: mapping, resolution, build, validation and report.

Nothing is built from a mapping that a human has not approved.

Run (from the project folder):
    $env:PYTHONPATH="src"; .\\.venv\\Scripts\\python.exe -m puente.run --approve-mapping
"""

import argparse
import csv
import json
import shutil
import sys
from pathlib import Path

from puente import build, keys, llm, mapping, records, report, resolve, validate, values
from puente.profile import DEFAULT_SOURCE, lines_above_header

ROOT = Path(__file__).resolve().parents[2]
OUTPUT = ROOT / "output"
TARGET = ROOT / "data" / "target"
SOURCE_SYSTEM = "ticketera_b"


def write_csv(path, rows, header=None):
    header = header or (list(rows[0]) if rows else [])
    with open(path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=header)
        writer.writeheader()
        writer.writerows(rows)


def open_events(resolution, warehouse):
    """Unresolved events that a human can settle, with their candidates."""
    names = {e["event_id"]: e["event_name"] for e in warehouse["events"]}
    return [{"decision_key": e["decision_key"], "event_date": e["event_date"],
             "source_names": e["source_names"], "rows": len(e["rows"]),
             "reason": e["reason"],
             "candidates": [{"event_id": i, "event_name": names[i]} for i in e["candidates"]]}
            for e in resolution["events"] if e["candidates"]]


def run_pipeline(source, approved_mapping, source_system=SOURCE_SYSTEM, output=OUTPUT,
                 client=None, event_decisions=None, source_records=None, use_model=True):
    """Build, validate and write everything. Returns the summary of the run."""
    if not approved_mapping["approved"]:
        raise ValueError("the mapping has not been approved")
    source, output = Path(source), Path(output)
    schema = keys.load_schema()
    warehouse = build.load_warehouse(schema, TARGET)
    if source_records is None:  # a recipe reads the file itself
        source_records = records.load_records(approved_mapping, source)
    calls_before = llm.calls
    resolution = resolve.resolve(source, client=client, mapping=approved_mapping,
                                 event_decisions=event_decisions, records=source_records,
                                 use_model=use_model)
    model_calls = llm.calls - calls_before
    built = build.build(schema, source_records, resolution, warehouse, source_system)
    checks = validate.validate(schema, source_records, built, warehouse)
    text = report.write_report(source_records, built, approved_mapping, checks,
                               warehouse, source.name, model_calls, lines_above_header(source))
    result = report.summary(source_records, built, approved_mapping, checks)
    result["ready_to_load"] = result["checks_passed"] == result["checks_total"]
    result["open_events"] = open_events(resolution, warehouse)
    result["model_calls"] = model_calls

    output.mkdir(parents=True, exist_ok=True)
    load_folder = output / "load"
    shutil.rmtree(load_folder, ignore_errors=True)  # never leave files from an earlier run
    (output / "resolution.json").write_text(
        json.dumps(resolution, ensure_ascii=False, indent=2), encoding="utf-8")
    (output / "report.md").write_text(text, encoding="utf-8")
    (output / "run_summary.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    held = [{"source_row": r["row"] + 1, "reason": built["held"][r["row"]], **r["raw"]}
            for r in source_records if r["row"] in built["held"]]
    columns = dict.fromkeys(key for r in source_records for key in r["raw"])
    header = ["source_row", "reason", *columns] if source_records else None
    write_csv(output / "unresolved_rows.csv", held, header)
    write_csv(output / "possible_duplicates.csv", report.review_list(built),
              ["new_individual_id", "name", "possible_duplicate_of", "decided_by", "reason"])
    write_csv(output / "channel_review.csv", built["channel_conflicts"],
              ["order_id", "source_order_ref", "channels_in_rows", "chosen_channel", "rule"])
    write_csv(output / "namesakes.csv", report.namesake_list(built),
              ["new_individual_id", "name", "same_name_as"])
    write_csv(output / "contact_changes.csv", report.contact_changes(built, warehouse),
              ["individual_id", "new_emails", "new_phones"])

    if result["ready_to_load"]:
        load_folder.mkdir()
        for step, name in enumerate(built["load_order"], start=1):
            write_csv(load_folder / f"{step}_{name}.csv", built["new_rows"][name],
                      list(schema["objects"][name]["fields"]))
        write_csv(load_folder / "crosswalk.csv", built["crosswalk"])
    return result


def print_unreadable(proposal, source):
    found = records.unreadable_values({**proposal, "approved": False}, source)
    print("\nValues the code cannot read with this mapping:" if found
          else "\nThe code can read every filled value of the mapped fields.")
    for f in found:
        examples = ", ".join(repr(e) for e in f["examples"])
        print(f"   {f['column']} -> {f['field']}: {f['unreadable']} of {f['filled']}, "
              f"e.g. {examples}")


def main():
    parser = argparse.ArgumentParser(description="Run the Puente pipeline.")
    parser.add_argument("--source", default=DEFAULT_SOURCE, type=Path)
    parser.add_argument("--approve-mapping", action="store_true",
                        help="I have reviewed output/mapping_proposal.json and approve it")
    parser.add_argument("--source-system", default=SOURCE_SYSTEM)
    parser.add_argument("--output", default=OUTPUT, type=Path)
    parser.add_argument("--event-decisions", type=Path,
                        help="JSON file: {decision_key: event_id or 'new'}")
    args = parser.parse_args()

    mapping_file = args.output / records.MAPPING_FILE.name
    proposal = records.load_mapping(mapping_file) if mapping_file.exists() else None
    if proposal is None:
        proposal = mapping.propose_mapping(args.source)
    if "value_translations" not in proposal and proposal["source_file"] == args.source.name:
        proposal = values.add_to(proposal, args.source)
    args.output.mkdir(parents=True, exist_ok=True)
    mapping_file.write_text(json.dumps(proposal, ensure_ascii=False, indent=2), encoding="utf-8")
    if proposal["source_file"] != args.source.name:
        sys.exit(f"The mapping was made for {proposal['source_file']}. Run puente.mapping "
                 f"on {args.source.name} first.")
    if args.approve_mapping:
        proposal["approved"] = True  # holds for this run only
    if not proposal["approved"]:
        mapping.print_proposal(proposal)
        for line in lines_above_header(args.source):
            print(f"Skipped, above the header: {line!r}")
        print_unreadable(proposal, args.source)
        sys.exit("\nNothing was built. Review the mapping above, then run again with "
                 "--approve-mapping.")

    decisions = (json.loads(args.event_decisions.read_text(encoding="utf-8"))
                 if args.event_decisions else None)
    result = run_pipeline(args.source, proposal, args.source_system, args.output,
                          event_decisions=decisions)
    print((args.output / "report.md").read_text(encoding="utf-8").split("## Worth a human look")[0])
    print(f"Checks passed: {result['checks_passed']} of {result['checks_total']}")
    for event in result["open_events"]:
        ids = ", ".join(c["event_id"] for c in event["candidates"])
        print(f"Open event ({event['rows']} rows): {event['decision_key']!r}  candidates: {ids}")
    print(f"Full report: {args.output / 'report.md'}")
    if not result["ready_to_load"]:
        sys.exit("Validation failed: no load files were written.")
    print(f"Load files: {args.output / 'load'}")


if __name__ == "__main__":
    main()

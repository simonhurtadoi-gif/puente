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

from puente import build, keys, mapping, records, report, resolve, validate
from puente.profile import DEFAULT_SOURCE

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


def run_pipeline(source, approved_mapping, source_system=SOURCE_SYSTEM, output=OUTPUT, client=None):
    """Build, validate and write everything. Returns the summary of the run."""
    if not approved_mapping["approved"]:
        raise ValueError("the mapping has not been approved")
    source, output = Path(source), Path(output)
    schema = keys.load_schema()
    warehouse = build.load_warehouse(schema, TARGET)
    source_records = records.load_records(approved_mapping, source)
    resolution = resolve.resolve(source, client=client, mapping=approved_mapping)
    built = build.build(schema, source_records, resolution, warehouse, source_system)
    checks = validate.validate(schema, source_records, built, warehouse)
    text = report.write_report(source_records, built, approved_mapping, checks,
                               warehouse, source.name)
    result = report.summary(source_records, built, approved_mapping, checks)
    result["ready_to_load"] = result["checks_passed"] == result["checks_total"]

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
    header = ["source_row", "reason", *source_records[0]["raw"]] if source_records else None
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


def main():
    parser = argparse.ArgumentParser(description="Run the Puente pipeline.")
    parser.add_argument("--source", default=DEFAULT_SOURCE, type=Path)
    parser.add_argument("--approve-mapping", action="store_true",
                        help="I have reviewed output/mapping_proposal.json and approve it")
    args = parser.parse_args()

    if not records.MAPPING_FILE.exists():
        proposal = mapping.propose_mapping(args.source)
        OUTPUT.mkdir(exist_ok=True)
        records.MAPPING_FILE.write_text(
            json.dumps(proposal, ensure_ascii=False, indent=2), encoding="utf-8")
    proposal = records.load_mapping()
    if proposal["source_file"] != args.source.name:
        sys.exit(f"The mapping was made for {proposal['source_file']}. Run puente.mapping "
                 f"on {args.source.name} first.")
    if args.approve_mapping:
        proposal["approved"] = True  # holds for this run only
    if not proposal["approved"]:
        mapping.print_proposal(proposal)
        sys.exit("\nNothing was built. Review the mapping above, then run again with "
                 "--approve-mapping.")

    result = run_pipeline(args.source, proposal)
    print((OUTPUT / "report.md").read_text(encoding="utf-8").split("## Worth a human look")[0])
    print(f"Checks passed: {result['checks_passed']} of {result['checks_total']}")
    print(f"Full report: {OUTPUT / 'report.md'}")
    if not result["ready_to_load"]:
        sys.exit("Validation failed: no load files were written.")
    print(f"Load files: {OUTPUT / 'load'}")


if __name__ == "__main__":
    main()

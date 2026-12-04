"""
Connectors from the command line.

Run (from the project folder, with $env:PYTHONPATH="src"):
    python -m puente.connect compile data/source/ticketera_b_export.csv --source-system ticketera_b
    python -m puente.connect approve ticketera_b --by "Your name"
    python -m puente.connect run data/source/ticketera_b_export.csv
    python -m puente.connect patch data/source/ticketera_b_export_v2.csv
    python -m puente.connect approve-patch ticketera_b --by "Your name" --constant orders.channel=web
    python -m puente.connect list

compile and patch ask the model and save nothing but a draft. run never calls a model.
"""

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

from puente import drift, patch, recipe, run
from puente.profile import read_rows

ROOT = Path(__file__).resolve().parents[2]
DRAFTS = ROOT / "output" / "drafts"


def run_recipe(connector, source, output, event_decisions=None, dry_run=False):
    """Load a file with a recipe. Code only: no model call."""
    approved = recipe.as_mapping(connector)
    approved["drift"] = [f["detail"] for f in drift.compare(connector, source)["findings"]]
    if dry_run:
        approved.update(approved=True, dry_run=True)  # builds into a trial folder only
    return run.run_pipeline(
        source, approved, connector["source_system"], output,
        event_decisions=event_decisions,
        source_records=recipe.load_records(connector, source), use_model=False)


def print_recipe(connector):
    meta = connector["meta"]
    print(f"{connector['source_system']} v{meta['version']} (from {meta['source_file']}, "
          f"approved by {meta['approved_by'] or 'NOBODY YET'})")
    for column in connector["columns"]:
        if not column["targets"]:
            print(f"  {column['source_column']}: not loaded, {column['unmapped']}")
        for field, chain in column["targets"].items():
            steps = " > ".join(
                step["name"] + "".join(f" {k}={v}" for k, v in step.items() if k != "name")
                for step in chain)
            print(f"  {column['source_column']} -> {field}  [{column['confidence']:.2f}] {steps}")
    print("Value maps:")
    for field, words in connector["value_maps"].items():
        print(f"  {field}: " + ", ".join(f"{w} -> {v}" for w, v in words.items()))
    for field, value in connector.get("constants", {}).items():
        print(f"Constant: {field} = {value}")
    print("Conventions: " + ", ".join(f"{k}={v}" for k, v in connector["conventions"].items()))


def print_result(result, output):
    print(f"Rows {result['source_rows']}: {result['created']['tickets']} tickets, "
          f"{result['duplicate_rows_removed']} duplicates, "
          f"{result['rows_held_back']} held back")
    held = read_rows(Path(output) / "unresolved_rows.csv")[1]
    for reason, count in Counter(row["reason"] for row in held).most_common(8):
        print(f"  {count:>5}  {reason}")
    print(f"Checks passed: {result['checks_passed']} of {result['checks_total']}")
    print(f"Model calls during the run: {result['model_calls']}")
    print(f"Report: {Path(output) / 'report.md'}")


def compile_command(args):
    draft = recipe.compile_recipe(args.file, args.source_system)
    path = DRAFTS / f"{args.source_system}.json"
    recipe.write(draft, path)
    print_recipe(draft)
    trial = DRAFTS / f"{args.source_system}_dry_run"
    print("\nDry run on this file (nothing is approved):")
    print_result(run_recipe(draft, args.file, trial, dry_run=True), trial)
    print(f"\nDraft saved to {path}\nAfter reviewing it:\n"
          f'  python -m puente.connect approve {args.source_system} --by "Your name"')


def approve_command(args):
    path = DRAFTS / f"{args.source_system}.json"
    if not path.exists():
        sys.exit(f"No draft at {path}. Compile first.")
    saved = recipe.approve(recipe.read(path), args.by)
    print(f"Approved: {saved['source_system']} v{saved['meta']['version']}")


def find_recipe(source):
    """The recipe this file belongs or comes close to, and how they differ."""
    found = drift.find(source)
    if found is None:
        sys.exit("No saved recipe fits or resembles this file. Compile one first.")
    return found


def print_comparison(connector, comparison):
    print(f"This looks like {connector['source_system']}, "
          f"version {connector['meta']['version']}.")
    if comparison["findings"]:
        print(f"Format differences, overall: {comparison['risk']}")
        for f in comparison["findings"]:
            print(f"  [{f['risk']}] {f['detail']}")


def patch_command(args):
    connector, comparison = find_recipe(args.file)
    print_comparison(connector, comparison)
    if not comparison["findings"]:
        sys.exit("Nothing to patch.")
    proposed = patch.propose(connector, args.file)
    path = DRAFTS / f"{connector['source_system']}.patch.json"
    recipe.write(proposed, path)
    print("\nProposed changes to the recipe:")
    for change in proposed["changes"]:
        print(f"  - {patch.describe(change)}")
    draft = patch.apply(connector, proposed, args.file)
    trial = DRAFTS / f"{connector['source_system']}_dry_run"
    print("\nDry run with the proposal (nothing is approved):")
    print_result(run_recipe(draft, args.file, trial, dry_run=True), trial)
    print(f"\nPatch saved to {path}\nAfter reviewing it:\n  python -m puente.connect "
          f'approve-patch {connector["source_system"]} --by "Your name"\n'
          '  add --value "field:word=target" or --constant field=value to decide yourself')


def pairs(items, what):
    found = {}
    for item in items or []:
        key, separator, value = item.rpartition("=")
        if not separator or not key:
            sys.exit(f"{what} must look like name=value, got {item!r}")
        found[key] = value
    return found


def approve_patch_command(args):
    path = DRAFTS / f"{args.source_system}.patch.json"
    if not path.exists():
        sys.exit(f"No patch at {path}. Run patch first.")
    proposed = recipe.read(path)
    connector = recipe.read(recipe.RECIPES / f"{args.source_system}.json")
    choices = {tuple(key.split(":", 1)): value
               for key, value in pairs(args.value, "--value").items()}
    draft = patch.apply(connector, proposed, proposed["file"], choices,
                        pairs(args.constant, "--constant"))
    saved = recipe.approve(draft, args.by)
    path.unlink()
    print(f"Approved: {saved['source_system']} v{saved['meta']['version']}")


def run_command(args):
    connector, comparison = find_recipe(args.file)
    print_comparison(connector, comparison)
    if comparison["risk"] != "compatible":
        sys.exit("Nothing was built. Propose a patch:\n"
                 f"  python -m puente.connect patch {args.file}")
    output = args.output or ROOT / "output" / "runs" / connector["source_system"]
    decisions = (json.loads(args.event_decisions.read_text(encoding="utf-8"))
                 if args.event_decisions else None)
    result = run_recipe(connector, args.file, output, decisions)
    print_result(result, output)
    for event in result["open_events"]:
        ids = ", ".join(c["event_id"] for c in event["candidates"])
        print(f"Open event ({event['rows']} rows): {event['decision_key']!r}  candidates: {ids}")


def list_command(args):
    found = recipe.saved()
    if not found:
        print("No recipes yet.")
    for connector in found:
        print_recipe(connector)
        print()


def main():
    parser = argparse.ArgumentParser(description="Compile and run recipes.")
    commands = parser.add_subparsers(dest="command", required=True)
    compile_ = commands.add_parser("compile", help="draft a recipe for a new source")
    compile_.add_argument("file", type=Path)
    compile_.add_argument("--source-system", required=True)
    approve = commands.add_parser("approve", help="save a reviewed draft")
    approve.add_argument("source_system")
    approve.add_argument("--by", required=True, help="who approves it")
    run_ = commands.add_parser("run", help="load a file of a known platform")
    run_.add_argument("file", type=Path)
    run_.add_argument("--output", type=Path)
    run_.add_argument("--event-decisions", type=Path)
    patch_ = commands.add_parser("patch", help="propose changes for a changed format")
    patch_.add_argument("file", type=Path)
    approve_patch = commands.add_parser("approve-patch", help="save a reviewed patch")
    approve_patch.add_argument("source_system")
    approve_patch.add_argument("--by", required=True, help="who approves it")
    approve_patch.add_argument("--value", action="append", help="field:word=target")
    approve_patch.add_argument("--constant", action="append", help="field=value")
    commands.add_parser("list", help="show the saved recipes")
    args = parser.parse_args()
    {"compile": compile_command, "approve": approve_command, "run": run_command,
     "patch": patch_command, "approve-patch": approve_patch_command,
     "list": list_command}[args.command](args)


if __name__ == "__main__":
    main()

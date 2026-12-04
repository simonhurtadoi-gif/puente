"""
Measure schema discovery against the hand-written schema/target_schema.json, on the
warehouse and on its harder copy, then run the pipeline with the discovered schema.

The discovered schema is used from a temporary folder; nothing is approved for you.

Run:  python eval/discovery.py            (uses cached model answers)
      python eval/discovery.py --fresh    (asks the model again; costs a few cents)
"""

import csv
import json
import os
import sys
import tempfile
from pathlib import Path

import evaluate as ev
from recipes import log_lines, model_use

from puente import connect, discover, keys, llm, mapping, recipe, run, values

ROOT = Path(__file__).resolve().parent.parent
HAND = ROOT / "schema" / "target_schema.json"
SOURCES = ROOT / "data" / "source"
TRUTH = ROOT / "data" / "ground_truth"
PLATFORMS = {"ticketera_b": TRUTH, "ticketera_c": TRUTH / "ticketera_c"}


def relations(schema):
    return {(f"{name}.{field}", target) for name, obj in schema["objects"].items()
            for field, target in obj["foreign_keys"].items()}


def compare(draft, hand):
    found, objects = draft["schema"]["objects"], hand["objects"]
    for label, key in (("primary keys", "primary_key"), ("ID formats", "id_format")):
        right = sum(found.get(n, {}).get(key) == o[key] for n, o in objects.items())
        print(f"  {label} right: {right} of {len(objects)}")
    true, proposed = relations(hand), relations(draft["schema"])
    candidates = {(i["from"], i["to"]) for i in draft["facts"]["inclusions"]}
    false_candidates = candidates - true
    print(f"  relationships: precision {ev.ratio(len(true & proposed), len(proposed))}, "
          f"recall {ev.ratio(len(true & proposed), len(true))}")
    print(f"  overlaps in the data: {len(candidates)}, of which false: "
          f"{len(false_candidates)}, rejected: {len(false_candidates - proposed)}")
    for name, obj in objects.items():
        wanted = {f: set(v) for f, v in obj.get("allowed_values", {}).items()}
        got = {f: set(v) for f, v in found[name].get("allowed_values", {}).items()}
        for field in sorted(wanted.keys() | got.keys()):
            verdict = ("same" if wanted.get(field) == got.get(field)
                       else "extra" if field not in wanted else "DIFFERENT")
            print(f"  closed category {name}.{field}: {verdict}")
    levels = [[set(level) for level in keys.load_levels(s)] for s in (draft["schema"], hand)]
    print(f"  load order levels equal: {levels[0] == levels[1]}")


def without_names(folder, work, hand):
    """
    Copy a warehouse with tables called t1.. and columns c01.., so that only the values
    can be read. Return (the copy, the hand-written schema in the new names).
    """
    copy = work / f"{folder.name}_unnamed"
    copy.mkdir()
    new_name, number = {}, 0
    for index, path in enumerate(sorted(folder.glob("*.csv")), start=1):
        with open(path, encoding="utf-8-sig", newline="") as f:
            header, *rows = list(csv.reader(f))
        columns = []
        for column in header:
            number += 1
            new_name[(path.stem, column)] = f"c{number:02d}"
            columns.append(f"c{number:02d}")
        new_name[path.stem] = f"t{index}"
        with open(copy / f"t{index}.csv", "w", encoding="utf-8", newline="") as f:
            csv.writer(f).writerows([columns, *rows])

    def reference(text):
        table, column = text.split(".")
        return f"{new_name[table]}.{new_name[(table, column)]}"

    objects = {}
    for name, obj in hand["objects"].items():
        objects[new_name[name]] = {
            "primary_key": new_name[(name, obj["primary_key"])],
            "id_format": obj["id_format"],
            "fields": {new_name[(name, f)]: d for f, d in obj["fields"].items()},
            "foreign_keys": {new_name[(name, f)]: reference(r)
                             for f, r in obj["foreign_keys"].items()},
            "allowed_values": {new_name[(name, f)]: v
                               for f, v in obj.get("allowed_values", {}).items()}}
    return copy, {"objects": objects}


def load_files(folder):
    """{object: rows} of the load files, whatever their step number."""
    found = {}
    for path in sorted((folder / "load").glob("*.csv")):
        with open(path, encoding="utf-8", newline="") as f:
            found[path.stem.split("_", 1)[-1] if path.stem[0].isdigit() else path.stem] = \
                list(csv.DictReader(f))
    return found


def measure_pipeline(schema_file, work):
    for name, truth_folder in PLATFORMS.items():
        source = SOURCES / f"{name}_export.csv"
        print(f"\n== {name} with the discovered schema")
        os.environ.pop("PUENTE_SCHEMA", None)
        connector = recipe.compile_recipe(source, name)  # made with the hand-written one
        connect.run_recipe(connector, source, work / f"{name}_hand", dry_run=True)

        os.environ["PUENTE_SCHEMA"] = str(schema_file)
        summary = connect.run_recipe(connector, source, work / f"{name}_found", dry_run=True)
        same = load_files(work / f"{name}_hand") == load_files(work / f"{name}_found")
        print(f"  same recipe: {summary['created']['tickets']} tickets, "
              f"load files identical: {same}")

        before = len(log_lines())
        proposal = values.add_to(mapping.propose_mapping(source), source)
        print(f"  new mapping, model: {model_use(log_lines()[before:])}")
        truth = json.loads((truth_folder / "column_mapping_truth.json").read_text("utf-8"))
        mapped = ev.evaluate_mapping(proposal, truth)
        print(f"  columns exactly right: {mapped['correct']} of {mapped['total']}")
        for c in mapped["columns"]:
            if c["verdict"] != "correct":
                print(f"    {c['verdict']}: {c['column']} -> {ev.describe(c['proposed'])}")
        result = run.run_pipeline(source, {**proposal, "approved": True}, name,
                                  work / f"{name}_mapped")
        print(f"  mapping pipeline: {result['created']['tickets']} tickets, "
              f"{result['rows_held_back']} held back, checks "
              f"{result['checks_passed']} of {result['checks_total']}")
        os.environ.pop("PUENTE_SCHEMA")


def main():
    hand = keys.load_schema(HAND)
    with tempfile.TemporaryDirectory() as temporary:
        work = Path(temporary)
        cache = llm.CACHE_DIR
        if "--fresh" in sys.argv:
            llm.CACHE_DIR = work / "empty_cache"
        drafts = {}
        for folder in ("target", "target_hard"):
            print(f"\n=== discovering data/{folder}")
            before = len(log_lines())
            drafts[folder] = discover.discover(ROOT / "data" / folder)
            print(f"  model: {model_use(log_lines()[before:])}")
            compare(drafts[folder], hand)
        print("\n=== discovering data/target_hard without table and column names")
        copy, renamed = without_names(ROOT / "data" / "target_hard", work, hand)
        before = len(log_lines())
        try:
            unnamed = discover.discover(copy)
        except ValueError as error:
            print(f"  FAILED: {error}")
        else:
            print(f"  model: {model_use(log_lines()[before:])}")
            compare(unnamed, renamed)
            wrong = relations(unnamed["schema"]) ^ relations(renamed)
            if wrong:
                print(f"  relationships missing or invented: {sorted(wrong)}")
        llm.CACHE_DIR = cache
        schema_file = work / "discovered.json"
        discover.save(drafts["target"]["schema"], schema_file)
        measure_pipeline(schema_file, work)


if __name__ == "__main__":
    main()

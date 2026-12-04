"""
Measure drift detection and patching on platform B, version 2.

The recipe and the patch are approved by this script in a temporary folder, only to
measure them. The two human decisions it simulates are printed.

Run:  python eval/drift_eval.py            (uses cached model answers)
      python eval/drift_eval.py --fresh    (asks the model again; costs a few cents)
"""

import json
import sys
import tempfile
from pathlib import Path

import evaluate as ev
from recipes import log_lines, measure_results, model_use

from puente import connect, drift, llm, patch, recipe

ROOT = Path(__file__).resolve().parent.parent
SOURCES = ROOT / "data" / "source"
TRUTH = ROOT / "data" / "ground_truth" / "drift_truth.json"


def score(found, truth):
    reported = {(f["kind"], f["column"]): f for f in found}
    right = 0
    for change in truth["changes"]:
        f = reported.pop((change["kind"], change["column"]), None)
        same = f is not None and all(f.get(k) == v for k, v in change.items())
        right += same
        print(f"  {'ok  ' if same else 'MISS'} {change['kind']:<15} {change['column']:<20} "
              f"expected {change['risk']}, got {f['risk'] if f else 'not detected'}")
    print(f"Planted changes detected and graded right: {right} of {len(truth['changes'])}")
    print(f"Findings that were not planted: {len(reported)}")


def main():
    truth = json.loads(TRUTH.read_text(encoding="utf-8"))
    new_file = SOURCES / truth["file"]
    with tempfile.TemporaryDirectory() as temporary:
        work = Path(temporary)
        folder = work / "recipes"
        old = recipe.approve(recipe.compile_recipe(SOURCES / "ticketera_b_export.csv",
                                                   truth["recipe_of"]),
                             "evaluation script, not a person", folder)
        if "--fresh" in sys.argv:  # only the patch is asked again
            llm.CACHE_DIR = work / "empty_cache"

        connector, comparison = drift.closest(new_file, folder)
        print(f"Recognised as {connector['source_system']}, overall {comparison['risk']} "
              f"(expected {truth['overall_risk']})")
        score(comparison["findings"], truth)

        before = len(log_lines())
        proposed = patch.propose(connector, new_file)
        print(f"\nPatch, model: {model_use(log_lines()[before:])}")
        for change in proposed["changes"]:
            print(f"  - {patch.describe(change)}")

        scenarios = [
            ("the constant channel = web", {}, {"orders.channel": "web"}),
            ("channel = web and 'Último minuto' = general",
             {("tickets.ticket_type", "Último minuto"): "general"}, {"orders.channel": "web"}),
        ]
        ev.ROW_TRUTH = ROOT / "data" / "ground_truth" / "row_truth.csv"  # same rows as B
        for label, choices, constants in scenarios:
            drafted = patch.apply(connector, proposed, new_file, choices, constants)
            approved = recipe.approve(drafted, "evaluation script, not a person",
                                      work / label.replace(" ", "_").replace("'", ""))
            before = len(log_lines())
            output = work / "run"
            summary = connect.run_recipe(approved, new_file, output)
            print(f"\nAfter the patch, deciding {label}:")
            print(f"  model: {model_use(log_lines()[before:])}")
            measure_results(output, summary)


if __name__ == "__main__":
    main()

"""
Measure recipes: what the first load of a platform costs, what later loads cost, and
whether the results match the correct answers.

The drafts are approved by this script in a temporary folder, only to measure them.
Nothing is written to recipes/.

Run:  python eval/recipes.py            (uses cached model answers)
      python eval/recipes.py --fresh    (asks the model again; costs a few cents)
"""

import json
import sys
import tempfile
import time
from pathlib import Path

import evaluate as ev

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from puente import connect, llm, recipe  # noqa: E402

# Dollars per million tokens (input, output), list prices in December 2026.
PRICES = {"claude-opus-5-5": (4.0, 20.0), "claude-haiku-5-5": (0.10, 0.50)}

TRUTH = ROOT / "data" / "ground_truth"
PLATFORMS = {"ticketera_b": TRUTH, "ticketera_c": TRUTH / "ticketera_c"}


def log_lines():
    if not llm.LOG_FILE.exists():
        return []
    return llm.LOG_FILE.read_text(encoding="utf-8").splitlines()


def model_use(new_lines):
    """Real requests among log lines: count, tokens, seconds and dollars."""
    requests = [e for e in map(json.loads, new_lines) if "input_tokens" in e]
    dollars = sum(e["input_tokens"] * PRICES[e["served_by"]][0]
                  + e["output_tokens"] * PRICES[e["served_by"]][1]
                  for e in requests) / 1_000_000
    return (f"{len(requests)} requests, "
            f"{sum(e['input_tokens'] for e in requests)} input and "
            f"{sum(e['output_tokens'] for e in requests)} output tokens, "
            f"{sum(e.get('seconds', 0) for e in requests):.0f} s waiting, "
            f"about ${dollars:.3f}")


def measure_results(output, summary):
    ev.RUN_SUMMARY = output / "run_summary.json"
    resolution = json.loads((output / "resolution.json").read_text(encoding="utf-8"))
    rows = ev.load_truth_rows()
    events, people = ev.evaluate_events(resolution, rows), ev.evaluate_people(resolution, rows)
    print(f"  tickets {summary['created']['tickets']}, held back {summary['rows_held_back']}, "
          f"checks {summary['checks_passed']} of {summary['checks_total']}, "
          f"model calls {summary['model_calls']}")
    print(f"  rows with the right event: {ev.ratio(events['rows_right'], events['rows'])}")
    print(f"  new events: {events['new_found']} of {events['new_true']} "
          f"({events['new_proposed']} proposed)")
    print(f"  merges with existing people: "
          f"{ev.ratio(people['merged_right'], people['merged'])}")
    print(f"  existing people found: "
          f"{ev.ratio(people['existing_found'], people['existing'])}")
    print(f"  new people grouped exactly right: "
          f"{ev.ratio(people['new_well_grouped'], people['new_people'])}")
    ev.print_duplicates_report()


def measure(name, truth_folder, work):
    source = ROOT / "data" / "source" / f"{name}_export.csv"
    ev.ROW_TRUTH = truth_folder / "row_truth.csv"
    print(f"\n=== {name}")

    before, started = len(log_lines()), time.monotonic()
    draft = recipe.compile_recipe(source, name)
    print(f"First load, compiling: {time.monotonic() - started:.1f} s")
    print(f"  model: {model_use(log_lines()[before:])}")
    truth = json.loads((truth_folder / "column_mapping_truth.json").read_text(encoding="utf-8"))
    mapped = ev.evaluate_mapping({"mappings": [
        {"source_column": c["source_column"], "target_fields": list(c["targets"]),
         "confidence": c["confidence"], "reason": c["reason"]}
        for c in draft["columns"]]}, truth)
    print(f"  columns exactly right: {mapped['correct']} of {mapped['total']}")
    print("  value maps: " + json.dumps(draft["value_maps"], ensure_ascii=False))

    folder = work / "recipes"
    recipe.approve(draft, "evaluation script, not a person", folder)
    before, started = len(log_lines()), time.monotonic()
    found = recipe.recognise(source, folder)
    output = work / name
    summary = connect.run_recipe(found, source, output)
    print(f"Later loads, running the recipe: {time.monotonic() - started:.1f} s, "
          f"recognised as {found['source_system']}")
    print(f"  model: {model_use(log_lines()[before:])}")
    measure_results(output, summary)

    if summary["open_events"]:  # as a person would: each day is the only candidate
        decisions = {e["decision_key"]: e["candidates"][0]["event_id"]
                     for e in summary["open_events"]}
        print(f"With {len(decisions)} human event decisions:")
        measure_results(output, connect.run_recipe(found, source, output, decisions))


def main():
    with tempfile.TemporaryDirectory() as temporary:
        work = Path(temporary)
        if "--fresh" in sys.argv:
            llm.CACHE_DIR = work / "empty_cache"
        for name, truth_folder in PLATFORMS.items():
            measure(name, truth_folder, work)


if __name__ == "__main__":
    main()

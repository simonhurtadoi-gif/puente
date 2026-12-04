"""
Measure ticketera_e after the fixes, with the same metrics as ticketera_d.
By default: the run after the reading fix only, where a person unmapped the purchase
time column because that code could not load two columns into the purchase date.
Pass an output folder to measure a later run.

Run (from the project folder, with $env:PYTHONPATH="src"):
    python eval/compare_ticketera_e_after.py
    python eval/compare_ticketera_e_after.py output/ticketera_e/after_dates
"""

from pathlib import Path

import compare_ticketera_d as compare

FIXED = compare.ROOT / "output" / "ticketera_e" / "after_fixes"

compare.TRUTH = compare.ROOT / "data" / "ground_truth" / "ticketera_e"
ARGUMENTS = compare.sys.argv[1:]
compare.OUTPUT = Path(ARGUMENTS[0]).resolve() if ARGUMENTS else FIXED / "without_time"
compare.SOURCE = compare.ROOT / "data" / "source" / "ticketera_e_export.csv"
compare.PROPOSAL = compare.OUTPUT / "mapping_proposal.json"
compare.REMOVED_RECORD = None

if __name__ == "__main__":
    compare.sys.argv = compare.sys.argv[:1]
    compare.main()

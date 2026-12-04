"""
Measure ticketera_e after the file-reading fix, with the same metrics as ticketera_d.
The run measured is the one where a person unmapped the purchase time column, because
the code cannot load two columns into the purchase date.

Run (from the project folder, with $env:PYTHONPATH="src"):
    python eval/compare_ticketera_e_after.py
"""

import compare_ticketera_d as compare

FIXED = compare.ROOT / "output" / "ticketera_e" / "after_fixes"

compare.TRUTH = compare.ROOT / "data" / "ground_truth" / "ticketera_e"
compare.OUTPUT = FIXED / "without_time"
compare.SOURCE = compare.ROOT / "data" / "source" / "ticketera_e_export.csv"
compare.PROPOSAL = FIXED / "without_time" / "mapping_proposal.json"
compare.REMOVED_RECORD = None

if __name__ == "__main__":
    compare.sys.argv = compare.sys.argv[:1]
    compare.main()

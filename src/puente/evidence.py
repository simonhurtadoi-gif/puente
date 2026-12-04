"""
Gather facts about the tables of a warehouse. Code only: nothing is interpreted here.

For every column: uniqueness, empty values, type, ID format and examples. For every
pair of columns in different tables: how many of the values of one appear in the
other (an inclusion dependency).

Run (from the project folder):
    $env:PYTHONPATH="src"; .\\.venv\\Scripts\\python.exe -m puente.evidence
"""

import json
import re
import sys
from collections import Counter
from pathlib import Path

from puente.profile import guess_type, pick_examples, read_rows

ROOT = Path(__file__).resolve().parents[2]
WAREHOUSE = ROOT / "data" / "target"

MAX_LISTED_VALUES = 12   # a column with this few distinct values is listed in full
MIN_INCLUSION = 0.8      # share of values found elsewhere for a pair to be reported
N_EXAMPLES = 3


def read_tables(folder):
    """{table name: (header, rows)} for every CSV in a folder."""
    paths = sorted(Path(folder).glob("*.csv"))
    if not paths:
        raise FileNotFoundError(f"no CSV tables in {folder}")
    return {path.stem: read_rows(path) for path in paths}


def id_format(values):
    """'IND-000123' style: return 'IND-{:06d}' if every value follows one such format."""
    parts = [re.fullmatch(r"([A-Za-z][A-Za-z_-]*?)(0\d+|\d+)", v) for v in values]
    if not values or not all(parts):
        return None
    prefixes, widths = {p[1] for p in parts}, {len(p[2]) for p in parts}
    if len(prefixes) != 1 or len(widths) != 1:
        return None
    return f"{prefixes.pop()}{{:0{widths.pop()}d}}"


def describe_column(name, values):
    filled = [v for v in values if v.strip()]
    counts = Counter(filled)
    column = {
        "column": name,
        "type": guess_type(filled),
        "empty": len(values) - len(filled),
        "distinct": len(counts),
        "unique": bool(values) and len(filled) == len(values) == len(counts),
        "examples": pick_examples(filled, guess_type(filled))[:N_EXAMPLES],
    }
    pattern = id_format(filled)
    if pattern:
        column["id_format"] = pattern
    if 0 < len(counts) <= MAX_LISTED_VALUES:
        column["values"] = dict(counts.most_common())
    return column


def inclusions(columns):
    """
    columns: {(table, column): list of non-empty values}.
    Report each pair in different tables where most values of one appear in the other.
    """
    sets = {key: set(values) for key, values in columns.items() if values}
    unique = {key: len(sets[key]) == len(columns[key]) for key in sets}
    found = []
    for a, here in sets.items():
        for b, there in sets.items():
            if a[0] == b[0]:
                continue
            share = len(here & there) / len(here)
            if share >= MIN_INCLUSION:
                left = "one" if unique[a] else "many"
                right = "one" if unique[b] else "many"
                found.append({"from": ".".join(a), "to": ".".join(b),
                              "share_of_values_found": round(share, 3),
                              "cardinality": f"{left} to {right}"})
    return found


def gather(folder=WAREHOUSE):
    tables, columns = [], {}
    for name, (header, rows) in read_tables(folder).items():
        described = []
        for column in header:
            values = [row[column] or "" for row in rows]
            described.append(describe_column(column, values))
            columns[(name, column)] = [v.strip() for v in values if v.strip()]
        tables.append({"table": name, "rows": len(rows), "columns": described})
    return {"tables": tables, "inclusions": inclusions(columns)}


def main():
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else WAREHOUSE
    print(json.dumps(gather(folder), ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()

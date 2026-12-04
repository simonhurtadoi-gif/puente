"""
Describe each column of a source CSV: likely type, examples, empty rate and format patterns.

Types are guessed from the values, never from the column header.
Deterministic, standard library only.

Run:  python src/puente/profile.py [path/to/export.csv]
"""

import csv
import io
import json
import re
import sys
from collections import Counter
from itertools import islice
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SOURCE = ROOT / "data" / "source" / "ticketera_b_export.csv"
OUTPUT = ROOT / "output" / "source_profile.json"

N_EXAMPLES = 5
N_PATTERNS = 8
MAX_CATEGORY_VALUES = 30
TYPE_THRESHOLD = 0.9  # share of non-empty values that must match a type
DELIMITERS = ",;\t|"  # the first one wins a tie
SAMPLE_RECORDS = 50  # records read to find the delimiter and the header

DATE = r"(\d{4}-\d{2}-\d{2}|\d{1,2}[/.-]\d{1,2}[/.-]\d{4})"

# Checked in this order: the first type that matches enough values wins.
TYPE_RULES = [
    ("email", r"[^@\s]+@[^@\s]+\.[^@\s]+"),
    ("datetime", DATE + r"[ T]\d{1,2}:\d{2}(:\d{2})?"),
    ("date", DATE),
    ("price", r"(€\s*)?\d+([.,]\d{1,2})?\s*(€|EUR)|\d+[.,]\d{2}"),
    ("phone", r"\+?[\d\s().-]{9,}"),
    ("code", r"[A-Z]{1,4}-?\d{3,}"),
]

YES_NO = {"si", "sí", "no", "yes", "true", "false"}

# Extra keys that only a malformed row carries.
PROBLEM = "_problem"
ORIGINAL = "_original_line"


def decode(path):
    """Return (text, encoding): UTF-8 if the file decodes as such, otherwise Windows-1252."""
    data = Path(path).read_bytes()
    try:
        return data.decode("utf-8-sig"), "utf-8-sig"
    except UnicodeDecodeError:
        return data.decode("cp1252"), "cp1252"


def sample(text, delimiter):
    """The first records of the file, split on one candidate delimiter."""
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
    try:
        return list(islice(reader, SAMPLE_RECORDS))
    except csv.Error:  # the wrong delimiter can make quotes unreadable
        return []


def table_shape(records):
    """Return (share of records with the usual width, that width). One column is no table."""
    widths = Counter(len(r) for r in records if len(r) > 1)
    if not widths:
        return 0, 1
    width, count = widths.most_common(1)[0]
    return count / len(records), width


def find_header(records, width):
    """
    Position of the header record. Titles and notes above a table fill less than half
    of its width.
    """
    for position, record in enumerate(records):
        if sum(bool(cell.strip()) for cell in record) >= width / 2:
            return position
    return 0


def detect_layout(path):
    """
    Return (encoding, delimiter, records above the header) of a CSV file.

    The delimiter is the one that splits the first records into the most regular table,
    so a title above the header cannot decide it.
    """
    text, encoding = decode(path)
    delimiter = max(DELIMITERS, key=lambda d: table_shape(sample(text, d)))
    records = sample(text, delimiter)
    width = table_shape(records)[1]
    skipped = find_header(records, width) if width > 1 else 0
    return encoding, delimiter, skipped


def detect_dialect(path):
    """Return (encoding, delimiter) of a CSV file."""
    return detect_layout(path)[:2]


def lines_above_header(path):
    """The text found above the header. It is not data, but it must be shown."""
    _, delimiter, skipped = detect_layout(path)
    records = sample(decode(path)[0], delimiter)[:skipped]
    return [delimiter.join(r).strip() for r in records]


def set_aside(header, values, delimiter):
    """
    A row with the wrong number of fields cannot be read: its values may sit in the
    wrong columns. Its columns are left empty and the original text is kept.
    """
    return {**dict.fromkeys(header, ""),
            PROBLEM: f"wrong number of fields: {len(values)} for {len(header)} columns",
            ORIGINAL: delimiter.join(values)}


def read_rows(path):
    """Return the header and the rows of a CSV file. Malformed rows come back empty."""
    encoding, delimiter, skipped = detect_layout(path)
    with open(path, encoding=encoding, newline="") as f:
        reader = islice(csv.reader(f, delimiter=delimiter), skipped, None)
        header = next(reader, [])
        rows = [dict(zip(header, values)) if len(values) == len(header)
                else set_aside(header, values, delimiter)
                for values in reader if values]  # blank lines are skipped
    return header, rows


def guess_type(values):
    """Guess the type of a column from its non-empty values."""
    if not values:
        return "empty"
    cleaned = [v.strip() for v in values]
    needed = TYPE_THRESHOLD * len(cleaned)

    for type_name, regex in TYPE_RULES:
        if sum(bool(re.fullmatch(regex, v, re.IGNORECASE)) for v in cleaned) >= needed:
            return type_name

    distinct = {v.lower() for v in cleaned}
    if distinct <= YES_NO:
        return "yes/no"
    if len(distinct) <= MAX_CATEGORY_VALUES:
        return "category"
    if sum(" " in v and not re.search(r"\d", v) for v in cleaned) >= needed:
        return "name"
    return "text"


def shape(value, type_name):
    """Turn a value into its format pattern, e.g. '622-506-348' -> '999-999-999'."""
    prefix = ""
    if type_name == "phone":
        # Keep the Spanish country code visible instead of turning it into 9s.
        match = re.match(r"\+34|0034", value)
        if match:
            prefix, value = match.group(), value[match.end():]
    result = re.sub(r"\d", "9", value)
    if type_name == "email":
        result = re.sub(r"[^\W\d_]+", "a", result)
    return prefix + result


def date_order(values):
    """Tell whether dates are day-first or month-first, if the values prove it."""
    parts = [re.match(r"(\d{1,2})[/.-](\d{1,2})[/.-]\d{4}", v.strip()) for v in values]
    parts = [p for p in parts if p]
    if not parts:
        return None
    first_over_12 = any(int(p[1]) > 12 for p in parts)
    second_over_12 = any(int(p[2]) > 12 for p in parts)
    if first_over_12 and not second_over_12:
        return "day first (DD/MM/YYYY)"
    if second_over_12 and not first_over_12:
        return "month first (MM/DD/YYYY)"
    if first_over_12 and second_over_12:
        return "mixed: both orders appear"
    return "ambiguous: no value above 12"


def find_patterns(values, type_name):
    """Return the most common formats (or values, for categories) with their counts."""
    if type_name in ("category", "yes/no"):
        counts = Counter(values)
        limit = MAX_CATEGORY_VALUES
    elif type_name in ("email", "datetime", "date", "price", "phone", "code"):
        counts = Counter(shape(v, type_name) for v in values)
        limit = N_PATTERNS
    else:
        return []
    return [{"pattern": p, "count": c} for p, c in counts.most_common(limit)]


def find_quirks(values, type_name):
    """Count irregularities that later cleaning steps will have to handle."""
    checks = {"leading or trailing spaces": lambda v: v != v.strip()}
    if type_name == "email":
        checks["contains uppercase"] = lambda v: v != v.lower()
        checks["gmail with dots before @"] = lambda v: (
            v.strip().lower().endswith("@gmail.com") and "." in v.split("@")[0]
        )
    if type_name in ("name", "text", "category"):
        checks["ALL CAPS"] = lambda v: v.isupper()
        checks["all lowercase"] = lambda v: v.islower()
    if type_name == "name":
        checks["'Last, First' order"] = lambda v: "," in v

    quirks = {label: sum(map(check, values)) for label, check in checks.items()}
    return {label: count for label, count in quirks.items() if count}


def pick_examples(values, type_name):
    """Pick distinct example values, covering as many different formats as possible."""
    distinct = list(dict.fromkeys(values))
    examples = []
    seen_shapes = set()
    for value in distinct:
        value_shape = shape(value, type_name)
        if value_shape not in seen_shapes:
            examples.append(value)
            seen_shapes.add(value_shape)
    examples += [v for v in distinct if v not in examples]
    return examples[:N_EXAMPLES]


def profile_column(name, values):
    filled = [v for v in values if v.strip()]
    type_name = guess_type(filled)
    column = {
        "name": name,
        "type": type_name,
        "empty_count": len(values) - len(filled),
        "empty_pct": round(100 * (len(values) - len(filled)) / len(values), 1) if values else 0.0,
        "distinct_count": len(set(filled)),
        "examples": pick_examples(filled, type_name),
        "patterns": find_patterns(filled, type_name),
        "quirks": find_quirks(filled, type_name),
    }
    if type_name in ("date", "datetime"):
        column["date_order"] = date_order(filled)
    return column


def profile_csv(path):
    header, rows = read_rows(path)
    unique_rows = {tuple(row.values()) for row in rows}
    profile = {
        "source_file": Path(path).name,
        "row_count": len(rows),
        "exact_duplicate_rows": len(rows) - len(unique_rows),
        "columns": [profile_column(name, [row[name] or "" for row in rows]) for name in header],
    }
    above = lines_above_header(path)
    if above:
        profile["lines_above_header"] = above
    return profile


def print_profile(profile):
    print(f"{profile['source_file']}: {profile['row_count']} rows, "
          f"{len(profile['columns'])} columns, "
          f"{profile['exact_duplicate_rows']} exact duplicate rows")
    for line in profile.get("lines_above_header", []):
        print(f"   skipped, above the header: {line!r}")
    for col in profile["columns"]:
        print(f"\n== {col['name']}")
        print(f"   type: {col['type']} | empty: {col['empty_pct']}% ({col['empty_count']}) "
              f"| distinct: {col['distinct_count']}")
        print("   examples: " + " | ".join(repr(e) for e in col["examples"]))
        if col["patterns"]:
            print("   patterns: " + " | ".join(
                f"{p['pattern']!r} x{p['count']}" for p in col["patterns"]))
        if col.get("date_order"):
            print(f"   date order: {col['date_order']}")
        if col["quirks"]:
            print("   quirks: " + " | ".join(f"{k}: {v}" for k, v in col["quirks"].items()))


def main():
    source = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_SOURCE
    profile = profile_csv(source)
    print_profile(profile)
    OUTPUT.parent.mkdir(exist_ok=True)
    OUTPUT.write_text(json.dumps(profile, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nSaved to {OUTPUT}")


if __name__ == "__main__":
    main()

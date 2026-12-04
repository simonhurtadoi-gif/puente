"""
Recipes: the reviewed connector for one source platform.

The model is asked once, about meaning only: which column is which, and what the
category words stand for. Code turns that into a recipe, choosing the transformations
and detecting the formats from every value in the file. After a person approves it,
the recipe reads new files of that platform with no model at all.
"""

import json
import re
from datetime import datetime
from pathlib import Path

from puente import keys, mapping, transforms, values
from puente import normalize as n
from puente.profile import PROBLEM, detect_dialect, profile_csv, read_rows
from puente.records import FROM_EVENT_NAME, LOADED_FIELDS, foreign_prices

ROOT = Path(__file__).resolve().parents[2]
RECIPES = ROOT / "recipes"

# Choices made by convention. Each has one supported value for now; they are written
# in every recipe so that the person approving it sees them.
CONVENTIONS = {
    "date_order": "day_first",
    "name_order": "first_word_is_first_name_unless_last_comma_first",
    "channel_per_order": "most_frequent_then_first_row",
}

# Fields that always use the same transformation.
SIMPLE = {
    "individuals.email": "email", "individuals.phone": "phone_es9",
    "individuals.city": "city", "individuals.birth_year": "birth_year",
    "events.event_name": "collapse_spaces", "events.venue": "collapse_spaces",
    "orders.source_order_ref": "strip", "tickets.source_ticket_ref": "strip",
    "tickets.price_eur": "parse_price", "tickets.attendee_name": "full_name",
    "events.artist": "collapse_spaces",
}
NAME_FIELDS = ("individuals.first_name", "individuals.last_name")


def column_key(name):
    """Compare column names without case, accents or punctuation."""
    return "_".join(re.findall(r"[a-z0-9]+", n.strip_accents(name).lower()))


# ---------- fingerprint ----------

def formats_in(found, candidates):
    """The candidate formats that read at least one of the values."""
    return [f for f in candidates
            if any(transforms.read_formats(v, [f], "%Y") for v in found)]


def column_values(rows, name):
    return [row[name] for row in rows if (row[name] or "").strip()]


def fingerprint(source):
    """What a file of this platform looks like."""
    encoding, delimiter = detect_dialect(source)
    _, rows = read_rows(source)
    columns = []
    for column in profile_csv(source)["columns"]:
        found = column_values(rows, column["name"])
        entry = {"name": column["name"], "key": column_key(column["name"]),
                 "type": column["type"]}
        if column["type"] == "date":
            entry["formats"] = formats_in(found, transforms.DATE_FORMATS)
        if column["type"] == "datetime":
            entry["formats"] = formats_in(found, transforms.DATETIME_FORMATS)
        if column["type"] == "price":
            entry["decimal"] = "," if any("," in v for v in found) else "."
        if column["type"] in ("category", "yes/no"):
            entry["values"] = [p["pattern"] for p in column["patterns"]]
        if column["type"] == "code":
            entry["shapes"] = [p["pattern"] for p in column["patterns"]]
        columns.append(entry)
    return {"encoding": encoding, "delimiter": delimiter, "columns": columns}


# ---------- drafting ----------

def chain_for(field, targets, found):
    """The transformations that fill one target field. Chosen by code."""
    if field in NAME_FIELDS:
        if set(NAME_FIELDS) <= set(targets):  # one column holds the full name
            return [{"name": "split_full_name",
                     "part": "first" if field == NAME_FIELDS[0] else "last"}]
        return [{"name": "fix_case"}]
    if field in FROM_EVENT_NAME and "events.event_name" in targets:  # one column for both
        return [{"name": "read_from_event_name"}]
    if field not in LOADED_FIELDS:
        return [{"name": "not_loaded"}]
    if field == "events.event_date":
        return [{"name": "parse_date",
                 "formats": formats_in(found, transforms.DATE_FORMATS)}]
    if field == "orders.order_datetime":
        return [{"name": "parse_datetime",
                 "formats": formats_in(found, transforms.DATETIME_FORMATS)}]
    if field in values.RULES:
        return [{"name": "map_values", "map": field}]
    return [{"name": SIMPLE[field]}]


def held_words(proposals):
    """{field: [words]} that were reviewed and left without a translation."""
    held = {}
    for p in proposals:
        if not p["target_value"]:
            held.setdefault(p["field"], []).append(p["source_value"])
    return held


def draft(proposal, source, source_system):
    """Turn a mapping proposal with value translations into an unapproved recipe."""
    _, rows = read_rows(source)
    columns = []
    for m in proposal["mappings"]:
        found = column_values(rows, m["source_column"])
        column = {"source_column": m["source_column"], "confidence": m["confidence"],
                  "reason": m["reason"],
                  "targets": {field: chain_for(field, m["target_fields"], found)
                              for field in m["target_fields"]}}
        if not m["target_fields"]:
            column["unmapped"] = m["reason"]
        columns.append(column)
    return {
        "source_system": source_system,
        "fingerprint": fingerprint(source),
        "columns": columns,
        "value_maps": proposal.get("value_translations", {}),
        "value_notes": proposal.get("value_proposals", []),
        "held_values": held_words(proposal.get("value_proposals", [])),
        "conventions": dict(CONVENTIONS),
        "meta": {"version": 1, "source_file": Path(source).name,
                 "models": [proposal["model"]],
                 "created_at": datetime.now().isoformat(timespec="seconds"),
                 "approved_by": None, "approved_at": None},
    }


def compile_recipe(source, source_system, client=None):
    """Ask the model about a new source and return a checked draft recipe."""
    proposal = mapping.propose_mapping(source, client)
    if proposal["status"] == "unresolved":
        raise ValueError("the model gave no valid mapping; no recipe was drafted")
    result = draft(values.add_to(proposal, source, client), source, source_system)
    check(result, keys.load_schema())
    return result


# ---------- validation ----------

def problems(recipe, schema):
    """Everything that makes a recipe unsafe to run, as a list of sentences."""
    found = []
    allowed = set(mapping.mappable_fields(schema))
    enums = values.allowed_values(schema)
    filled = {}
    if not re.fullmatch(r"[a-z0-9_]+", recipe.get("source_system", "")):
        found.append("source_system must use only lowercase letters, digits and _")
    for column in recipe["columns"]:
        name = column["source_column"]
        if not column["targets"] and not column.get("unmapped"):
            found.append(f"{name}: an unmapped column needs a reason")
        for field, chain in column["targets"].items():
            if field not in allowed:
                found.append(f"{name}: {field} is not a field a source may fill")
            filled.setdefault(field, []).append(name)
            for step in chain:
                found += [f"{name}: {p}" for p in transforms.problems(step)]
                if step.get("name") == "map_values" and step.get("map") != field:
                    found.append(f"{name}: {field} must use its own value map")
    found += [f"{field} is filled by several columns: {names}"
              for field, names in filled.items() if len(names) > 1]
    for field, words in recipe["value_maps"].items():
        if field not in enums:
            found.append(f"value map for {field}, which has no list of allowed values")
            continue
        found += [f"value map {field}: {word!r} -> {value!r} is not allowed"
                  for word, value in words.items() if value not in enums[field]]
    for field, value in recipe.get("constants", {}).items():
        if value not in enums.get(field, []):
            found.append(f"constant {field} = {value!r}: only an allowed category value "
                         "can be a constant")
        if field in filled:
            found.append(f"constant {field}: the field already has a column")
    for name, value in recipe["conventions"].items():
        if CONVENTIONS.get(name) != value:
            found.append(f"unsupported convention: {name} = {value}")
    return found


def check(recipe, schema):
    found = problems(recipe, schema)
    if found:
        raise ValueError("invalid recipe:\n  " + "\n  ".join(found))


# ---------- running ----------

def columns_in(recipe, source):
    """
    {recipe column name: column name in this file}.
    Fails if a column whose values are loaded is missing.
    """
    header, _ = read_rows(source)
    in_file = {column_key(name): name for name in header}
    found, missing = {}, []
    for column in recipe["columns"]:
        name = column["source_column"]
        if column_key(name) in in_file:
            found[name] = in_file[column_key(name)]
        elif any(chain[-1]["name"] not in ("not_loaded", "read_from_event_name")
                 for chain in column["targets"].values()):
            missing.append(name)
    if missing:
        raise ValueError(f"the file lacks columns of the recipe: {missing}")
    return found


def load_records(recipe, source):
    """Read a file through a recipe, into the same records the pipeline works with."""
    names = columns_in(recipe, source)
    _, rows = read_rows(source)
    plan = {field: (names[column["source_column"]], chain)
            for column in recipe["columns"] if column["source_column"] in names
            for field, chain in column["targets"].items()}
    constants = recipe.get("constants", {})

    def raw(row, field):
        return (row[plan[field][0]] or "") if field in plan else ""

    def value(row, field):
        if field not in plan:
            return constants.get(field)
        return transforms.apply(plan[field][1], raw(row, field), recipe["value_maps"])

    first, last = NAME_FIELDS
    one_name_column = first in plan and last in plan and plan[first][0] == plan[last][0]
    foreign = foreign_prices(rows)
    records = []
    for index, row in enumerate(rows):
        name = raw(row, first) if one_name_column else f"{raw(row, first)} {raw(row, last)}"
        records.append({
            "row": index,
            "name": n.full_name(name),
            "first_name": value(row, first) or "",
            "last_name": value(row, last) or "",
            "name_key": n.name_key(name),
            "email": value(row, "individuals.email"),
            # Comparison form, computed from the same source value as the email.
            "email_key": n.email_key(raw(row, "individuals.email")),
            "phone": value(row, "individuals.phone"),
            "city": value(row, "individuals.city"),
            "birth_year": value(row, "individuals.birth_year"),
            "event_text": value(row, "events.event_name") or "",
            "event_date": value(row, "events.event_date"),
            "venue": value(row, "events.venue") or "",
            "artist": value(row, "events.artist") or "",
            "order_ref": value(row, "orders.source_order_ref") or "",
            "order_datetime": value(row, "orders.order_datetime"),
            "channel": value(row, "orders.channel"),
            "ticket_ref": value(row, "tickets.source_ticket_ref") or "",
            "ticket_type": value(row, "tickets.ticket_type"),
            "price": value(row, "tickets.price_eur"),
            "status": value(row, "tickets.status"),
            "attendee_name": value(row, "tickets.attendee_name"),
            "problem": row.get(PROBLEM),
            "currency_problem": foreign.get(index),
            "raw": row,
        })
    return records


def as_mapping(recipe):
    """The recipe seen as an approved mapping, for the report."""
    schema = keys.load_schema()
    filled = {field for c in recipe["columns"] for field in c["targets"]}
    filled |= set(recipe.get("constants", {}))
    return {
        "constants": recipe.get("constants", {}),
        "approved": recipe["meta"]["approved_by"] is not None,
        "mappings": [{"source_column": c["source_column"], "target_fields": list(c["targets"]),
                      "reason": c.get("unmapped") or c["reason"]} for c in recipe["columns"]],
        "value_translations": recipe["value_maps"],
        "target_fields_without_source": [f for f in mapping.mappable_fields(schema)
                                         if f not in filled],
    }


# ---------- storing and recognising ----------

def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write(recipe, path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(recipe, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def saved(folder=None):
    return [read(path) for path in sorted(Path(folder or RECIPES).glob("*.json"))]


def approve(draft_recipe, approver, folder=None):
    """Save an approved recipe. An earlier version moves to history/."""
    if not approver.strip():
        raise ValueError("a recipe needs the name of the person who approves it")
    check(draft_recipe, keys.load_schema())
    folder = Path(folder or RECIPES)
    path = folder / f"{draft_recipe['source_system']}.json"
    version = 1
    if path.exists():
        old = read(path)
        version = old["meta"]["version"] + 1
        write(old, folder / "history" / f"{old['source_system']}_v{old['meta']['version']}.json")
    approved = {**draft_recipe, "meta": {
        **draft_recipe["meta"], "version": version, "approved_by": approver.strip(),
        "approved_at": datetime.now().isoformat(timespec="seconds")}}
    write(approved, path)
    return approved


def recognise(source, folder=None):
    """
    Return the saved recipe whose columns and separator are exactly those of the file,
    or None. Files that only look like a known platform are handled as drift.
    """
    encoding, delimiter = detect_dialect(source)
    header, _ = read_rows(source)
    here = {column_key(name) for name in header}
    matches = [r for r in saved(folder)
               if r["fingerprint"]["delimiter"] == delimiter
               and {c["key"] for c in r["fingerprint"]["columns"]} == here]
    if len(matches) > 1:
        raise ValueError("several recipes fit this file: "
                         + ", ".join(r["source_system"] for r in matches))
    return matches[0] if matches else None

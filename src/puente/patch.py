"""
Patch a recipe for a file whose format changed. Only what changed is looked at.

Code handles what can be checked exactly: renamed columns and new date formats. The
model is asked only about meaning: new category words, and new columns that might
replace a column that disappeared. A person approves the patch.
"""

import copy
import json
from datetime import datetime
from pathlib import Path

from puente import drift, keys, llm, mapping, recipe, transforms, values
from puente.profile import profile_csv, read_rows

DATE_STEPS = {"events.event_date": ("parse_date", transforms.DATE_FORMATS),
              "orders.order_datetime": ("parse_datetime", transforms.DATETIME_FORMATS)}


def map_new_columns(columns, fields, source, client):
    """Ask whether any new column fills one of the fields that lost its column."""
    profile = profile_csv(source)
    described = [c for c in profile["columns"] if c["name"] in columns]
    prompt = ("Only these target fields lost their source column. Map the new columns "
              "to them, or to nothing.\n\nFIELDS\n" + json.dumps(fields)
              + "\n\nTARGET SCHEMA\n"
              + json.dumps(keys.load_schema(), ensure_ascii=False, indent=2)
              + "\n\nNEW COLUMNS\n" + json.dumps(described, ensure_ascii=False, indent=2))
    answer = llm.call_json(
        task="patch_columns", model=llm.MAPPING_MODEL, system=mapping.SYSTEM_PROMPT,
        prompt=prompt, schema=mapping.answer_schema(fields),
        validate=mapping.make_validator(columns, fields), effort="low", client=client)
    return {m["source_column"]: m for m in answer["mappings"]} if answer else {}


def translate_new_words(findings, connector, client):
    """Return {(field, word): answer} from the model, for new category words only."""
    allowed = values.allowed_values(keys.load_schema())
    cases = [{"case_id": f"C{i:02d}", "target_field": f["field"],
              "allowed_values": allowed[f["field"]], "source_column": f["column"],
              "source_value": f["value"],
              "values_in_column": sorted([*connector["value_maps"].get(f["field"], {}),
                                          f["value"]])}
             for i, f in enumerate(findings, start=1)]
    answers = values.ask_model(cases, client) if cases else {}
    return {(c["target_field"], c["source_value"]): answers[c["case_id"]]
            for c in cases if c["case_id"] in answers}


def propose(connector, source, client=None):
    """Return the proposed changes. Nothing is applied."""
    comparison = drift.compare(connector, source)
    found = comparison["findings"]
    header, rows = read_rows(source)

    lost = [field for f in found if f["kind"] == "missing_column" for field in f["fields"]]
    added = [f["column"] for f in found if f["kind"] == "new_column"]
    matched = map_new_columns(added, lost, source, client) if lost and added else {}
    words = translate_new_words([f for f in found if f["kind"] == "new_category"],
                                connector, client)

    changes = []
    for f in found:
        if f["kind"] == "renamed_column":
            changes.append({"type": "rename_column", "from": f["column"], "to": f["new_name"]})
        elif f["kind"] == "missing_column":
            changes.append({"type": "remove_column", "column": f["column"],
                            "fields": f["fields"]})
        elif f["kind"] == "new_column":
            m = matched.get(f["column"])
            if m and m["target_fields"]:
                found_values = recipe.column_values(rows, f["column"])
                changes.append({
                    "type": "add_column", "column": f["column"],
                    "confidence": m["confidence"], "reason": m["reason"],
                    "targets": {field: recipe.chain_for(field, m["target_fields"], found_values)
                                for field in m["target_fields"]}})
            else:
                changes.append({"type": "ignore_column", "column": f["column"],
                                "reason": m["reason"] if m else "new column, nothing needs it"})
        elif f["kind"] == "format_change":
            current = comparison["renames"].get(f["column"], f["column"])
            step, candidates = DATE_STEPS.get(f["field"], (None, []))
            formats = recipe.formats_in(recipe.column_values(rows, current), candidates)
            if formats:
                changes.append({"type": "new_formats", "column": f["column"],
                                "field": f["field"], "step": step, "formats": formats})
            else:
                changes.append({"type": "unreadable", "column": f["column"],
                                "field": f["field"], "detail": f["detail"]})
        elif f["kind"] == "new_category":
            answer = words.get((f["field"], f["value"]))
            target = answer["target_value"] if answer else values.NONE
            changes.append({
                "type": "new_value", "field": f["field"], "column": f["column"],
                "value": f["value"], "rows": f["rows"],
                "target": "" if target == values.NONE else target,
                "confidence": answer["confidence"] if answer else 0.0,
                "reason": answer["reason"] if answer else "no valid answer from the model"})
    return {"source_system": connector["source_system"],
            "from_version": connector["meta"]["version"], "file": str(Path(source).resolve()),
            "risk": comparison["risk"], "findings": found, "changes": changes}


def describe(change):
    """One change of a patch, as a sentence for the person who approves it."""
    kind = change["type"]
    if kind == "rename_column":
        return f"read '{change['from']}' from the column '{change['to']}'"
    if kind == "remove_column":
        fields = ", ".join(change["fields"]) or "nothing"
        return f"remove '{change['column']}', which filled {fields}"
    if kind == "ignore_column":
        return f"do not load the new column '{change['column']}': {change['reason']}"
    if kind == "add_column":
        return (f"load the new column '{change['column']}' as "
                f"{', '.join(change['targets'])} [{change['confidence']:.2f}] {change['reason']}")
    if kind == "new_formats":
        return f"also read '{change['column']}' as {', '.join(change['formats'])}"
    if kind == "new_value":
        return (f"new value {change['value']!r} ({change['rows']} rows) -> "
                f"{change['target'] or '(held back)'} [{change['confidence']:.2f}] "
                f"{change['reason']}")
    return f"CANNOT be patched: {change['detail']}"


def apply(connector, patch, source, value_choices=None, constants=None):
    """
    Return a draft of the next version of the recipe.

    value_choices: {(field, word): target value, or "" to hold those rows}
    constants: {field: value} a person sets for a field that has no column anymore
    """
    if patch["from_version"] != connector["meta"]["version"]:
        raise ValueError("the patch was made for another version of the recipe")
    result = copy.deepcopy(connector)
    columns = {c["source_column"]: c for c in result["columns"]}
    renamed = {}
    for change in patch["changes"]:
        kind = change["type"]
        if kind == "new_formats":
            chain = columns[change["column"]]["targets"][change["field"]]
            chain[-1]["formats"] = sorted(set(chain[-1]["formats"]) | set(change["formats"]))
        elif kind == "new_value":
            choice = (value_choices or {}).get((change["field"], change["value"]),
                                               change["target"])
            if choice:
                result["value_maps"].setdefault(change["field"], {})[change["value"]] = choice
            else:  # seen and left unresolved: not news the next time
                result.setdefault("held_values", {}).setdefault(
                    change["field"], []).append(change["value"])
        elif kind == "remove_column":
            result["columns"].remove(columns[change["column"]])
        elif kind == "rename_column":
            renamed[change["from"]] = change["to"]
        elif kind in ("add_column", "ignore_column"):
            column = {"source_column": change["column"], "targets": change.get("targets", {}),
                      "confidence": change.get("confidence", 1.0), "reason": change["reason"]}
            if kind == "ignore_column":
                column["unmapped"] = change["reason"]
            result["columns"].append(column)
        elif kind == "unreadable":
            raise ValueError(describe(change) + ". The library needs a new transformation.")
    for column in result["columns"]:
        column["source_column"] = renamed.get(column["source_column"], column["source_column"])
    if constants:
        result.setdefault("constants", {}).update(constants)
    result["fingerprint"] = recipe.fingerprint(source)
    result["meta"] = {**result["meta"], "source_file": Path(source).name,
                      "created_at": datetime.now().isoformat(timespec="seconds"),
                      "changes": [describe(c) for c in patch["changes"]],
                      "approved_by": None, "approved_at": None}
    recipe.check(result, keys.load_schema())
    return result

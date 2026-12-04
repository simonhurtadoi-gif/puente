"""
Write the human-readable report of a run.
"""

from collections import Counter

from puente import normalize as n
from puente.records import fields_not_loaded

MAX_LISTED = 10


def table(header, rows):
    lines = ["| " + " | ".join(header) + " |", "|" + " --- |" * len(header)]
    # A "|" inside a value, such as an event title, must not start a new column.
    lines += ["| " + " | ".join(str(c).replace("|", "\\|") for c in row) + " |" for row in rows]
    return "\n".join(lines)


def contact_changes(built, warehouse):
    """Existing people who bought with an email or phone the warehouse does not have."""
    known = {p["individual_id"]: p for p in warehouse["individuals"]}
    changed = []
    for buyer in built["used_buyers"]:
        person = known.get(buyer["individual_id"])
        if not person:
            continue
        emails = [e for e in buyer["emails"] if n.email_key(e) != n.email_key(person["email"])]
        phones = [p for p in buyer["phones"] if p != n.normalize_phone(person["phone"])]
        if emails or phones:
            changed.append({"individual_id": person["individual_id"],
                            "new_emails": " ".join(emails), "new_phones": " ".join(phones)})
    return changed


def review_list(built):
    """New individuals that might be someone already in the warehouse."""
    return [{"new_individual_id": built["individual_ids"][b["key"]],
             "name": b["names"][0],
             "possible_duplicate_of": " ".join(b["possible_duplicate_of"]),
             "decided_by": b["method"], "reason": b["reason"]}
            for b in built["used_buyers"]
            if not b["individual_id"] and b["possible_duplicate_of"]]


def namesake_list(built):
    """New individuals who share only their name with someone in the warehouse."""
    return [{"new_individual_id": built["individual_ids"][b["key"]], "name": b["names"][0],
             "same_name_as": " ".join(b["namesakes"])}
            for b in built["used_buyers"] if not b["individual_id"] and b.get("namesakes")]


def summary(records, built, mapping, checks):
    buyers = Counter(b["method"] for b in built["used_buyers"])
    events = Counter(e["method"] for e in built["used_events"])
    return {
        "source_rows": len(records),
        "duplicate_rows_removed": len(built["duplicates"]),
        "duplicate_row_numbers": sorted(row + 1 for row in built["duplicates"]),
        "rows_held_back": len(built["held"]),
        "orders_with_channel_conflict": len(built["channel_conflicts"]),
        "created": {name: len(built["new_rows"][name]) for name in built["load_order"]},
        "buyers_by_decision": dict(buyers),
        "events_by_decision": dict(events),
        "revenue_loaded_eur": str(built["loaded_total"]),
        "checks_passed": sum(c["passed"] for c in checks),
        "checks_total": len(checks),
        "mapping_approved": mapping["approved"],
    }


def write_report(records, built, mapping, checks, warehouse, source_name, model_calls=0,
                 lines_above_header=()):
    s = summary(records, built, mapping, checks)
    ok = s["checks_passed"] == s["checks_total"]
    matched_people = sum(1 for b in built["used_buyers"] if b["individual_id"])
    new_events = built["new_rows"]["events"]
    held = Counter(built["held"].values())
    review, changes = review_list(built), contact_changes(built, warehouse)
    rules = Counter(c["rule"] for c in built["channel_conflicts"])
    unmapped = [m for m in mapping["mappings"] if not m["target_fields"]]
    ignored = fields_not_loaded(mapping)
    translated = [[field, word, value]
                  for field, words in mapping.get("value_translations", {}).items()
                  for word, value in words.items()]

    if not ok:
        status = "NOT ready to load: validation failed"
    elif not s["created"]["tickets"]:
        status = "nothing to load: no ticket could be built"
    else:
        status = "ready to load"

    namesakes = namesake_list(built)

    parts = [
        f"# Puente run report: {source_name}",
        f"**Status: {status}**",
        "## Lines above the table\n\nNot read as data:\n\n"
        + "\n".join(f"- {line or '(blank line)'}" for line in lines_above_header)
        if lines_above_header else "",
        "## Rows",
        table(["Source rows", "Tickets built", "Exact duplicates removed", "Held back"],
              [[s["source_rows"], s["created"]["tickets"], s["duplicate_rows_removed"],
                s["rows_held_back"]]]),
        f"Ticket revenue in the built rows: {s['revenue_loaded_eur']} EUR (refunds included).",
        "## Created, in load order",
        table(["Step", "Object", "New records"],
              [[i, name, s["created"][name]] for i, name in enumerate(built["load_order"], 1)]),
        "## Merged with existing records",
        f"- Buyers matched to existing individuals: {matched_people} "
        "(" + ", ".join(f"by {m}: {c}" for m, c in s["buyers_by_decision"].items()
                        if m in ("email", "phone", "model")) + ")",
        f"- Existing events matched: {s['events_by_decision'].get('existing', 0)} by the "
        f"rules, {s['events_by_decision'].get('human', 0)} decided by a human",
        f"- Existing individuals with a new email or phone: {len(changes)}. "
        "Their records were not changed; see `contact_changes.csv`.",
        "## New events",
        table(["ID", "Name", "Venue", "Date"],
              [[e["event_id"], e["event_name"], e["venue"], e["event_date"]] for e in new_events])
        if new_events else "None.",
        "## Not resolved",
        table(["Reason", "Rows"], held.most_common()) + "\n\nSee `unresolved_rows.csv`."
        if held else "No rows were held back.",
        "## Worth a human look",
        f"{len(review)} new individuals share some evidence with an existing record but were "
        "not merged, because merging two different people is worse than a duplicate. "
        "See `possible_duplicates.csv`.",
        table(["New ID", "Name", "Looks like"],
              [[r["new_individual_id"], r["name"], r["possible_duplicate_of"]]
               for r in review[:MAX_LISTED]]) if review else "",
        f"Another {len(namesakes)} new individuals share only their name with an existing "
        "record. A name alone is not evidence, so they are not flagged; see `namesakes.csv`.",
        "## Orders with mixed channels",
        f"{len(built['channel_conflicts'])} orders had tickets from different channels, but the "
        f"target model stores one channel per order. Settled by most frequent channel: "
        f"{rules['most frequent']}; tied, so the first row's channel was used: "
        f"{rules['tie: first row']}. See `channel_review.csv`.",
        "## Mapping",
        "Dry run of a draft: not approved by anyone yet." if mapping.get("dry_run")
        else "Approved by a human." if mapping["approved"] else "NOT approved.",
        f"Model calls during this run: {model_calls}",
        "Fields filled with a fixed value chosen by a person: "
        + (", ".join(f"{k} = {v}" for k, v in mapping.get("constants", {}).items()) or "none"),
        "Differences between this file and its recipe: "
        + ("; ".join(mapping.get("drift", [])) or "none"),
        "Source columns not loaded:",
        "\n".join(f"- {m['source_column']}: {m['reason']}" for m in unmapped) or "- none",
        "Target fields with no source column: "
        + (", ".join(mapping["target_fields_without_source"]) or "none"),
        "Mapped, but NOT loaded by this version: " + (", ".join(ignored) or "none"),
        "## Category values",
        table(["Target field", "Source word", "Loaded as"], translated)
        if translated else "Translated by the fixed rules in code.",
        "## Assumptions",
        "- The target has no app channel; check how any app sales were translated.\n"
        "- Dates are read day first.\n"
        "- An order with mixed channels takes the most frequent one, or the first row's on a tie.\n"
        "- New event names are generated as 'Series Year · Artist'.",
        "## Validation",
        table(["Check", "Result", "Detail"],
              [[c["check"], "pass" if c["passed"] else "FAIL", c["detail"]] for c in checks]),
    ]
    return "\n\n".join(p for p in parts if p) + "\n"

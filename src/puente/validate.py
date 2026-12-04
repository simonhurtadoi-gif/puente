"""
Check the built rows before they are offered for loading.
"""

import re
from collections import Counter
from decimal import Decimal

from puente import normalize as n


def check(name, problems):
    problems = list(problems)
    detail = "" if not problems else f"{len(problems)} problems, e.g. {problems[:3]}"
    return {"check": name, "passed": not problems, "detail": detail}


def repeated(values):
    return [v for v, count in Counter(values).items() if v and count > 1]


def check_keys(schema, new_rows, warehouse):
    """Primary keys and foreign keys, for whatever objects the schema declares."""
    results = []
    all_ids = {}
    for name, obj in schema["objects"].items():
        key = obj["primary_key"]
        old = [row[key] for row in warehouse[name]]
        new = [row[key] for row in new_rows[name]]
        pattern = re.sub(r"\{:0(\d)d\}", r"\\d{\1,}", obj["id_format"])
        all_ids[name] = set(old) | set(new)
        results.append(check(f"{name}: new IDs are unique and unused",
                             repeated(new) + sorted(set(new) & set(old))))
        results.append(check(f"{name}: IDs follow {obj['id_format']}",
                             [i for i in new if not re.fullmatch(pattern, i)]))
    for name, obj in schema["objects"].items():
        for field, reference in obj["foreign_keys"].items():
            target = reference.split(".")[0]
            results.append(check(
                f"{name}.{field} points to an existing {target} record",
                [row[field] for row in new_rows[name] if row[field] not in all_ids[target]]))
    return results


def check_duplicates(new_rows, warehouse):
    def identity(p):
        key = n.email_key(p["email"])
        return (key, n.name_key(f"{p['first_name']} {p['last_name']}")) if key else None

    old_people = {identity(p) for p in warehouse["individuals"]} - {None}
    new_people = [identity(p) for p in new_rows["individuals"]]

    def event_identity(e):
        return (e["event_date"], n.name_key(e["venue"]), n.name_key(e["artist"]))

    old_events = {event_identity(e) for e in warehouse["events"]}
    new_events = [event_identity(e) for e in new_rows["events"]]
    return [
        check("no new individual repeats the email and name of another record",
              repeated(new_people) + sorted(set(filter(None, new_people)) & old_people)),
        check("no event is created twice",
              repeated(new_events) + sorted(set(new_events) & old_events)),
        check("no source order is loaded twice",
              repeated(o["source_order_ref"] for o in new_rows["orders"])),
        check("no source ticket is loaded twice",
              repeated(t["source_ticket_ref"] for t in new_rows["tickets"])),
    ]


def check_counts(source_rows, source_total, records, built):
    tickets = built["new_rows"]["tickets"]
    accounted = len(tickets) + len(built["duplicates"]) + len(built["held"])
    skipped = set(built["duplicates"]) | set(built["held"])
    expected_total = source_total - sum(
        (r["price"] or Decimal("0") for r in records if r["row"] in skipped), Decimal("0"))
    ticket_total = sum((Decimal(t["price_eur"]) for t in tickets), Decimal("0"))
    return [
        check("at least one ticket was built",
              [] if tickets or not source_rows else [f"0 of {source_rows} rows"]),
        check("every source row is a ticket, a removed duplicate or held back",
              [] if accounted == source_rows else [f"{accounted} accounted of {source_rows}"]),
        check("ticket revenue matches the source rows that were loaded",
              [] if ticket_total == expected_total else [f"{ticket_total} != {expected_total}"]),
        check("one crosswalk line per ticket",
              [] if len(built["crosswalk"]) == len(tickets) else ["counts differ"]),
    ]


def validate(schema, records, built, warehouse):
    source_total = sum((r["price"] or Decimal("0") for r in records), Decimal("0"))
    return (check_keys(schema, built["new_rows"], warehouse)
            + check_duplicates(built["new_rows"], warehouse)
            + check_counts(len(records), source_total, records, built))

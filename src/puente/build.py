"""
Turn resolved source records into new rows for each target object, with new IDs.

Nothing is dropped silently: a row is either built into a ticket, removed as an
exact duplicate, or held back with a reason.
"""

import re
from collections import Counter, defaultdict

from puente import keys
from puente import normalize as n
from puente.events import split_event_text
from puente.profile import read_rows

REQUIRED = {
    "name": "buyer name",
    "order_ref": "source order number",
    "order_datetime": "purchase date",
    "event_date": "event date",
    "channel": "sales channel",
    "ticket_ref": "source ticket code",
    "ticket_type": "ticket type",
    "price": "price",
    "status": "ticket status",
}


def load_warehouse(schema, folder):
    return {name: read_rows(folder / f"{name}.csv")[1] for name in schema["objects"]}


def id_generator(object_schema, existing_rows):
    """Return a function that gives the next free ID, in the format of the schema."""
    key, id_format = object_schema["primary_key"], object_schema["id_format"]
    numbers = [int(re.search(r"\d+$", row[key])[0]) for row in existing_rows]
    last = [max(numbers, default=0)]

    def next_id():
        last[0] += 1
        return id_format.format(last[0])
    return next_id


def remove_duplicates(records):
    """Split records into (unique, {duplicate row: row it repeats})."""
    seen, unique, duplicates = {}, [], {}
    for record in records:
        # Rows that differ only in spacing are the same row.
        content = tuple(" ".join(str(v).split()) for v in record["raw"].values())
        if content in seen:
            duplicates[record["row"]] = seen[content]
        else:
            seen[content] = record["row"]
            unique.append(record)
    return unique, duplicates


def looks_like_test(record):
    """The word "test" on its own in the event title or the order number."""
    return any(re.search(r"(?<![^\W\d_])test(?![^\W\d_])", record.get(field) or "", re.IGNORECASE)
               for field in ("event_text", "order_ref"))


def anonymous(record):
    """A single word with no contact details, such as "cash sale", is not a person."""
    name = record.get("name") or ""
    return len(name.split()) == 1 and not record.get("email") and not record.get("phone")


def hold_reasons(records, event_of, buyer_of, warehouse, source_system):
    """Return {row: reason} for every record that cannot be loaded."""
    already_loaded = {o["source_order_ref"] for o in warehouse["orders"]
                      if o["source_system"] == source_system}
    ticket_refs = Counter(r["ticket_ref"] for r in records)
    held = {}
    for r in records:
        missing = [label for field, label in REQUIRED.items() if r[field] in (None, "")]
        if r.get("problem"):
            held[r["row"]] = r["problem"]
        elif looks_like_test(r):
            held[r["row"]] = "looks like a test booking"
        elif anonymous(r):
            held[r["row"]] = "buyer cannot be identified: one word, no email or phone"
        elif missing:
            held[r["row"]] = "missing or unreadable: " + ", ".join(missing)
        elif r.get("currency_problem"):
            held[r["row"]] = r["currency_problem"]
        elif event_of[r["row"]]["method"] == "unresolved":
            held[r["row"]] = "event unresolved: " + event_of[r["row"]]["reason"]
        elif ticket_refs[r["ticket_ref"]] > 1:
            held[r["row"]] = "ticket code repeated on rows with different content"
        elif r["order_ref"] in already_loaded:
            held[r["row"]] = "order already exists in the warehouse"

    # An order has one buyer and one date. Channel disagreements are settled later.
    orders = defaultdict(list)
    for r in records:
        if r["row"] not in held:
            orders[r["order_ref"]].append(r)
    for rows in orders.values():
        seen = {(buyer_of[r["row"]]["key"], r["order_datetime"]) for r in rows}
        if len(seen) > 1:
            for r in rows:
                held[r["row"]] = "rows of the same order disagree on buyer or date"
    return held


def settle_channels(records):
    """
    Choose one channel per order, because the target model stores it on the order.

    The most frequent channel wins; on a tie, the one of the first row in the file.
    This is a convention agreed with the data owner, so every case is listed for review.
    Returns ({order_ref: channel}, [conflicts]).
    """
    orders = defaultdict(list)
    for r in records:
        orders[r["order_ref"]].append(r["channel"])
    chosen, conflicts = {}, []
    for order_ref, channels in orders.items():
        ranked = Counter(channels).most_common()  # equal counts keep file order
        chosen[order_ref] = ranked[0][0]
        if len(ranked) > 1:
            tie = ranked[0][1] == ranked[1][1]
            conflicts.append({
                "source_order_ref": order_ref,
                "channels_in_rows": " ".join(channels),
                "chosen_channel": ranked[0][0],
                "rule": "tie: first row" if tie else "most frequent",
            })
    return chosen, conflicts


def best_spelling(names):
    """Prefer the variant that kept its accents, then the most frequent one."""
    counts = Counter(names)
    return max(counts, key=lambda name: (sum(not c.isascii() for c in name), counts[name]))


def build_individuals(context):
    """One new individual per new buyer. Existing people keep their ID and data."""
    ids, rows = {}, []
    for buyer, records in context["by_buyer"]:
        if buyer["individual_id"]:
            ids[buyer["key"]] = buyer["individual_id"]
            continue
        ids[buyer["key"]] = new_id = context["next_id"]()
        latest = sorted(records, key=lambda r: r["order_datetime"], reverse=True)
        name = best_spelling([r["name"] for r in records])
        named = next(r for r in records if r["name"] == name)
        rows.append({
            "individual_id": new_id,
            "first_name": named["first_name"],
            "last_name": named["last_name"],
            "email": next((r["email"] for r in latest if r["email"]), ""),
            "phone": next((r["phone"] for r in latest if r["phone"]), ""),
            "birth_year": next((r["birth_year"] for r in latest if r["birth_year"]), ""),
            "city": next((r["city"] for r in latest if r["city"]), ""),
        })
    context["individual_ids"] = ids
    return rows


def build_events(context):
    ids, rows = {}, []
    for event, records in context["by_event"]:
        if event["event_id"]:
            ids[event["key"]] = event["event_id"]
            continue
        ids[event["key"]] = new_id = context["next_id"]()
        # Prefer a title that was not written in capitals: its casing is reliable.
        title = next((t for t in event["source_names"] if not t.isupper()), event["source_names"][0])
        series, artist = split_event_text(title, context["known_series"])
        name_part, artist = artist or event["artist"], event.get("artist") or artist
        year = event["event_date"][:4]
        rows.append({
            "event_id": new_id,
            "event_name": f"{series} {year} · {name_part}" if series else name_part,
            "series": series or "",
            "artist": artist,
            "venue": event["venue"],
            "event_date": event["event_date"],
        })
    context["event_ids"] = ids
    return rows


def build_orders(context):
    ids, rows = {}, []
    for r in context["records"]:
        if r["order_ref"] in ids:
            continue
        ids[r["order_ref"]] = new_id = context["next_id"]()
        rows.append({
            "order_id": new_id,
            "individual_id": context["individual_ids"][context["buyer_of"][r["row"]]["key"]],
            "order_datetime": r["order_datetime"],
            "channel": context["channel_of"][r["order_ref"]],
            "source_system": context["source_system"],
            "source_order_ref": r["order_ref"],
        })
    context["order_ids"] = ids
    return rows


def build_tickets(context):
    ids, rows = {}, []
    for r in context["records"]:
        ids[r["row"]] = new_id = context["next_id"]()
        rows.append({
            "ticket_id": new_id,
            "order_id": context["order_ids"][r["order_ref"]],
            "event_id": context["event_ids"][context["event_of"][r["row"]]["key"]],
            "individual_id": context["individual_ids"][context["buyer_of"][r["row"]]["key"]],
            "attendee_name": r["attendee_name"] or "",
            "ticket_type": r["ticket_type"],
            "price_eur": str(r["price"]),
            "status": r["status"],
            "source_ticket_ref": r["ticket_ref"],
        })
    context["ticket_ids"] = ids
    return rows


BUILDERS = {"individuals": build_individuals, "events": build_events,
            "orders": build_orders, "tickets": build_tickets}


def grouped(items, records):
    """Pair each buyer or event with its loadable records, skipping empty ones."""
    by_row = {r["row"]: r for r in records}
    pairs = [(item, [by_row[row] for row in item["rows"] if row in by_row]) for item in items]
    return [(item, rows) for item, rows in pairs if rows]


def crosswalk(context):
    """One line per loaded source row: which new or existing IDs it ended up with."""
    lines = []
    for r in context["records"]:
        buyer, event = context["buyer_of"][r["row"]], context["event_of"][r["row"]]
        lines.append({
            "source_row": r["row"] + 1,
            "source_order_ref": r["order_ref"],
            "source_ticket_ref": r["ticket_ref"],
            "order_id": context["order_ids"][r["order_ref"]],
            "ticket_id": context["ticket_ids"][r["row"]],
            "individual_id": context["individual_ids"][buyer["key"]],
            "individual_decided_by": buyer["method"],
            "event_id": context["event_ids"][event["key"]],
            "event_decided_by": event["method"],
        })
    return lines


def build(schema, records, resolution, warehouse, source_system):
    event_of = {row: e for e in resolution["events"] for row in e["rows"]}
    buyer_of = {row: p for p in resolution["people"] for row in p["rows"]}
    unique, duplicates = remove_duplicates(records)
    held = hold_reasons(unique, event_of, buyer_of, warehouse, source_system)
    loadable = [r for r in unique if r["row"] not in held]
    channel_of, channel_conflicts = settle_channels(loadable)

    context = {
        "records": loadable,
        "by_buyer": grouped(resolution["people"], loadable),
        "by_event": grouped(resolution["events"], loadable),
        "event_of": event_of,
        "buyer_of": buyer_of,
        "channel_of": channel_of,
        "known_series": {e["series"] for e in warehouse["events"] if e["series"]},
        "source_system": source_system,
    }
    new_rows = {}
    order = keys.load_order(schema)
    for name in order:  # the order comes from the foreign keys in the schema
        context["next_id"] = id_generator(schema["objects"][name], warehouse[name])
        new_rows[name] = BUILDERS[name](context)

    for conflict in channel_conflicts:
        conflict["order_id"] = context["order_ids"][conflict["source_order_ref"]]

    return {
        "channel_conflicts": channel_conflicts,
        "load_order": order,
        "new_rows": new_rows,
        "crosswalk": crosswalk(context),
        "duplicates": duplicates,
        "held": held,
        "used_buyers": [buyer for buyer, _ in context["by_buyer"]],
        "used_events": [event for event, _ in context["by_event"]],
        "individual_ids": context["individual_ids"],
        "loaded_total": sum((r["price"] for r in loadable), n.Decimal("0")),
    }

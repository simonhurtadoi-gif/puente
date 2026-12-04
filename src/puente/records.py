"""
Read the source export through the proposed mapping and clean its values.

Source column names are never written here: they come from the mapping.
"""

import json
from pathlib import Path

from puente import normalize as n
from puente.profile import DEFAULT_SOURCE, PROBLEM, read_rows

ROOT = Path(__file__).resolve().parents[2]
MAPPING_FILE = ROOT / "output" / "mapping_proposal.json"


def load_mapping(path=MAPPING_FILE):
    if not Path(path).exists():
        raise SystemExit(f"{path} not found. Run the mapping step first (puente.mapping).")
    return json.loads(Path(path).read_text(encoding="utf-8"))


def column_for(mapping, field):
    """Return the source column that fills a target field, or None."""
    columns = [m["source_column"] for m in mapping["mappings"] if field in m["target_fields"]]
    if len(columns) > 1:
        raise ValueError(f"{field} is filled by several columns: {columns}")
    return columns[0] if columns else None


LOADED_FIELDS = {
    "individuals.first_name", "individuals.last_name", "individuals.email",
    "individuals.phone", "individuals.city", "individuals.birth_year",
    "events.event_name", "events.event_date", "events.venue", "events.artist",
    "orders.source_order_ref", "orders.order_datetime", "orders.channel",
    "tickets.source_ticket_ref", "tickets.ticket_type", "tickets.price_eur",
    "tickets.status", "tickets.attendee_name",
}
# Read out of the event name when the same column fills both.
FROM_EVENT_NAME = {"events.series", "events.artist"}  # artist: if no column of its own


def fields_not_loaded(mapping):
    """Mapped fields whose values the pipeline would ignore. They must be reported."""
    ignored = []
    for m in mapping["mappings"]:
        derived = FROM_EVENT_NAME if "events.event_name" in m["target_fields"] else set()
        ignored += [f"{m['source_column']} -> {field}" for field in m["target_fields"]
                    if field not in LOADED_FIELDS | derived]
    return ignored


def load_records(mapping, source=DEFAULT_SOURCE):
    """Return one cleaned record per source row, in file order."""
    _, rows = read_rows(source)

    def reader(field):
        column = column_for(mapping, field)
        return lambda row: (row[column] or "") if column else ""

    first, email, phone = (reader(f"individuals.{f}") for f in ("first_name", "email", "phone"))
    last = reader("individuals.last_name")
    event_name, event_date, venue, artist = (
        reader(f"events.{f}") for f in ("event_name", "event_date", "venue", "artist"))

    # One column may hold the full name, or two columns may hold each part.
    same_column = column_for(mapping, "individuals.first_name") == column_for(
        mapping, "individuals.last_name")

    if column_for(mapping, "events.artist") == column_for(mapping, "events.event_name"):
        artist = lambda row: ""  # one column for both: the artist is read from the title

    city, birth_year = (reader(f"individuals.{f}") for f in ("city", "birth_year"))

    def category(field, value, rule):
        """Use the approved translations if there are any, otherwise the fixed rules."""
        approved = mapping.get("value_translations", {}).get(field)
        return rule(value) if approved is None else approved.get(value.strip())

    order_ref, order_datetime, channel = (
        reader(f"orders.{f}") for f in ("source_order_ref", "order_datetime", "channel"))
    ticket_ref, ticket_type, price, status, attendee = (
        reader(f"tickets.{f}") for f in
        ("source_ticket_ref", "ticket_type", "price_eur", "status", "attendee_name"))

    records = []
    for index, row in enumerate(rows):
        if same_column:
            name = first(row)
            parts = n.split_name(name) or ("", "")
        else:
            name = f"{first(row)} {last(row)}"
            parts = (n.fix_case(first(row).strip()), n.fix_case(last(row).strip()))
        records.append({
            "row": index,
            "name": n.full_name(name),
            "first_name": parts[0],
            "last_name": parts[1],
            "name_key": n.name_key(name),
            "email": n.normalize_email(email(row)),
            "email_key": n.email_key(email(row)),
            "phone": n.normalize_phone(phone(row)),
            "city": n.normalize_city(city(row)),
            "birth_year": n.normalize_birth_year(birth_year(row)),
            "event_text": " ".join(event_name(row).split()),
            "event_date": n.parse_date(event_date(row)),
            "venue": " ".join(venue(row).split()),
            "artist": " ".join(artist(row).split()),
            "order_ref": order_ref(row).strip(),
            "order_datetime": n.parse_datetime(order_datetime(row)),
            "channel": category("orders.channel", channel(row), n.normalize_channel),
            "ticket_ref": ticket_ref(row).strip(),
            "ticket_type": category("tickets.ticket_type", ticket_type(row),
                                    n.normalize_ticket_type),
            "price": n.parse_price(price(row)),
            "status": category("tickets.status", status(row), n.normalize_status),
            "attendee_name": n.full_name(attendee(row)),
            "problem": row.get(PROBLEM),
            "raw": row,
        })
    return records


# record key: target field, for the values that code has to be able to read
CHECKED = {"email": "individuals.email", "phone": "individuals.phone",
           "birth_year": "individuals.birth_year", "event_date": "events.event_date",
           "order_datetime": "orders.order_datetime", "channel": "orders.channel",
           "ticket_type": "tickets.ticket_type", "price": "tickets.price_eur",
           "status": "tickets.status"}


def unreadable_values(mapping, source):
    """
    What the code cannot read with this mapping, to be seen before approving it.
    Returns [{field, column, unreadable, filled, examples}].
    """
    records = load_records(mapping, source)
    found = []
    for key, field in CHECKED.items():
        column = column_for(mapping, field)
        if not column:
            continue
        filled = [r for r in records if (r["raw"][column] or "").strip()]
        failed = [r["raw"][column] for r in filled if r[key] is None]
        if failed:
            found.append({"field": field, "column": column, "unreadable": len(failed),
                          "filled": len(filled), "examples": list(dict.fromkeys(failed))[:3]})
    return found

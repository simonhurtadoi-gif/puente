from decimal import Decimal

from puente import build, keys, validate

SCHEMA = keys.load_schema()


def record(row, order="B-1", ticket="T-1", channel="web"):
    return {"row": row, "name": "Ysel Zorvel", "first_name": "Ysel", "last_name": "Zorvel",
            "email": "ysel@x.com", "phone": "600000001", "city": None, "birth_year": None, "order_ref": order,
            "order_datetime": "2026-06-01 10:00", "event_date": "2026-07-01",
            "channel": channel, "ticket_ref": ticket,
            "ticket_type": "general", "price": Decimal("32.00"), "status": "valid",
            "attendee_name": None, "raw": {"ticket": ticket, "order": order, "channel": channel}}


def run(records):
    rows = [r["row"] for r in records]
    resolution = {
        "people": [{"key": "P1", "rows": rows, "individual_id": None, "method": "new",
                    "names": ["Ysel Zorvel"], "possible_duplicate_of": []}],
        "events": [{"key": "E1", "rows": rows, "event_id": None, "method": "new",
                    "source_names": ["Ciclo Faro: Duo Brisa"], "venue": "Jardins del Castell",
                    "event_date": "2026-08-10"}],
    }
    warehouse = {name: [] for name in SCHEMA["objects"]}
    warehouse["events"] = [{"event_id": "EVT-0011", "series": "Ciclo Faro", "artist": "Banda Sal",
                            "venue": "Jardins del Castell", "event_date": "2026-08-02"}]
    built = build.build(SCHEMA, records, resolution, warehouse, "test")
    return built, validate.validate(SCHEMA, records, built, warehouse)


def test_ids_continue_and_references_hold():
    built, checks = run([record(0, ticket="T-1"), record(1, ticket="T-2")])
    new = built["new_rows"]
    assert new["events"][0]["event_id"] == "EVT-0012"
    assert new["events"][0]["event_name"] == "Ciclo Faro 2026 · Duo Brisa"
    assert len(new["orders"]) == 1 and len(new["tickets"]) == 2
    assert new["tickets"][1]["order_id"] == new["orders"][0]["order_id"]
    assert all(c["passed"] for c in checks), checks


def test_exact_duplicates_are_removed_and_counted():
    built, checks = run([record(0), record(1)])
    assert built["duplicates"] == {1: 0}
    assert len(built["new_rows"]["tickets"]) == 1
    assert all(c["passed"] for c in checks), checks


def test_mixed_channels_take_the_most_frequent_and_are_listed():
    built, checks = run([record(0, ticket="T-1", channel="box_office"),
                         record(1, ticket="T-2"), record(2, ticket="T-3")])
    assert built["new_rows"]["orders"][0]["channel"] == "web"
    assert built["channel_conflicts"][0]["rule"] == "most frequent"
    assert len(built["new_rows"]["tickets"]) == 3
    assert all(c["passed"] for c in checks), checks


def test_tied_channels_take_the_first_row():
    built, _ = run([record(0, ticket="T-1", channel="box_office"), record(1, ticket="T-2")])
    assert built["new_rows"]["orders"][0]["channel"] == "box_office"
    assert built["channel_conflicts"][0]["rule"] == "tie: first row"


def test_an_order_with_two_dates_is_held_not_guessed():
    other_date = {**record(1, ticket="T-2"), "order_datetime": "2026-06-02 10:00"}
    built, checks = run([record(0, ticket="T-1"), other_date])
    assert set(built["held"]) == {0, 1}
    assert not built["new_rows"]["tickets"] and not built["new_rows"]["individuals"]
    # Nothing could be built, so the only failed check is the one that says so.
    assert [c["check"] for c in checks if not c["passed"]] == ["at least one ticket was built"]


def test_validation_catches_a_broken_reference():
    records = [record(0)]
    built, _ = run(records)
    built["new_rows"]["tickets"][0]["event_id"] = "EVT-9999"
    warehouse = {name: [] for name in SCHEMA["objects"]}
    failed = [c for c in validate.validate(SCHEMA, records, built, warehouse) if not c["passed"]]
    assert any("event_id" in c["check"] for c in failed)

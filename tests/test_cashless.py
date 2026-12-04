from decimal import Decimal

import pytest

from puente import cashless
from puente import cashless_recipe as cr
from puente import normalize

TICKETS = [
    {"ticket_id": f"TKT-{i}", "order_id": f"ORD-{i}", "event_id": "EVT-1",
     "status": "refunded" if i == 3 else "valid", "source_ticket_ref": f"MPT{i}"}
    for i in range(1, 8)]
WAREHOUSE = {"tickets": TICKETS,
             "events": [{"event_id": "EVT-1", "event_date": "2026-07-09"}]}
CONNECTOR = {"join_plan": [
    {"from": "transactions.w", "to": "activations.uid", "compare": "code"},
    {"from": "activations.code", "to": "tickets.source_ticket_ref", "compare": "code"}]}


def sale(band, time, amount="5.00", kind="purchase"):
    return {"wristband_uid": band, "transaction_time": time, "kind": kind,
            "amount_eur": Decimal(amount), "source_transaction_ref": f"{band}-{time}"}


def assign(rows, activations):
    return cashless.assign(CONNECTOR, rows, activations, WAREHOUSE)


def test_codes_are_compared_without_punctuation():
    assert normalize.code_key(" 04:a3-f2 ") == "04A3F2"
    assert normalize.code_key("") is None


def test_every_broken_link_leaves_the_spending_anonymous():
    bands = ["GOOD", "NONE", "TWO", "LOST", "BACK", "LATE"]
    rows = [sale(b, "2026-07-09 20:00") for b in bands]
    rows.append(sale("LATE", "2026-07-10 20:00"))
    linked, anonymous = assign(rows, {
        "GOOD": {"MPT1"}, "TWO": {"MPT2", "MPT4"}, "LOST": {"MPT99"},
        "BACK": {"MPT3"}, "LATE": {"MPT5"}})
    assert list(linked) == ["GOOD"]
    assert anonymous == {
        "NONE": "never activated", "TWO": "activated against different tickets",
        "LOST": "ticket code not found", "BACK": "ticket was refunded",
        "LATE": "ticket is for another day"}


def test_the_night_belongs_to_the_festival_day():
    linked, _ = assign([sale("A", "2026-07-10 02:30")], {"A": {"MPT1"}})
    assert "A" in linked


def test_a_replacement_wristband_is_fine_but_two_at_once_are_not():
    rows = [sale("OLD", "2026-07-09 17:00"), sale("OLD", "2026-07-09 19:00"),
            sale("NEW", "2026-07-09 21:00")]
    linked, _ = assign(rows, {"OLD": {"MPT1"}, "NEW": {"MPT1"}})
    assert set(linked) == {"OLD", "NEW"}
    rows.append(sale("NEW", "2026-07-09 18:00"))
    linked, anonymous = assign(rows, {"OLD": {"MPT1"}, "NEW": {"MPT1"}})
    assert linked == {} and len(anonymous) == 2


@pytest.fixture
def files(tmp_path):
    transactions = tmp_path / "t.csv"
    transactions.write_text("Op;Band;When\n1;04AA;x\n2;04BB;y\n", encoding="utf-8")
    activations = tmp_path / "a.csv"
    activations.write_text("Uid;Code\n04:aa;mpt-1\n04:bb;MPT2\n", encoding="utf-8")
    return transactions, activations


def plan(second="tickets.source_ticket_ref"):
    return {"columns": [{"source_column": "Band", "field": "wristband_uid"}],
            "join_plan": [{"from": "transactions.Band", "to": "activations.Uid"},
                          {"from": "activations.Code", "to": second}]}


def test_the_join_plan_is_checked_against_the_values(files):
    links = cr.checked_join(plan(), *files, TICKETS)
    assert [(link["compare"], link["share"]) for link in links] == [("code", 1.0)] * 2
    with pytest.raises(ValueError, match="match"):
        cr.checked_join(plan("tickets.order_id"), *files, TICKETS)
    with pytest.raises(ValueError, match="not a column"):
        cr.checked_join(plan("tickets.nothing"), *files, TICKETS)


def test_rows_that_cannot_be_read_or_repeat_are_not_loaded(tmp_path):
    path = tmp_path / "t.csv"
    path.write_text("Op;Euros\n1;5,00\n1;5,00\n1;6,00\n2;free\n", encoding="utf-8")
    connector = {"value_maps": {}, "fields": {
        "source_transaction_ref": {"column": "Op", "chain": [{"name": "strip"}]},
        "amount_eur": {"column": "Euros", "chain": [{"name": "parse_price"}]},
        "wristband_uid": {"column": "Op", "chain": [{"name": "strip"}]},
        "transaction_time": {"column": "Op", "chain": [{"name": "strip"}]},
        "kind": {"column": "Op", "chain": [{"name": "strip"}]}}}
    rows, repeats, held = cashless.read_transactions(connector, path)
    assert len(rows) == 1 and repeats == [1]
    assert [why for _, why in held] == ["same operation number, different content",
                                        "cannot read amount_eur"]


def test_the_cashless_model_extends_the_target_model():
    objects = cr.full_model()["objects"]
    assert objects["transactions"]["foreign_keys"] == {"ticket_id": "tickets.ticket_id"}
    assert "tickets" in objects


def test_a_cashless_recipe_needs_a_name_to_be_approved(tmp_path):
    with pytest.raises(ValueError):
        cr.approve({"name": "x"}, " ", tmp_path)

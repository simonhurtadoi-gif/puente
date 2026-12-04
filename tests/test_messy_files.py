"""Problems found when a German export was loaded for the first time."""

from decimal import Decimal

import pytest

from puente import build, events, normalize as n, people, records
from puente.profile import ORIGINAL, PROBLEM, profile_csv, read_rows


def test_a_row_with_too_many_fields_is_set_aside_not_fatal(tmp_path):
    source = tmp_path / "x.csv"
    source.write_text("a;b\n1;2\n3;4;5\n", encoding="utf-8")
    _, rows = read_rows(source)
    assert rows[0] == {"a": "1", "b": "2"}
    assert rows[1]["a"] == "" and rows[1][ORIGINAL] == "3;4;5"
    assert rows[1][PROBLEM] == "wrong number of fields: 3 for 2 columns"
    assert profile_csv(source)["row_count"] == 2


@pytest.mark.parametrize("written", [
    "09.07.2026", "9.7.2026", "09.07.26", "9. Juli 2026", "Do, 09.07.2026",
    "09.07.2026 18:00",
])
def test_german_dates(written):
    assert n.parse_date(written) == "2026-07-09"


@pytest.mark.parametrize("written", [
    "09.07.2026 19:26", "09.07.26 19:26", "09.07.2026 19:26:00", "09.07.2026, 19:26 Uhr",
])
def test_german_purchase_times(written):
    assert n.parse_datetime(written) == "2026-07-09 19:26"


def test_an_unknown_month_word_is_not_guessed():
    assert n.parse_date("9. Brumaire 2026") is None


def test_whole_euros_written_with_a_dash():
    assert n.parse_price("65,-") == Decimal("65.00")


@pytest.mark.parametrize("written", [
    "'+34 600251213", "+34 (0) 600 251 213", "(+34) 600251213",
])
def test_phone_spellings(written):
    assert n.normalize_phone(written) == "600251213"


def test_email_prefix_and_placeholder():
    assert n.normalize_email("mailto:Ysel@x.com") == "ysel@x.com"
    assert n.normalize_email("keine@angabe.de") is None
    assert n.email_key("y.sel+tickets@gmail.com") == "ysel@gmail.com"


def test_a_shared_email_between_unrelated_names_does_not_merge():
    index = people.index_warehouse([{"individual_id": "IND-1", "first_name": "Ysel",
                                     "last_name": "Zorvel", "email": "a@x.com", "phone": ""}])
    buyer = {"name_keys": ["joan kurvan"], "email_keys": ["a@x.com"], "phones": []}
    assert people.decide(buyer, index)[0] == "doubtful"


def test_various_artists_in_several_languages():
    for word in ("V.A.", "Diverse", "Verschiedene Künstler"):
        assert events.same_artist("Varios", word)


def test_test_bookings_are_recognised():
    assert build.looks_like_test({"event_text": "TEST - bitte ignorieren", "order_ref": "1"})
    assert build.looks_like_test({"event_text": "Gala", "order_ref": "TEST-0001"})
    assert not build.looks_like_test({"event_text": "Testament Tour", "order_ref": "A1"})


@pytest.mark.parametrize("written, year", [("14.07.1993", "1993"), ("10.3.67", "1967"),
                                           ("1988", "1988")])
def test_birth_year_from_a_birth_date(written, year):
    assert n.normalize_birth_year(written) == year


def test_a_festival_day_is_the_same_event_with_or_without_an_artist():
    records = [{"row": i, "event_text": title, "artist": artist, "event_date": "2026-07-09",
                "venue": "Parc del Fòrum"}
               for i, (title, artist) in enumerate([("Festival Marea 2026 – Tag 1", ""),
                                                    ("Festival Marea 2026, 1. Tag", "V.A.")])]
    assert len(events.group_events(records, {"Festival Marea"})) == 1


def test_a_cash_sale_is_not_a_person():
    assert build.anonymous({"name": "Barverkauf", "email": None, "phone": None})
    assert not build.anonymous({"name": "Ysel", "email": "y@x.com", "phone": None})
    assert not build.anonymous({"name": "Ysel Zorvel", "email": None, "phone": None})


@pytest.mark.parametrize("above", [
    "Sales report\nOrganiser: Faro, Marea\nExported: 30.11.2026 08:15\n\n",
    "Sales report\t\t\n\t\t\n",  # a title padded to the table width
])
def test_titles_above_the_header_are_skipped_and_listed(tmp_path, above):
    source = tmp_path / "x.tsv"
    table = "a\tb\tc\n1\t2,5\t3\n4\t5,0\t6\n"
    source.write_text(above + table, encoding="utf-8")
    header, rows = read_rows(source)
    assert header == ["a", "b", "c"]
    assert rows[0] == {"a": "1", "b": "2,5", "c": "3"}
    assert profile_csv(source)["lines_above_header"][0].startswith("Sales report")


def test_a_header_on_the_first_line_stays_the_header(tmp_path):
    source = tmp_path / "x.csv"
    source.write_text("a,b,\n1,2,3\n4,5,6\n", encoding="utf-8")  # one unnamed column
    assert read_rows(source)[0] == ["a", "b", ""]
    assert "lines_above_header" not in profile_csv(source)


def test_polish_event_times():
    assert n.parse_date("10.07.2026, godz. 23:30") == "2026-07-10"


@pytest.mark.parametrize("written", ["09.07.2026 – 11.07.2026", "lipiec 2026"])
def test_a_date_that_names_no_single_day_is_not_read(written):
    assert n.parse_date(written) is None


def two_columns(first, second):
    return {"mappings": [{"source_column": c, "target_fields": ["orders.order_datetime"]}
                         for c in (first, second)]}


@pytest.mark.parametrize("order", [("day", "hour"), ("hour", "day")])
def test_purchase_date_and_time_in_two_columns(order):
    rows = [{"day": "12.03.2026", "hour": "19:06"},
            {"day": "2026-03-11", "hour": "21:14:00"}]
    columns = records.source_columns(two_columns(*order), "orders.order_datetime", rows)
    assert [n.parse_datetime(records.text_in(r, columns)) for r in rows] == [
        "2026-03-12 19:06", "2026-03-11 21:14"]


def test_two_date_columns_are_not_combined():
    rows = [{"bought": "12.03.2026", "paid": "13.03.2026"}]
    with pytest.raises(ValueError, match="several columns"):
        records.source_columns(two_columns("bought", "paid"), "orders.order_datetime", rows)


def test_a_price_in_another_currency_is_not_taken_as_euros():
    rows = [{"Waluta": "EUR", "x": "1"}] * 18 + [{"Waluta": "PLN", "x": "2"},
                                                 {"Waluta": "", "x": "3"}]
    found = records.foreign_prices(rows)
    assert found == {18: "price is not in euros: Waluta says PLN",
                     19: "currency of the price is not stated: Waluta is empty"}


def test_a_column_that_is_not_about_currency_holds_nothing():
    rows = [{"city": "Barcelona", "empty": ""}, {"city": "CHF", "empty": ""}]
    assert records.foreign_prices(rows) == {}


def event_rows(*titles, venue="Jardins del Castell"):
    return [{"row": i, "event_text": title, "artist": "", "event_date": day,
             "venue": venue} for i, (title, day) in enumerate(titles)]


def test_a_note_in_parentheses_does_not_change_the_venue():
    assert events.venue_similarity("Forum Park (Barcelona)", "Parc del Fòrum") >= 0.75
    assert events.venue_similarity("Sala Apolo", "Parc del Fòrum") < 0.75


def test_an_artist_named_in_the_title_is_the_warehouse_event():
    existing = [{"event_id": "EVT-1", "artist": "Duo Brisa", "venue": "Jardins del Castell",
                 "event_date": "2026-08-10", "series": "Ciclo Faro"}]
    rows = event_rows(("Cykl Faro – koncert: Duo Brisa", "2026-08-10"))
    assert events.resolve_events(rows, existing)[0]["event_id"] == "EVT-1"


def test_titles_sharing_rare_words_are_one_event_but_series_words_are_not_enough():
    rows = event_rows(("Cykl Faro: Duo Brisa", "2026-08-10"),
                      ("FARO 2026 / DUO BRISA", "2026-08-10"),
                      ("Cykl Faro: Banda Sal", "2026-08-10"),
                      ("Cykl Faro: Lua Norte", "2026-07-17"),
                      ("Cykl Faro: Cobre Lunar", "2026-07-29"))
    found = events.group_events(rows, set())
    assert [g["rows"] for g in found] == [[0, 1], [2], [3], [4]]


def test_two_spellings_of_a_warehouse_venue_make_one_new_event():
    existing = [{"event_id": "EVT-1", "artist": "Banda Sal", "venue": "Jardins del Castell",
                 "event_date": "2026-08-02", "series": "Ciclo Faro"}]
    rows = event_rows(("Duo Brisa", "2026-08-10"), ("Duo Brisa", "2026-08-10"))
    rows[0]["venue"] = "Jardins del Castell, Barcelona"
    rows[1]["venue"] = "Ogrody Zamkowe (Jardins del Castell)"
    found = events.resolve_events(rows, existing)
    assert [e["rows"] for e in found] == [[0, 1]]


def test_a_third_title_connects_two_groups():
    rows = event_rows(("Duo Brisa", "2026-08-10"), ("Noche Magica", "2026-08-10"),
                      ("Noche Magica con Duo Brisa", "2026-08-10"))
    assert [g["rows"] for g in events.group_events(rows, set())] == [[0, 1, 2]]


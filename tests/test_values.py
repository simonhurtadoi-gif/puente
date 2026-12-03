from puente import events, normalize, records, values


def write_source(tmp_path):
    path = tmp_path / "x.csv"
    path.write_text("State\nPaid\nPaid\nDevuelto\n", encoding="utf-8")
    return path


MAPPING = {"mappings": [{"source_column": "State", "target_fields": ["tickets.status"]}]}


def test_known_words_need_no_model_and_unknown_ones_do(tmp_path, monkeypatch):
    sent = []

    def fake(cases, client):
        sent.extend(c["source_value"] for c in cases)
        return {cases[0]["case_id"]: {"target_value": "valid", "confidence": 0.9, "reason": "r"}}

    monkeypatch.setattr(values, "ask_model", fake)
    proposals = values.propose_values(MAPPING, write_source(tmp_path))
    assert sent == ["Paid"]
    assert values.translations(proposals) == {
        "tickets.status": {"Paid": "valid", "Devuelto": "refunded"}}


def test_without_a_model_answer_the_word_stays_unresolved(tmp_path, monkeypatch):
    monkeypatch.setattr(values, "ask_model", lambda cases, client: {})
    proposals = values.propose_values(MAPPING, write_source(tmp_path))
    assert "Paid" not in values.translations(proposals)["tickets.status"]


def test_only_approved_translations_are_used(tmp_path):
    mapping = {**MAPPING, "value_translations": {"tickets.status": {"Paid": "valid"}}}
    loaded = records.load_records(mapping, write_source(tmp_path))
    assert [r["status"] for r in loaded] == ["valid", "valid", None]


def test_times_with_seconds_are_read():
    assert normalize.parse_datetime("2026-06-01 17:53:42") == "2026-06-01 17:53"


def test_a_mapped_field_that_is_not_loaded_is_named():
    mapping = {"mappings": [{"source_column": "A", "target_fields": ["events.artist"]},
                            {"source_column": "C", "target_fields": ["individuals.city"]}]}
    assert records.fields_not_loaded(mapping) == ["A -> events.artist"]


def test_a_venue_with_an_extra_word_is_the_same_place():
    assert events.venue_similarity("Moll de la Cala", "Moll de la Cala (Port)") == 1.0


def group(source_name):
    return {"row": 0, "event_text": source_name, "event_date": "2026-07-09",
            "venue": "Parc del Fòrum"}


EXISTING = [{"event_id": "EVT-0004", "series": "Festival Marea", "artist": "Varios",
             "venue": "Parc del Fòrum", "event_date": "2026-07-09"}]


def test_an_unresolved_event_takes_only_a_human_choice_among_its_candidates():
    open_event = events.resolve_events([group("Festival Marea - Day 1")], EXISTING)[0]
    assert open_event["method"] == "unresolved" and open_event["candidates"] == ["EVT-0004"]
    key = open_event["decision_key"]
    for choice, expected in (("EVT-0004", "human"), ("new", "new"), ("EVT-9999", "unresolved")):
        decided = events.resolve_events([group("Festival Marea - Day 1")], EXISTING,
                                        {key: choice})[0]
        assert decided["method"] == expected

import copy

import pytest

from puente import discover, evidence, keys, values


def test_id_formats_are_read_from_the_values():
    assert evidence.id_format(["IND-000001", "IND-002000"]) == "IND-{:06d}"
    assert evidence.id_format(["IND-000001", "EVT-000001"]) is None
    assert evidence.id_format(["IND-001", "IND-000001"]) is None
    assert evidence.id_format(["628001122"]) is None


@pytest.fixture
def warehouse(tmp_path):
    (tmp_path / "people.csv").write_text(
        "person_id,seat\nP-001,1\nP-002,1\n", encoding="utf-8")
    (tmp_path / "visits.csv").write_text(
        "visit_id,person_id,kind\nV-001,P-001,a\nV-002,P-001,b\nV-003,P-009,a\n",
        encoding="utf-8")
    return tmp_path


def answer(person_key="person_id", references=()):
    def table(name, key, columns, foreign=()):
        return {"table": name, "represents": "x", "primary_key": key,
                "fields": [{"column": c, "description": c, "closed_category": c == "kind"}
                           for c in columns],
                "foreign_keys": list(foreign)}
    return {"tables": [
        table("people", person_key, ["person_id", "seat"]),
        table("visits", "visit_id", ["visit_id", "person_id", "kind"], references)]}


REFERENCE = {"column": "person_id", "references_table": "people",
             "references_column": "person_id", "confidence": 0.9, "reason": "r"}


def test_what_the_data_does_not_support_is_rejected(warehouse):
    facts = evidence.gather(warehouse)
    assert discover.problems(answer(), facts) == []
    assert "repeated" in " ".join(discover.problems(answer(person_key="seat"), facts))
    broken = discover.problems(answer(references=[REFERENCE]), facts)  # P-009 is unknown
    assert "not every value exists" in " ".join(broken)
    missing = copy.deepcopy(answer())
    missing["tables"].pop()
    assert discover.problems(missing, facts)


def test_the_schema_has_the_usual_format(warehouse):
    facts = evidence.gather(warehouse)
    facts["category_values"] = discover.category_values(warehouse)
    schema = discover.to_schema(answer(), facts)
    assert schema["objects"]["people"]["id_format"] == "P-{:03d}"
    assert schema["objects"]["visits"]["allowed_values"] == {"kind": ["a", "b"]}
    assert keys.load_order(schema) == ["people", "visits"]


def test_approval_needs_a_name_and_an_id_format(warehouse, tmp_path):
    facts = evidence.gather(warehouse)
    schema = discover.to_schema(answer(), facts)
    schema["meta"] = {}
    draft, target = tmp_path / "draft.json", tmp_path / "schema.json"
    discover.save(schema, draft)
    with pytest.raises(ValueError):
        discover.approve(" ", draft, target)
    assert discover.approve("Tester", draft, target)["meta"]["approved_by"] == "Tester"
    schema["objects"]["people"]["id_format"] = None
    discover.save(schema, draft)
    with pytest.raises(ValueError):
        discover.approve("Tester", draft, target)


def test_another_schema_can_be_chosen(monkeypatch, tmp_path):
    path = tmp_path / "other.json"
    path.write_text('{"objects": {}}', encoding="utf-8")
    monkeypatch.setenv("PUENTE_SCHEMA", str(path))
    assert keys.load_schema() == {"objects": {}}
    monkeypatch.delenv("PUENTE_SCHEMA")
    assert "individuals" in keys.load_schema()["objects"]


def test_extra_restricted_fields_do_not_break_the_translation(monkeypatch, tmp_path):
    source = tmp_path / "x.csv"
    source.write_text("City\nGirona\n", encoding="utf-8")
    monkeypatch.setattr(values, "allowed_values", lambda schema: {"individuals.city": ["a"]})
    mapping = {"mappings": [{"source_column": "City", "target_fields": ["individuals.city"]}]}
    assert values.source_values(mapping, source) == []

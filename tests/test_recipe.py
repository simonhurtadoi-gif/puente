from pathlib import Path

import pytest

from puente import connect, keys, llm, recipe, records, transforms, values

SOURCES = Path(__file__).resolve().parents[1] / "data" / "source"
SCHEMA = keys.load_schema()


def proposal(columns, translations=None):
    """A mapping written by hand, shaped like the model's proposal."""
    return {"model": "none (test)", "value_translations": translations or {},
            "mappings": [{"source_column": c, "target_fields": t, "confidence": 1.0,
                          "reason": "test"} for c, t in columns.items()]}


NAME = ["individuals.first_name", "individuals.last_name"]
PLATFORM_B = {
    "Nº Pedido": ["orders.source_order_ref"], "Fecha compra": ["orders.order_datetime"],
    "Nombre comprador": NAME, "Email": ["individuals.email"],
    "Teléfono": ["individuals.phone"], "Evento": ["events.event_name"],
    "Fecha evento": ["events.event_date"], "Recinto": ["events.venue"],
    "Tipo entrada": ["tickets.ticket_type"], "Precio": ["tickets.price_eur"],
    "Nombre asistente": ["tickets.attendee_name"], "Estado": ["tickets.status"],
    "Código entrada": ["tickets.source_ticket_ref"], "Canal": ["orders.channel"],
    "Acepta newsletter": [],
}


@pytest.fixture
def no_model(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("a recipe run must not call a model")
    monkeypatch.setattr(llm, "call_json", refuse)


def draft_b():
    source = SOURCES / "ticketera_b_export.csv"
    mapped = values.add_to(proposal(PLATFORM_B), source)  # every word is a known one
    return mapped, recipe.draft(mapped, source, "ticketera_b"), source


def test_a_recipe_reads_the_same_records_as_the_mapping(no_model):
    mapped, drafted, source = draft_b()
    assert recipe.problems(drafted, SCHEMA) == []
    assert recipe.load_records(drafted, source) == records.load_records(mapped, source)


def test_running_a_recipe_makes_no_model_call(no_model, tmp_path):
    _, drafted, source = draft_b()
    approved = recipe.approve(drafted, "Tester", tmp_path / "recipes")
    result = connect.run_recipe(approved, source, tmp_path / "out")
    assert result["model_calls"] == 0
    assert result["created"]["tickets"] == 2191 and result["rows_held_back"] == 0
    assert "Model calls during this run: 0" in (tmp_path / "out" / "report.md").read_text("utf-8")


def test_only_transformations_from_the_library_are_accepted():
    assert transforms.problems({"name": "run_python", "code": "x"})
    assert transforms.problems({"name": "parse_date", "formats": ["%m/%d/%Y"]})
    assert transforms.problems({"name": "strip", "extra": 1})
    assert not transforms.problems({"name": "strip"})


def test_a_recipe_cannot_fill_keys_or_invent_values():
    _, drafted, _ = draft_b()
    drafted["columns"][0]["targets"] = {"orders.order_id": [{"name": "strip"}]}
    drafted["value_maps"]["orders.channel"]["Web"] = "smoke_signals"
    found = " ".join(recipe.problems(drafted, SCHEMA))
    assert "orders.order_id" in found and "smoke_signals" in found


def test_approval_needs_a_name_and_keeps_old_versions(tmp_path):
    _, drafted, _ = draft_b()
    with pytest.raises(ValueError):
        recipe.approve(drafted, "  ", tmp_path)
    recipe.approve(drafted, "Tester", tmp_path)
    assert recipe.approve(drafted, "Tester", tmp_path)["meta"]["version"] == 2
    assert (tmp_path / "history" / "ticketera_b_v1.json").exists()


def test_a_platform_is_recognised_by_its_columns(tmp_path):
    _, drafted, source = draft_b()
    recipe.approve(drafted, "Tester", tmp_path)
    assert recipe.recognise(source, tmp_path)["source_system"] == "ticketera_b"
    assert recipe.recognise(SOURCES / "ticketera_c_export.csv", tmp_path) is None


def test_separator_and_encoding_are_detected(tmp_path):
    path = tmp_path / "x.csv"
    path.write_bytes("Nombre;Ciudad\nJosé;Girona\n".encode("cp1252"))
    found = recipe.fingerprint(path)
    assert (found["delimiter"], found["encoding"]) == (";", "cp1252")
    assert [c["key"] for c in found["columns"]] == ["nombre", "ciudad"]

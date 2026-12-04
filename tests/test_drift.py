import pytest
from test_recipe import SOURCES, draft_b

from puente import connect, drift, llm, patch, recipe, values

VERSION_2 = SOURCES / "ticketera_b_export_v2.csv"
NEW_WORD = ("tickets.ticket_type", "Último minuto")


@pytest.fixture
def saved(tmp_path, monkeypatch):
    """An approved recipe for B, and no model: new columns and words get no answer."""
    def refuse(*args, **kwargs):
        raise AssertionError("no model call was expected")
    monkeypatch.setattr(llm, "call_json", refuse)
    monkeypatch.setattr(patch, "map_new_columns", lambda *args: {})
    monkeypatch.setattr(values, "ask_model", lambda cases, client: {})
    _, drafted, _ = draft_b()
    return recipe.approve(drafted, "Tester", tmp_path / "recipes")


def test_a_file_that_fits_has_no_findings(saved):
    found = drift.compare(saved, SOURCES / "ticketera_b_export.csv")
    assert found == {"risk": "compatible", "findings": [], "renames": {}}


def test_every_kind_of_change_is_found_and_graded(saved):
    found = drift.compare(saved, VERSION_2)
    assert {(f["kind"], f["column"]): f["risk"] for f in found["findings"]} == {
        ("renamed_column", "Email"): "needs review",
        ("new_column", "Código promocional"): "compatible",
        ("format_change", "Fecha compra"): "breaking",
        ("new_category", "Tipo entrada"): "needs review",
        ("missing_column", "Canal"): "breaking",
    }
    assert found["risk"] == "breaking"


def test_another_platform_does_not_look_like_this_one(saved, tmp_path):
    assert drift.closest(SOURCES / "ticketera_c_export.csv", tmp_path / "recipes") is None
    assert drift.closest(VERSION_2, tmp_path / "recipes")[0]["source_system"] == "ticketera_b"


def test_a_patched_recipe_loads_the_new_version(saved, tmp_path):
    proposed = patch.propose(saved, VERSION_2)
    drafted = patch.apply(saved, proposed, VERSION_2, {NEW_WORD: "general"},
                          {"orders.channel": "web"})
    approved = recipe.approve(drafted, "Tester", tmp_path / "recipes")
    assert approved["meta"]["version"] == 2
    assert (tmp_path / "recipes" / "history" / "ticketera_b_v1.json").exists()
    assert drift.compare(approved, VERSION_2)["findings"] == []
    result = connect.run_recipe(approved, VERSION_2, tmp_path / "out")
    assert (result["model_calls"], result["created"]["tickets"]) == (0, 2191)


def test_what_nobody_decides_is_held_back_not_guessed(saved, tmp_path):
    proposed = patch.propose(saved, VERSION_2)
    drafted = patch.apply(saved, proposed, VERSION_2, constants={"orders.channel": "web"})
    assert drafted["held_values"] == {"tickets.ticket_type": ["Último minuto"]}
    result = connect.run_recipe(drafted, VERSION_2, tmp_path / "out", dry_run=True)
    assert 0 < result["rows_held_back"] < 100
    without_channel = patch.apply(saved, proposed, VERSION_2)
    result = connect.run_recipe(without_channel, VERSION_2, tmp_path / "out2", dry_run=True)
    assert result["created"]["tickets"] == 0


def test_a_constant_cannot_invent_data(saved):
    proposed = patch.propose(saved, VERSION_2)
    for constants in ({"individuals.email": "a@b.com"}, {"orders.channel": "fax"},
                      {"tickets.status": "valid"}):  # the last one already has a column
        with pytest.raises(ValueError):
            patch.apply(saved, proposed, VERSION_2, constants=constants)


def test_an_extra_column_does_not_stop_a_load(saved, tmp_path):
    text = (SOURCES / "ticketera_b_export.csv").read_text(encoding="utf-8-sig").splitlines()
    path = tmp_path / "extra.csv"
    path.write_text("\n".join([text[0] + ",Extra"] + [line + ",x" for line in text[1:]]),
                    encoding="utf-8")
    assert drift.compare(saved, path)["risk"] == "compatible"
    assert connect.run_recipe(saved, path, tmp_path / "out")["created"]["tickets"] == 2191

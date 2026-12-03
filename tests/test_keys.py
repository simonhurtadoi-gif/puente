from graphlib import CycleError

import pytest

from puente import keys


def schema(**foreign_keys):
    """Build a tiny schema: schema(a={}, b={"a_id": "a.id"})."""
    return {"objects": {name: {"fields": {"id": ""}, "foreign_keys": fks}
                        for name, fks in foreign_keys.items()}}


def test_real_schema_order():
    assert keys.load_levels(keys.load_schema()) == [
        ["individuals", "events"], ["orders"], ["tickets"]]


def test_order_follows_the_schema_not_the_declaration():
    reversed_schema = schema(child={"x": "parent.id"}, parent={})
    assert keys.load_order(reversed_schema) == ["parent", "child"]


def test_cycle_is_an_error():
    with pytest.raises(CycleError):
        keys.load_order(schema(a={"x": "b.id"}, b={"y": "a.id"}))


def test_broken_reference_is_an_error():
    with pytest.raises(ValueError):
        keys.load_order(schema(a={"x": "missing.id"}))

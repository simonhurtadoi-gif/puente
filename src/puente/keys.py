"""
Compute the order in which objects must be loaded, from the foreign keys in the schema.

An object can only be loaded once every object it points to already has its IDs.

Run (from the project folder):
    $env:PYTHONPATH="src"; .\\.venv\\Scripts\\python.exe -m puente.keys
"""

import json
import os
from graphlib import TopologicalSorter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCHEMA_FILE = ROOT / "schema" / "target_schema.json"


def load_schema(path=None):
    """
    Read the target model: the file given, else the one named in the PUENTE_SCHEMA
    environment variable, else the hand-written schema/target_schema.json.
    """
    path = path or os.environ.get("PUENTE_SCHEMA") or SCHEMA_FILE
    return json.loads(Path(path).read_text(encoding="utf-8"))


def dependencies(schema):
    """Return {object: set of objects it points to}, checking that every reference exists."""
    objects = schema["objects"]
    result = {}
    for name, obj in objects.items():
        result[name] = set()
        for field, reference in obj["foreign_keys"].items():
            target, _, target_field = reference.partition(".")
            if target not in objects or target_field not in objects[target]["fields"]:
                raise ValueError(f"{name}.{field} points to {reference}, which does not exist")
            result[name].add(target)
    return result


def load_levels(schema):
    """
    Return the load order as levels. Objects in the same level do not depend on
    each other. Raises graphlib.CycleError if the foreign keys form a loop.
    """
    declared = list(schema["objects"])
    sorter = TopologicalSorter(dependencies(schema))
    sorter.prepare()
    levels = []
    while sorter.is_active():
        ready = sorted(sorter.get_ready(), key=declared.index)
        levels.append(ready)
        sorter.done(*ready)
    return levels


def load_order(schema):
    return [name for level in load_levels(schema) for name in level]


def main():
    schema = load_schema()
    needs = dependencies(schema)
    for number, level in enumerate(load_levels(schema), start=1):
        print(f"Step {number}:")
        for name in level:
            after = ", ".join(sorted(needs[name])) or "nothing"
            print(f"   {name} (needs: {after})")
    print("\nLoad order: " + " -> ".join(load_order(schema)))


if __name__ == "__main__":
    main()

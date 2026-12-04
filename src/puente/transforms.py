"""
The closed library of transformations a recipe may use.

A recipe is data, never code: it can only name the transformations listed here, with
the arguments checked here. Anything else is rejected.

Every transformation returns None when a value cannot be read. It never guesses.
"""

from datetime import datetime

from puente import normalize as n

DATE_FORMATS = ["%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d"]  # day first, never month first
DATETIME_FORMATS = [f"{d} %H:%M{s}" for d in DATE_FORMATS for s in ("", ":%S")]


def read_formats(value, formats, output_format):
    for input_format in formats:
        try:
            return datetime.strptime(value.strip(), input_format).strftime(output_format)
        except ValueError:
            continue
    return None


def split_full_name(value, args, value_maps):
    parts = n.split_name(value)
    return None if parts is None else parts[0 if args["part"] == "first" else 1]


# name: (function(value, args, value_maps), {argument: check})
LIBRARY = {
    "strip": (lambda v, a, m: v.strip(), {}),
    "collapse_spaces": (lambda v, a, m: " ".join(v.split()), {}),
    "email": (lambda v, a, m: n.normalize_email(v), {}),
    "phone_es9": (lambda v, a, m: n.normalize_phone(v), {}),
    "split_full_name": (split_full_name, {"part": lambda x: x in ("first", "last")}),
    "fix_case": (lambda v, a, m: n.fix_case(v.strip()), {}),
    "full_name": (lambda v, a, m: n.full_name(v), {}),
    "code_key": (lambda v, a, m: n.code_key(v), {}),
    "city": (lambda v, a, m: n.normalize_city(v), {}),
    "birth_year": (lambda v, a, m: n.normalize_birth_year(v), {}),
    "parse_date": (lambda v, a, m: read_formats(v, a["formats"], "%Y-%m-%d"),
                   {"formats": lambda x: bool(x) and set(x) <= set(DATE_FORMATS)}),
    "parse_datetime": (lambda v, a, m: read_formats(v, a["formats"], "%Y-%m-%d %H:%M"),
                       {"formats": lambda x: bool(x) and set(x) <= set(DATETIME_FORMATS)}),
    "parse_price": (lambda v, a, m: n.parse_price(v), {}),
    "map_values": (lambda v, a, m: m.get(a["map"], {}).get(v.strip()),
                   {"map": lambda x: isinstance(x, str)}),
    # Markers: the field is mapped, but this chain produces no value of its own.
    "read_from_event_name": (lambda v, a, m: None, {}),
    "not_loaded": (lambda v, a, m: None, {}),
}


def problems(step):
    """What is wrong with one step of a recipe, as a list of sentences."""
    name = step.get("name")
    if name not in LIBRARY:
        return [f"unknown transformation: {name!r}"]
    checks = LIBRARY[name][1]
    args = {k: v for k, v in step.items() if k != "name"}
    if set(args) != set(checks):
        return [f"{name} takes {sorted(checks) or 'no arguments'}, got {sorted(args)}"]
    return [f"{name}: bad value for {k}: {args[k]!r}" for k, ok in checks.items()
            if not ok(args[k])]


def apply(chain, value, value_maps):
    """Run the steps of one chain on a source value."""
    for step in chain:
        if value is None:
            return None
        value = LIBRARY[step["name"]][0](value, step, value_maps)
    return value

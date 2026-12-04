"""
Compare a file with a recipe and classify every difference. Code only, no model.

Risk of each finding:
  compatible    the recipe can load the file as it is
  needs review  loading would lose or hold something until a person looks
  breaking      the recipe cannot read something it needs
"""

from puente import build, recipe, transforms
from puente.profile import detect_dialect, read_rows

RISKS = ["compatible", "needs review", "breaking"]
# Without these, no row can become a ticket.
REQUIRED = {
    "individuals.first_name", "individuals.last_name", "events.event_name",
    "events.event_date", "events.venue", "orders.source_order_ref",
    "orders.order_datetime", "orders.channel", "tickets.source_ticket_ref",
    "tickets.ticket_type", "tickets.price_eur", "tickets.status",
}
CHECKED = {"parse_date", "parse_datetime", "parse_price", "email", "phone_es9"}
MAX_UNREADABLE = 0.05  # a few bad values are normal and are reported row by row
MIN_SHARED_VALUES = 0.5
SIMILAR_ENOUGH = 0.6   # share of a recipe's columns a file needs to look like it


def loaded_fields(column):
    """The target fields of a recipe column whose values are really used."""
    return [field for field, chain in column["targets"].items()
            if chain and chain[-1]["name"] not in ("not_loaded", "read_from_event_name")]


def looks_like(old, new):
    """Could the new column be the old one under another name? Judged by its values."""
    if old["type"] != new["type"]:
        return False
    if old["type"] in ("category", "yes/no"):
        known, here = set(old.get("values", [])), set(new.get("values", []))
        return bool(here) and len(known & here) / len(here) >= MIN_SHARED_VALUES
    if old["type"] == "code":
        return bool(set(old.get("shapes", [])) & set(new.get("shapes", [])))
    return all(old.get(k) == new.get(k) for k in ("formats", "decimal"))


def find_renames(missing, added):
    """Pair columns only when the pairing is the single possible one on both sides."""
    pairs = {}
    for old in missing:
        candidates = [new for new in added if looks_like(old, new)]
        if len(candidates) == 1:
            new = candidates[0]
            if sum(looks_like(other, new) for other in missing) == 1:
                pairs[old["name"]] = new["name"]
    return pairs


def finding(kind, column, risk, detail, **extra):
    return {"kind": kind, "column": column, "risk": risk, "detail": detail, **extra}


def column_findings(connector, here):
    """Missing, new and renamed columns."""
    known = {c["key"]: c for c in connector["fingerprint"]["columns"]}
    present = {c["key"]: c for c in here["columns"]}
    missing = [c for key, c in known.items() if key not in present]
    added = [c for key, c in present.items() if key not in known]
    renames = find_renames(missing, added)
    by_name = {c["source_column"]: c for c in connector["columns"]}

    found = [finding("renamed_column", old, "needs review",
                     f"'{old}' seems to be called '{new}' now", new_name=new)
             for old, new in renames.items()]
    for column in missing:
        name = column["name"]
        if name in renames:
            continue
        fields = loaded_fields(by_name[name])
        if not fields:
            risk, why = "compatible", "it was not loaded"
        elif set(fields) & REQUIRED:
            risk, why = "breaking", "it filled a required field: " + ", ".join(fields)
        else:
            risk, why = "needs review", "it filled " + ", ".join(fields)
        found.append(finding("missing_column", name, risk, f"'{name}' is gone, {why}",
                             fields=fields))
    found += [finding("new_column", c["name"], "compatible",
                      f"'{c['name']}' is new and is not loaded")
              for c in added if c["name"] not in renames.values()]
    return found, renames


def value_findings(connector, source, renames):
    """Values the recipe can no longer read, and category words it does not know."""
    header, rows = read_rows(source)
    in_file = {recipe.column_key(name): name for name in header}
    found = []
    for column in connector["columns"]:
        name = column["source_column"]
        file_name = in_file.get(recipe.column_key(renames.get(name, name)))
        if file_name is None:
            continue
        values_ = recipe.column_values(rows, file_name)
        for field, chain in column["targets"].items():
            step = chain[-1]["name"] if chain else None
            if step in CHECKED and values_:
                unread = [v for v in values_
                          if transforms.apply(chain, v, connector["value_maps"]) is None]
                if len(unread) / len(values_) > MAX_UNREADABLE:
                    found.append(finding(
                        "format_change", name, "breaking",
                        f"{len(unread)} of {len(values_)} values of '{file_name}' cannot be "
                        f"read as {field}, e.g. {unread[0]!r}", field=field))
            if step == "map_values":
                known = set(connector["value_maps"].get(field, {}))
                known |= set(connector.get("held_values", {}).get(field, []))
                new = [v.strip() for v in values_ if v.strip() not in known]
                for word in dict.fromkeys(new):
                    found.append(finding(
                        "new_category", name, "needs review",
                        f"'{file_name}' has a new value {word!r} on {new.count(word)} rows",
                        field=field, value=word, rows=new.count(word)))
    return found


def compare(connector, source):
    """Return {"risk", "findings", "renames"} for a file against a recipe."""
    here = recipe.fingerprint(source)
    found, renames = column_findings(connector, here)
    found += value_findings(connector, source, renames)
    if detect_dialect(source)[1] != connector["fingerprint"]["delimiter"]:
        found.append(finding("separator_change", "(file)", "compatible",
                             "the column separator changed and is detected automatically"))
    risk = max((f["risk"] for f in found), key=RISKS.index, default="compatible")
    return {"risk": risk, "findings": found, "renames": renames}


def closest(source, folder=None):
    """Return (recipe, comparison) of the saved platform this file looks like, or None."""
    here = recipe.fingerprint(source)
    best = None
    for connector in recipe.saved(folder):
        _, renames = column_findings(connector, here)
        known = {c["key"] for c in connector["fingerprint"]["columns"]}
        present = {c["key"] for c in here["columns"]}
        score = (len(known & present) + len(renames)) / len(known)
        if score >= SIMILAR_ENOUGH and (best is None or score > best[0]):
            best = (score, connector)
    return None if best is None else (best[1], compare(best[1], source))


def find(source, folder=None):
    """Return (recipe, comparison) for a file that a recipe fits or resembles, or None."""
    exact = recipe.recognise(source, folder)
    if exact:
        return exact, compare(exact, source)
    return closest(source, folder)

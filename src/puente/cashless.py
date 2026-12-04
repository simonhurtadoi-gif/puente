"""
Load cashless transactions and say whose ticket each one belongs to. Code only.

A transaction belongs to a ticket only if the whole chain holds: wristband, one
activation, a real and valid ticket, used on the day of that ticket. Otherwise it
stays anonymous, with the reason. Nothing is guessed.

Run (from the project folder):
    $env:PYTHONPATH="src"
    .\\.venv\\Scripts\\python.exe -m puente.cashless compile --name festival_cashless
    .\\.venv\\Scripts\\python.exe -m puente.cashless approve festival_cashless --by "Your name"
    .\\.venv\\Scripts\\python.exe -m puente.cashless run festival_cashless
"""

import argparse
import csv
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path

from puente import cashless_recipe as cr
from puente import keys, llm, recipe, transforms
from puente.build import load_warehouse
from puente.profile import read_rows
from puente.report import table
from puente.validate import check, repeated

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "data" / "source"
TRANSACTIONS = SOURCE / "cashless_transactions.csv"
ACTIVATIONS = SOURCE / "cashless_activations.csv"
WAREHOUSE = ROOT / "data" / "target"
OUTPUT = ROOT / "output" / "cashless"

NIGHT_ENDS = timedelta(hours=6)  # a sale at 2 in the morning belongs to the day before
ZERO = Decimal("0.00")


def read_transactions(connector, path):
    """Return (rows read, repeated rows, rows that cannot be read)."""
    rows, repeats, held, seen = [], [], [], {}
    for number, raw in enumerate(read_rows(path)[1]):
        record = {field: transforms.apply(plan["chain"], raw[plan["column"]] or "",
                                          connector["value_maps"])
                  for field, plan in connector["fields"].items()}
        missing = [f for f in cr.REQUIRED if record.get(f) in (None, "")]
        reference = record.get("source_transaction_ref")
        if missing:
            held.append((number, f"cannot read {', '.join(missing)}"))
        elif reference in seen:
            if seen[reference] == raw:
                repeats.append(number)
            else:
                held.append((number, "same operation number, different content"))
        else:
            seen[reference] = raw
            rows.append(record)
    return rows, repeats, held


def read_activations(connector, path):
    """{wristband: set of ticket codes it was activated against}"""
    first, second = connector["join_plan"]
    wristband = first["to"].partition(".")[2]
    code = second["from"].partition(".")[2]
    key_band = cr.COMPARISONS[first["compare"]]
    key_code = cr.COMPARISONS[second["compare"]]
    found = defaultdict(set)
    for row in read_rows(path)[1]:
        if key_band(row[wristband]):
            found[key_band(row[wristband])].add(key_code(row[code]))
    return found


def festival_day(time_text):
    return (datetime.strptime(time_text, "%Y-%m-%d %H:%M") - NIGHT_ENDS).date().isoformat()


def assign(connector, rows, activations, warehouse):
    """Return ({wristband: ticket row}, {wristband: why it stays anonymous})."""
    second = connector["join_plan"][1]
    column = second["to"].partition(".")[2]
    key = cr.COMPARISONS[second["compare"]]
    tickets = defaultdict(list)
    for ticket in warehouse["tickets"]:
        tickets[key(ticket[column])].append(ticket)
    event_day = {e["event_id"]: e["event_date"] for e in warehouse["events"]}
    times = defaultdict(list)
    for row in rows:
        times[row["wristband_uid"]].append(row["transaction_time"])

    linked, anonymous = {}, {}
    for band, used in times.items():
        codes = activations.get(band, set())
        found = tickets.get(next(iter(codes)), []) if len(codes) == 1 else []
        if not codes:
            anonymous[band] = "never activated"
        elif len(codes) > 1:
            anonymous[band] = "activated against different tickets"
        elif len(found) != 1:
            anonymous[band] = "ticket code not found"
        elif found[0]["status"] != "valid":
            anonymous[band] = "ticket was refunded"
        elif any(festival_day(t) != event_day[found[0]["event_id"]] for t in used):
            anonymous[band] = "ticket is for another day"
        else:
            linked[band] = found[0]

    # Two wristbands on one ticket are fine only if one stopped before the other began.
    wearing = defaultdict(list)
    for band, ticket in linked.items():
        wearing[ticket["ticket_id"]].append((min(times[band]), max(times[band]), band))
    for periods in wearing.values():
        periods.sort()
        latest, clash = "", False
        for start, end, _ in periods:
            clash = clash or start <= latest
            latest = max(latest, end)
        if clash:
            for _, _, band in periods:
                del linked[band]
                anonymous[band] = "two wristbands used the same ticket at the same time"
    return linked, anonymous


def build(schema, rows, linked):
    obj = schema["objects"]["transactions"]
    new = []
    ordered = sorted(rows, key=lambda r: (r["transaction_time"], r["source_transaction_ref"]))
    for number, row in enumerate(ordered, start=1):
        ticket = linked.get(row["wristband_uid"])
        values = {**row, "transaction_id": obj["id_format"].format(number),
                  "ticket_id": ticket["ticket_id"] if ticket else "",
                  "bar": row.get("bar") or "", "amount_eur": str(row["amount_eur"])}
        new.append({field: values[field] for field in obj["fields"]})
    return new


def money(rows):
    return sum((Decimal(r["amount_eur"]) for r in rows), ZERO)


def spending(new_rows, anonymous, warehouse):
    """Who the purchases belong to. Top-ups are money loaded, not money spent."""
    order_of = {t["ticket_id"]: t["order_id"] for t in warehouse["tickets"]}
    tickets_in = Counter(t["order_id"] for t in warehouse["tickets"])
    groups = defaultdict(list)
    for row in new_rows:
        if row["kind"] != "purchase":
            continue
        if not row["ticket_id"]:
            groups[anonymous[row["wristband_uid"]]].append(row)
        elif tickets_in[order_of[row["ticket_id"]]] == 1:
            groups["assigned, buyer bought one ticket"].append(row)
        else:
            groups["assigned, buyer bought several tickets"].append(row)
    return {name: {"transactions": len(found), "eur": money(found)}
            for name, found in sorted(groups.items())}


def validate(schema, rows, repeats, held, new_rows, warehouse, source_rows):
    pattern = schema["objects"]["transactions"]["id_format"].split("{")[0]
    known = {t["ticket_id"] for t in warehouse["tickets"]}
    accounted = len(new_rows) + len(repeats) + len(held)
    total = sum((r["amount_eur"] for r in rows), ZERO)
    return [
        check("transaction IDs are unique",
              repeated(r["transaction_id"] for r in new_rows)),
        check(f"transaction IDs start with {pattern}",
              [r["transaction_id"] for r in new_rows
               if not r["transaction_id"].startswith(pattern)]),
        check("every assigned transaction points to an existing ticket",
              [r["ticket_id"] for r in new_rows
               if r["ticket_id"] and r["ticket_id"] not in known]),
        check("every source row is loaded, a repeat or held back",
              [] if accounted == source_rows else [f"{accounted} of {source_rows}"]),
        check("loaded money matches the source rows",
              [] if money(new_rows) == total else [f"{money(new_rows)} != {total}"]),
    ]


def share(part, whole):
    return f"{100 * part / whole:.1f}%" if whole else "n/a"


def report(connector, result):
    total = sum((g["eur"] for g in result["spending"].values()), ZERO)
    assigned = sum((g["eur"] for name, g in result["spending"].items()
                    if name.startswith("assigned")), ZERO)
    lines = [
        f"# Cashless load: {connector['name']}", "",
        f"Source rows: {result['source_rows']}. Loaded: {result['loaded']}. "
        f"Repeated rows removed: {result['repeats']}. Held back: {len(result['held'])}.",
        "Model calls: 0.", "",
        "## Whose spending it is", "",
        f"Purchases: {total} EUR. Linked to a ticket: {assigned} EUR "
        f"({share(assigned, total)}). Anonymous: {total - assigned} EUR "
        f"({share(total - assigned, total)}).", "",
        table(["group", "purchases", "EUR", "share"],
              [[name, g["transactions"], g["eur"], share(g["eur"], total)]
               for name, g in result["spending"].items()]), "",
        "A linked purchase belongs to a ticket. The warehouse knows who bought the ticket, "
        "not who wore it: when the buyer bought several tickets, the spending may be a "
        "companion's.", "",
        "## Checks", "",
        table(["check", "result"],
              [[c["check"], "passed" if c["passed"] else f"FAILED: {c['detail']}"]
               for c in result["checks"]]),
    ]
    if result["held"]:
        lines += ["", "## Rows held back", "",
                  table(["row", "reason"], [[n + 2, why] for n, why in result["held"][:50]])]
    return "\n".join(lines) + "\n"


def write_csv(path, fields, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fields)
        writer.writeheader()
        writer.writerows(rows)


def run(connector, transactions=TRANSACTIONS, activations=ACTIVATIONS,
        warehouse_folder=WAREHOUSE, output=OUTPUT):
    """Build the transactions load file, the list of unknown wristbands and a report."""
    cr.check_files(connector, transactions, activations)
    schema = cr.full_model()
    base = {**schema, "objects": {k: v for k, v in schema["objects"].items()
                                  if k != "transactions"}}
    warehouse = load_warehouse(base, warehouse_folder)
    calls_before = llm.calls
    rows, repeats, held = read_transactions(connector, transactions)
    linked, anonymous = assign(connector, rows,
                               read_activations(connector, activations), warehouse)
    new_rows = build(schema, rows, linked)
    source_rows = len(read_rows(transactions)[1])
    result = {
        "source_rows": source_rows, "loaded": len(new_rows), "repeats": len(repeats),
        "held": held, "rows": new_rows, "anonymous": anonymous,
        "spending": spending(new_rows, anonymous, warehouse),
        "checks": validate(schema, rows, repeats, held, new_rows, warehouse, source_rows),
        "model_calls": llm.calls - calls_before,
    }
    output = Path(output)
    write_csv(output / "load" / "transactions.csv",
              list(schema["objects"]["transactions"]["fields"]), new_rows)
    per_band = defaultdict(list)
    for row in new_rows:
        if not row["ticket_id"]:
            per_band[row["wristband_uid"]].append(row)
    write_csv(output / "anonymous_wristbands.csv",
              ["wristband_uid", "reason", "transactions", "purchases_eur"],
              [{"wristband_uid": band, "reason": anonymous[band], "transactions": len(found),
                "purchases_eur": money(r for r in found if r["kind"] == "purchase")}
               for band, found in sorted(per_band.items())])
    (output / "report.md").write_text(report(connector, result), encoding="utf-8")
    return result


def print_result(connector, result, output):
    print(report(connector, result))
    print(f"Files written to {output}")


def print_recipe(connector):
    print(f"Cashless recipe: {connector['name']} (version {connector['meta']['version']})")
    for field, plan in connector["fields"].items():
        print(f"  {plan['column']}  ->  transactions.{field}   {plan['reason']}")
    for link in connector["join_plan"]:
        print(f"  join: {link['from']} -> {link['to']}  "
              f"[compared as {link['compare']}, {link['share']:.0%} match]  {link['reason']}")
    for word, kind in connector["value_maps"]["transactions.kind"].items():
        print(f"  word: {word} -> {kind}")


def draft_path(name):
    return cr.DRAFTS / f"cashless_{name}.json"


def main():
    parser = argparse.ArgumentParser(description="Cashless transactions.")
    commands = parser.add_subparsers(dest="command", required=True)
    for command, text in (("compile", "ask the model for a draft recipe and try it"),
                          ("run", "load the files with an approved recipe")):
        sub = commands.add_parser(command, help=text)
        if command == "compile":
            sub.add_argument("--name", required=True)
        else:
            sub.add_argument("name")
        sub.add_argument("--transactions", type=Path, default=TRANSACTIONS)
        sub.add_argument("--activations", type=Path, default=ACTIVATIONS)
        sub.add_argument("--warehouse", type=Path, default=WAREHOUSE)
        sub.add_argument("--output", type=Path, default=OUTPUT)
    approve = commands.add_parser("approve", help="save a reviewed draft")
    approve.add_argument("name")
    approve.add_argument("--by", required=True, help="who approves it")
    args = parser.parse_args()

    if args.command == "approve":
        path = draft_path(args.name)
        saved = cr.approve(recipe.read(path), args.by)
        path.unlink()
        print(f"Approved: {saved['name']} v{saved['meta']['version']}")
        return
    if args.command == "compile":
        tickets = load_warehouse(keys.load_schema(), args.warehouse)["tickets"]
        connector = cr.compile_recipe(args.transactions, args.activations, args.name, tickets)
        recipe.write(connector, draft_path(args.name))
        print_recipe(connector)
        output = ROOT / "output" / "drafts" / f"cashless_{args.name}_trial"
        print("\nTrial run, nothing approved yet:\n")
    else:
        path = cr.RECIPES / f"{args.name}.json"
        if not path.exists():
            parser.exit(1, f"No approved recipe called {args.name}. Compile and approve it.\n")
        connector, output = recipe.read(path), args.output
        print_recipe(connector)
    result = run(connector, args.transactions, args.activations, args.warehouse, output)
    print_result(connector, result, output)
    if args.command == "compile":
        print(f"Approve with: python -m puente.cashless approve {args.name} --by \"Your name\"")


if __name__ == "__main__":
    main()

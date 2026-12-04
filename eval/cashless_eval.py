"""
Measure cashless attribution against data/ground_truth/cashless/. The recipe is
drafted and run from a temporary folder; nothing is approved for you.

Also runs a naive join (first activation wins, no rules) to see what the rules buy.

Run:  python eval/cashless_eval.py            (uses cached model answers)
      python eval/cashless_eval.py --fresh    (asks the model again; costs a few cents)
"""

import csv
import sys
import tempfile
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

from recipes import log_lines, model_use

from puente import cashless, keys, llm
from puente import cashless_recipe as cr
from puente.build import load_warehouse
from puente.profile import read_rows

ROOT = Path(__file__).resolve().parent.parent
TRUTH = ROOT / "data" / "ground_truth" / "cashless" / "transactions_truth.csv"
ZERO = Decimal("0.00")


def load_truth():
    with open(TRUTH, encoding="utf-8", newline="") as f:
        return {row["operation_id"]: row for row in csv.DictReader(f)}


def judge(purchases, ticket_of, truth, tickets):
    """Sort purchase money into right ticket, right buyer only, wrong and anonymous."""
    by_ref = {t["source_ticket_ref"]: t for t in tickets}
    by_id = {t["ticket_id"]: t for t in tickets}
    groups = defaultdict(lambda: defaultdict(lambda: ZERO))
    for row in purchases:
        known = truth[row["source_transaction_ref"]]
        real = by_ref[known["true_ticket_ref"]]
        given = ticket_of(row)
        if not given:
            verdict = "anonymous"
        elif given == real["ticket_id"]:
            verdict = "right ticket"
        elif by_id[given]["individual_id"] == real["individual_id"]:
            verdict = "wrong ticket, right buyer"
        else:
            verdict = "WRONG person"
        groups[known["case"]][verdict] += Decimal(row["amount_eur"])
    return groups


def totals(groups):
    result = defaultdict(lambda: ZERO)
    for verdicts in groups.values():
        for verdict, eur in verdicts.items():
            result[verdict] += eur
    return result


def show(title, groups):
    found = totals(groups)
    spend = sum(found.values(), ZERO)
    print(f"\n== {title}: {spend} EUR of purchases")
    for verdict in ("right ticket", "wrong ticket, right buyer", "WRONG person", "anonymous"):
        print(f"  {verdict}: {found[verdict]} EUR ({cashless.share(found[verdict], spend)})")


def main():
    truth = load_truth()
    tickets = load_warehouse(keys.load_schema(), cashless.WAREHOUSE)["tickets"]
    with tempfile.TemporaryDirectory() as temporary:
        cache = llm.CACHE_DIR
        if "--fresh" in sys.argv:
            llm.CACHE_DIR = Path(temporary) / "empty_cache"
        before = len(log_lines())
        connector = cr.compile_recipe(cashless.TRANSACTIONS, cashless.ACTIVATIONS,
                                      "festival_cashless", tickets)
        print(f"compile, model: {model_use(log_lines()[before:])}")
        for link in connector["join_plan"]:
            print(f"  join {link['from']} -> {link['to']}: {link['compare']}, "
                  f"{link['share']:.1%}")
        print(f"  words: {connector['value_maps']['transactions.kind']}")
        llm.CACHE_DIR = cache

        before = len(log_lines())
        result = cashless.run(connector, output=Path(temporary) / "out")
        print(f"load, model: {model_use(log_lines()[before:])}, "
              f"{result['model_calls']} calls")
        passed = sum(c["passed"] for c in result["checks"])
        print(f"  loaded {result['loaded']}, repeats {result['repeats']}, "
              f"held {len(result['held'])}, checks {passed} of {len(result['checks'])}")

    purchases = [r for r in result["rows"] if r["kind"] == "purchase"]
    judged = judge(purchases, lambda r: r["ticket_id"], truth, tickets)
    show("Puente", judged)
    print("\n  by planted case (EUR)")
    for case, verdicts in sorted(judged.items()):
        print(f"    {case}: " + ", ".join(f"{v} {e}" for v, e in sorted(verdicts.items())))

    # The naive join: whatever the first activation row says, if the ticket exists.
    second = connector["join_plan"][1]
    key = cr.COMPARISONS[second["compare"]]
    ticket_ids = {key(t["source_ticket_ref"]): t["ticket_id"] for t in tickets}
    uid, code = (connector["join_plan"][0]["to"].partition(".")[2],
                 second["from"].partition(".")[2])
    first = {}
    for row in read_rows(cashless.ACTIVATIONS)[1]:
        first.setdefault(key(row[uid]), ticket_ids.get(key(row[code])))
    show("Naive join, no rules",
         judge(purchases, lambda r: first.get(r["wristband_uid"]), truth, tickets))


if __name__ == "__main__":
    main()

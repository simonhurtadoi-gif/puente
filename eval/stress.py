"""
Stress test for person matching: existing people who come back with changed contacts.

The sample export contains nobody who changed both email and phone, so this builds
such buyers from the warehouse. It does not read data/ground_truth.

Run:  python eval/stress.py            (rules only, free)
      python eval/stress.py --model    (also asks the model about the doubtful ones)
"""

import random
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from puente import normalize as n  # noqa: E402
from puente import people  # noqa: E402
from puente.profile import read_rows  # noqa: E402

SEED = 7
PER_SCENARIO = 100


def new_phone(rng):
    return "6" + "".join(str(rng.randint(0, 9)) for _ in range(8))


def one_digit_off(phone, rng):
    position = rng.randrange(1, 9)
    digit = rng.choice([d for d in "0123456789" if d != phone[position]])
    return phone[:position] + digit + phone[position + 1:]


def buyer(key, person, email, phone):
    name = f"{person['first_name']} {person['last_name']}"
    return {"key": key, "rows": [], "names": [name], "name_keys": [n.name_key(name)],
            "emails": [email], "email_keys": [n.email_key(email)], "phones": [phone]}


def scenarios(individuals, rng):
    """Yield (scenario, buyer, the ID the buyer really is)."""
    numbered = [p for p in individuals
                if len(re.findall(r"\d", p["email"].split("@")[0])) >= 2]
    for i, p in enumerate(rng.sample(numbered, PER_SCENARIO)):
        user, domain = p["email"].split("@")
        other = "example.org" if domain != "example.org" else "example.net"
        yield "same email user, new domain and phone", buyer(
            f"A{i:03d}", p, f"{user}@{other}", new_phone(rng)), p["individual_id"]
    for i, p in enumerate(rng.sample(individuals, PER_SCENARIO)):
        yield "phone with one wrong digit, new email", buyer(
            f"B{i:03d}", p, f"changed{i}@example.org", one_digit_off(p["phone"], rng)
        ), p["individual_id"]
    for i, p in enumerate(rng.sample(individuals, PER_SCENARIO)):
        yield "email and phone both completely new", buyer(
            f"C{i:03d}", p, f"fresh{i}@example.org", new_phone(rng)), p["individual_id"]


def main():
    use_model = "--model" in sys.argv
    _, individuals = read_rows(ROOT / "data" / "target" / "individuals.csv")
    index = people.index_warehouse(individuals)
    results, cases, truth = {}, [], {}

    for scenario, person, true_id in scenarios(individuals, random.Random(SEED)):
        method, found, _, candidates = people.decide(person, index)
        shortlist = people.closest(candidates, person)
        count = results.setdefault(scenario, {"merged": 0, "offered": 0, "missed": 0,
                                              "model_right": 0, "model_wrong": 0})
        if found and found["individual_id"] == true_id:
            count["merged"] += 1
        elif method == "doubtful" and true_id in [p["individual_id"] for p in shortlist]:
            count["offered"] += 1
        else:
            count["missed"] += 1
        if method == "doubtful":
            cases.append(people.case_for_model(person, shortlist, len(candidates)))
            truth[person["key"]] = (scenario, true_id)

    if use_model:
        for key, answer in people.ask_model(cases).items():
            scenario, true_id = truth[key]
            if answer["candidate_id"] != "none" and answer["confidence"] >= people.MIN_CONFIDENCE:
                right = answer["candidate_id"] == true_id
                results[scenario]["model_right" if right else "model_wrong"] += 1

    print(f"STRESS TEST ({PER_SCENARIO} existing people per scenario)")
    for scenario, c in results.items():
        print(f"\n{scenario}")
        print(f"   merged by rules: {c['merged']} | offered for judgement: {c['offered']} "
              f"| treated as new without a flag: {c['missed']}")
        if use_model:
            print(f"   merged by the model: {c['model_right']} right, {c['model_wrong']} wrong")


if __name__ == "__main__":
    main()

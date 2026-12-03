# Evaluation results

All data is synthetic and person names are invented. Reproduce with:

```
python -m puente.run --approve-mapping     (with PYTHONPATH=src)
python eval/evaluate.py
python eval/stress.py --model
```

## Quality on the sample export

2,212 rows, one run, one source file.

| Measure | Result |
| --- | --- |
| Mapping: columns exactly right | 14 of 15 (93%) |
| Mapping: field precision / recall | 15 of 17 (88%) / 15 of 15 (100%) |
| Rows with the right event | 2,191 of 2,191 |
| New events found | 3 of 3 |
| Merges with existing people: precision | 1,006 of 1,006 rows |
| Existing people: recall | 1,006 of 1,006 rows |
| New people grouped exactly right | 493 of 493 |
| Exact duplicate rows removed | 21 of 21, and no other row |

**Read the 100% figures with care.** The problems planted in this data (case, spaces,
Gmail dots, phone formats, name order, missing accents) are the ones the rules were
written to handle. Nobody in it changed both email and phone, and nothing has typos.
Real data will score lower.

## Where it failed

### Mapping: one partial column

`Evento` was expected to fill `events.event_name`. The model also proposed
`events.series` and `events.artist`. Arguably reasonable, still counted as partial.

### Review list: 433 false alarms

No row was matched wrongly. The worst problem was the list a human has to check:
every new person who shared a name with someone in the warehouse was flagged.
Ten of those flags (all wrong):

| Buyer | Flagged as possibly being | Why it is noise |
| --- | --- | --- |
| Korvin Smorth, korvin.smorth73@protonmail.com | Korvin Smorth, korvin.smorth83@gmail.com | other email, other phone |
| Seldo Dralt, seldo.dralt51@gmail.com | Seldo Dralt, seldo.dralt@gmail.com | other email, other phone |
| Quira Ravessi Vexol, quira.ravessivexol@yahoo.es | Quira Vexol, quira.vexol@outlook.com | one surname differs |
| Tavin Fosk, tavin.fosk74@gmail.com | Tavin Fosk Ostiva, tavin.foskostiva@gmail.com | one surname differs |
| Èlvan Ostiva Lóvek, elvan.ostivalovek50@yahoo.es | Èlvan Ostiva, elvan.ostiva@yahoo.es | one surname differs |
| Jovik Cozta, jovik.cozta75@hotmail.com | Jovik Cozta Lóvek, jovik.coztalovek18@protonmail.com | one surname differs |
| Pavra Sánvex Ferváldez, pavra.sanvexfervaldez@gmail.com | Pavra Ferváldez, pavra.fervaldez@gmail.com | one surname differs |
| Jovik Garvía, jovik.garvia57@hotmail.com | Jovik Garvía, jovik.garvia88@hotmail.com | other email, other phone |
| Odrés Garvía, odres.garvia@gmail.com | Odrés Garvía, odres.garvia22@gmail.com | other email, other phone |
| Vúlia Nambrel Sánvex, vulia.nambrelsanvex@gmail.com | Vúlia Sánvex, vulia.sanvex80@gmail.com | one surname differs |

## Improvement: an equal name alone is not a doubt

A namesake is now flagged and sent to the model only with a second clue: a phone one
digit (or one swap) away, or the same email user with two or more digits on another
domain. Other namesakes are listed in `namesakes.csv` without being flagged.

| On the sample export | Before | After |
| --- | --- | --- |
| New buyers flagged for review | 433 | 1 |
| Flags pointing to the right person | 0 | 0 |
| Buyers sent to the model | 433 | 1 |
| Buyers merged by the model | 0 | 0 |
| Precision and recall of merges | 100% / 100% | 100% / 100% |

### What it costs: stress test

The sample cannot show what the stricter rule loses, so `eval/stress.py` builds
returning customers from the warehouse, 100 per scenario. "Flagged" means the right
person was offered for judgement.

| Existing person comes back with | Flagged before | Flagged after |
| --- | --- | --- |
| same numbered email user, new domain and phone | 100 | 100 |
| phone with one wrong digit, new email | 97 | 100 |
| email and phone both completely new | 100 | **0** |

- The first two rows match the new clues by construction. They show the rule works
  as written, not how often real customers look like this.
- The third row is the price: these people are no longer flagged. Their names are
  still in `namesakes.csv`, among all the other namesakes. Before, they were also
  buried among false alarms.
- The first version of the improvement caught only 48 of 100 in the first row: Gmail
  keys have no dots and other domains keep them. The stress test found the bug.

## What the model step is worth

In these measurements the matching model did not merge anyone: not on the 433 doubtful
buyers before, and not on any stress scenario, before or after. On the sample export
that was correct. In the stress test it means it did not recover people who were the
same. As configured (name, contact details, confidence of at least 0.8) the step adds
nothing the rules do not already do. The test emails use a placeholder domain, which
may have made the model more suspicious.

Next steps worth testing: give the model evidence the rules cannot weigh (purchase
history, city), measure it on labelled real cases, or remove the step.

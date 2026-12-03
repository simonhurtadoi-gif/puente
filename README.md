# Puente

Puente takes a ticketing export from a second platform and turns it into load-ready
files for a data model with linked IDs: person, event, order and ticket. A model
proposes how the columns map, a human approves, and deterministic code does the rest.

![Results screen of the app](docs/app-results.jpg)

## The problem

At a music festival where I worked with data, the warehouse had separate unique IDs
for people, events, orders and tickets. A second ticketing platform exported the same
kind of information with a completely different structure.

Loading it meant creating the event IDs first, then matching or creating each person,
then the orders, then the tickets, re-uploading at every step. It ended as a
provisional FTP load into a side table of the email marketing tool, invisible to the
customer data platform and to the dashboards.

The hard part was not an API. It was two data architectures that do not line up.

All data in this repository is synthetic, and person names are invented words.

## Demo in 3 steps

Tested with Python 3.15 on Windows (PowerShell). You need an Anthropic API key.

**1. Install**

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env    # then paste your key after ANTHROPIC_API_KEY=
```

**2. Start the app**

```powershell
.\.venv\Scripts\python.exe -m streamlit run app.py
```

**3. In the browser:** tick *Use the sample export*, propose the mapping, review it,
approve it, run, and download the load files and the report.

![Reviewing the proposed mapping](docs/app-review.jpg)

A first run on the sample costs a few US cents. Model answers are cached on disk, so
running it again costs nothing.

### From the terminal

```powershell
$env:PYTHONPATH="src"
.\.venv\Scripts\python.exe -m puente.run                      # shows the mapping, builds nothing
.\.venv\Scripts\python.exe -m puente.run --approve-mapping    # "I have reviewed it"
.\.venv\Scripts\python.exe eval\evaluate.py                   # measure against the correct answers
.\.venv\Scripts\python.exe eval\stress.py                     # returning customers with changed contacts
.\.venv\Scripts\python.exe -m pytest -q
```

## Architecture

```
CSV export
  -> profile      type, examples, empty rate and formats of each column
  -> mapping      model proposes column -> target field, with confidence and reason
  -> HUMAN        reviews, edits and approves
  -> normalize    emails, phones, names, dates, prices, categories
  -> keys         load order computed from the foreign keys in the schema
  -> resolve      which events and people already exist
  -> build        new IDs, one CSV per object, crosswalk from source rows to new IDs
  -> validate     references, duplicates, row counts, revenue
  -> report       what was created, merged, held back, and what to review
```

| File | What it does |
| --- | --- |
| `src/puente/profile.py` | Describes the source columns |
| `src/puente/llm.py` | The only place that calls a model: cache, log, checked JSON |
| `src/puente/mapping.py` | Mapping proposal |
| `src/puente/normalize.py`, `records.py` | Cleaning, and reading the CSV through the mapping |
| `src/puente/keys.py` | Topological sort of the schema |
| `src/puente/events.py`, `people.py`, `resolve.py` | Matching |
| `src/puente/build.py`, `validate.py`, `report.py`, `run.py` | Output |
| `app.py` | Streamlit interface |
| `eval/` | Measurement; `evaluate.py` is the only code that reads the correct answers |
| `schema/target_schema.json` | The target model |

## Design decisions

- **A model only where meaning has to be understood:** proposing the mapping and
  judging doubtful person matches. IDs, key order, joins and counts are plain code.
- **Nothing is built from an unapproved mapping.** In the app, changing a choice after
  approving revokes the approval.
- **The load order comes from the schema.** `keys.py` sorts the foreign keys. A broken
  reference or a loop is an error.
- **Every model call is cached, logged and checked.** An invalid answer is retried
  once; after that the case stays unresolved.
- **A duplicate is better than a wrong merge.** People are merged on exact email, or
  same phone and similar name. An equal name alone is not evidence.
- **Nothing is dropped silently.** Every source row ends up as a ticket, a removed
  exact duplicate, or a held-back row with its reason.

### What is sent to the model

The mapping call receives the target schema and a column profile, which includes a few
example values and the values of low-variety columns. The matching call receives the
contact details of a doubtful buyer and of the candidate records. With real data both
are personal data.

## Measured results

Sample export: 2,212 rows. Details and method in [eval/results.md](eval/results.md).

| Measure | Result |
| --- | --- |
| Columns mapped exactly right | 14 of 15 |
| Rows assigned to the right event | 2,191 of 2,191 |
| Precision of merges with existing people | 1,006 of 1,006 rows |
| Recall of existing people | 1,006 of 1,006 rows |
| New people grouped exactly right | 493 of 493 |
| Exact duplicate rows removed | 21 of 21 |

**The 100% figures need context.** The data is synthetic, and the problems planted in
it are the ones the rules handle. Nobody in it changed both email and phone, and there
are no typos. Expect lower numbers on real data. These figures also say nothing about
the choices made by convention, listed below.

## What failed

- **Channel did not fit the model.** In 336 of 1,100 orders, tickets of the same order
  had different sales channels, but the target stores one channel per order. Holding
  them back left 973 rows unloaded. They now take the most frequent channel (172
  orders) or, on a tie, the first row's (164). That is a convention, not a fact, and
  every case is listed for review. Neither the profile nor the mapping caught this; it
  only appeared when orders were built.
- **433 false alarms.** Every new person who shared a name with someone was flagged for
  review, and none of those flags was right. Requiring a second clue cut the list to 1.
  The price, measured with a stress test: someone who changes both email and phone is
  no longer flagged (0 of 100, before 100 of 100), only listed among namesakes.
- **The matching model added nothing.** It merged nobody, not on the sample and not in
  the stress test, where the buyers really were existing people. As configured, the
  rules do all the useful work.
- **The stress test caught my own bug:** the first version of the new rule found only
  48 of 100 cases because of how Gmail dots were compared.
- **A metric was wrong before the code was.** The first duplicate measurement said 12
  of 21 because it required removing a particular copy of two identical rows.

## Limitations

- The category words (`Anticipada`, `Devuelto`, `Taquilla`...) are fixed rules for this
  platform. Other words would hold those rows back until added.
- The target has no app channel, so `App` is loaded as `web`.
- The first word of a name is taken as the first name.
- A new kind of object in the schema would be ordered automatically, but needs its own
  builder.
- Existing people who bought with a new email or phone are listed, not updated.

## What I would do next

1. Test on a real export with labelled matches.
2. Give the matching model evidence the rules cannot weigh, such as purchase history,
   and remove the step if it still does not help.
3. Propose the category translations with the mapping, so a new platform needs
   approval instead of code.
4. Let the target model keep the channel per ticket.

---

Built with Claude Code.

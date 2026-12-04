# Puente

> v1. Recipes are included: the model writes a reviewed connector once and code runs it. Further work continues on the recipes branch.

Puente takes a ticketing export from a second platform and turns it into load-ready
files for a data model with linked IDs: person, event, order and ticket. A model
proposes how the columns map, a human approves, and deterministic code does the rest.

![Results screen of the app](docs/app-results.jpg)

## The problem

I worked with data at a music promoter that started with a single festival and now
also runs other festivals and events. The main festival sold through a ticketing
platform that was connected to a data architecture built in Salesforce, with separate
unique IDs for people, events, orders and tickets. Another festival, for various
reasons, ended up selling through a different platform, which exported the same kind
of information with a completely different structure.

This matters because many companies keep their customer data in a CRM and work from
it: email marketing, social media campaigns, new contacts and sales dashboards. A
source that is not integrated has to be looked at on its own, so KPIs across events
become very hard to build. Any promoter with more than one ticketing platform in its
portfolio can end up here.

Loading that second export meant creating the event IDs first, then matching or creating each person,
then the orders, then the tickets, re-uploading at every step. It ended as a
provisional FTP load into a side table of the email marketing tool, invisible to the
customer data platform and to the dashboards.

The hard part was not an API. It was two data architectures that do not line up.
Puente works on that part: it does not connect to Salesforce or any other system, it
prepares the files to load.

All data in this repository is synthetic, and person names are invented words.

## Recipes: the model writes the connector once, code runs it

The first time a platform shows up, a model proposes what its columns and category
words mean. Code turns that into a recipe in `recipes/<platform>.json`, a person tries
it and approves it, and from then on files of that platform load with no model at all.

- A recipe is data, not code. It can only use transformations from a closed library
  (`transforms.py`); anything else is rejected.
- The platform is recognised from the columns and separator of the file.
- If the format changes, code finds and grades each difference (compatible, needs
  review, breaking). Only what changed is patched, a person approves it, and the old
  version is kept in `recipes/history/`.

## Discovering the target model

The target model does not have to be written by hand. Code reads the warehouse tables
and gathers facts (unique columns, ID formats, which columns contain the values of
others). A model says which column is the key, which overlaps are real relationships
and what each field means. Code checks the answer against the data, and a person
approves it. The hand-written `schema/target_schema.json` stays the default.

```powershell
$env:PYTHONPATH="src"
.\.venv\Scripts\python.exe -m puente.discover
.\.venv\Scripts\python.exe -m puente.discover --approve --by "Your name"
$env:PUENTE_SCHEMA="schema/discovered_schema.json"    # use it from now on
```

## Cashless: whose spending is it

A cashless system records one row per top-up or purchase of a wristband. To reach a
person, Puente follows wristband, activation, ticket, buyer. A model proposes once
which columns join the two files to the tickets and what the category words mean,
code checks how many values really match, and a person approves the recipe.

Spending stays anonymous, with the reason, when the wristband was never activated, was
activated against two tickets, or its ticket does not exist, was refunded or is for
another day, and when two wristbands use one ticket at the same time. The extra object,
`transactions`, lives in `schema/cashless_schema.json`. Command line only.

```powershell
$env:PYTHONPATH="src"
.\.venv\Scripts\python.exe -m puente.cashless compile --name festival_cashless
.\.venv\Scripts\python.exe -m puente.cashless approve festival_cashless --by "Your name"
.\.venv\Scripts\python.exe -m puente.cashless run festival_cashless
.\.venv\Scripts\python.exe eval\cashless_eval.py
```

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

**3. In the browser:** tick *Use the sample export*, propose the mapping, review it
and the category translations, approve, run, and download the load files and the report.

Then save it as a recipe: try it on the file and approve it with your name. Uploading
the same file again loads it with no model. Upload
`data/source/ticketera_b_export_v2.csv` to see a changed format being detected and
patched.

To try a second platform with another structure, upload
`data/source/ticketera_c_export.csv` instead. It also asks you to translate unknown
category words and to decide the events the rules cannot settle.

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

# the second platform, kept in its own output folder
.\.venv\Scripts\python.exe -m puente.run --source data/source/ticketera_c_export.csv --source-system ticketera_c --output output/ticketera_c --approve-mapping
.\.venv\Scripts\python.exe eval\evaluate.py ticketera_c

# recipes (compile and patch ask the model; run never does)
.\.venv\Scripts\python.exe -m puente.connect compile data/source/ticketera_b_export.csv --source-system ticketera_b
.\.venv\Scripts\python.exe -m puente.connect approve ticketera_b --by "Your name"
.\.venv\Scripts\python.exe -m puente.connect run data/source/ticketera_b_export.csv
.\.venv\Scripts\python.exe -m puente.connect patch data/source/ticketera_b_export_v2.csv
.\.venv\Scripts\python.exe -m puente.connect approve-patch ticketera_b --by "Your name" --constant orders.channel=web
.\.venv\Scripts\python.exe eval\recipes.py
.\.venv\Scripts\python.exe eval\drift_eval.py
```

## Architecture

```
CSV export
  -> profile      type, examples, empty rate and formats of each column
  -> mapping      model proposes column -> target field, with confidence and reason
  -> values       category words -> allowed values; a model only for unknown words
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
| `src/puente/mapping.py`, `values.py` | Proposals: column mapping and category translations |
| `src/puente/normalize.py`, `records.py` | Cleaning, and reading the CSV through the mapping |
| `src/puente/transforms.py`, `recipe.py` | The closed library, and recipes |
| `src/puente/drift.py`, `patch.py` | Format changes: detection by code, patch proposal |
| `src/puente/connect.py` | Recipe commands |
| `src/puente/evidence.py`, `discover.py` | Discover the target model from the warehouse |
| `src/puente/cashless_recipe.py`, `cashless.py` | Cashless: join plan, and attribution by code |
| `src/puente/keys.py` | Topological sort of the schema |
| `src/puente/events.py`, `people.py`, `resolve.py` | Matching |
| `src/puente/build.py`, `validate.py`, `report.py`, `run.py` | Output |
| `app.py`, `ui_recipes.py`, `ui_results.py` | Streamlit interface |
| `eval/` | Measurement; `evaluate.py` is the only code that reads the correct answers |
| `schema/target_schema.json` | The target model |

## Design decisions

- **A model only where meaning has to be understood:** proposing the mapping,
  translating category words the rules do not know, and judging doubtful person matches. IDs, key order, joins and counts are plain code.
- **What the rules cannot settle goes to a person.** An event with a taken date and
  venue but another artist is held back until someone picks the event or says it is new.
- **Nothing is built from an unapproved mapping.** In the app, changing a choice after
  approving revokes the approval.
- **The load order comes from the schema.** `keys.py` sorts the foreign keys. A broken
  reference or a loop is an error.
- **Every model call is cached, logged and checked.** An invalid answer is retried
  once; after that the case stays unresolved.
- **A duplicate is better than a wrong merge.** People are merged on exact email with
  at least one shared word in the name, or
  same phone and similar name. An equal name alone is not evidence.
- **Nothing is dropped silently.** Every source row ends up as a ticket, a removed
  exact duplicate, or a held-back row with its reason.

### What is sent to the model

The mapping call receives the target schema and a column profile, which includes a few
example values and the values of low-variety columns. The translation call receives the
category words of a column. The cashless call receives the profiles of both files,
with example wristband and ticket codes. The matching call receives the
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

### A second platform

`ticketera_c` is another invented export: English headers, split names, other formats
and category words, and a festival the warehouse has never seen. 1,065 rows.

| Measure | First try | After the fixes |
| --- | --- | --- |
| Tickets built, rules only | 0 of 1,055 | 724 of 1,055 |
| Tickets built after 6 human event decisions | n/a | 1,055 of 1,055 |
| New events (4 true) | 8 proposed | 4 proposed |
| Precision and recall of existing people | 427 of 427 rows | 427 of 427 rows |
| New people grouped exactly right | 283 of 283 | 283 of 283 |
| Columns mapped exactly right | 17 of 18 | 17 of 18 |

This is not an independent test: the file was written with knowledge of the code, and
the fixes were made after seeing it fail. It shows what broke and that it is repaired,
not how a third platform would do. The fixes for the third platform (below) later
raised the rules-only result to 890 tickets, with 3 human event decisions for the rest.
The event rules written for the fourth platform raised it to all 1,055 tickets with no
human decision.

### A third platform, loaded blind

`ticketera_d` is an invented German export: semicolons, Windows-1252, German headers,
dates and category words, and planted traps. 802 rows, 710 expected tickets. The first
run was made before changing anything, with the mapping approved as proposed.

| Measure | Blind run | After the fixes, same file |
| --- | --- | --- |
| Run | crashed on one malformed row; without it, finished | finishes |
| Tickets built (710 expected) | 0 | 483, none unexpected |
| Rows with the right event | 0 of 710 | 699 of 710 |
| New events in the load files (4 true) | 0 | 4 |
| Precision of merges with existing people | 303 of 312 rows | 329 of 329 rows |
| Recall of existing people | 303 of 346 rows | 329 of 346 rows |
| New people grouped exactly right | 104 of 130 | 128 of 130 |
| Duplicate rows removed | 15 of 30 | 30 of 30 |
| Columns mapped exactly right | 22 of 23 | same approved mapping |

**Only the first column is a blind result.** The fixes were written after seeing the
answers. Of the 227 expected tickets still held, 206 wait for a person to translate a
category word, 12 share their ticket code with a cancellation line, which is not
supported, and 9 are festival days that need an event decision. Reproduce the second
column with the code of commit `96c3996`,
`python -m puente.run --source data/source/ticketera_d_export.csv ...` and
`python eval/compare_ticketera_d.py <output folder> --original`. With the later event
rules, the same file gives 492 tickets, the right event on 710 of 710 rows and 4 new
events.

### A fourth platform: blind, then rounds of fixes

`ticketera_e` is an invented Polish report: tab separated, with a title and three more
lines above the header. 936 records, 827 expected tickets.

| Measure | Blind run | After the reading fix | After the date fixes | After the event rules |
| --- | --- | --- | --- | --- |
| Records and columns read (936, 26) | 968 and 1 | 936 and 26 | same | same |
| Run with the mapping as proposed | finishes, nothing mapped | crashes: two columns fill the purchase date | finishes | finishes |
| Tickets built (827 expected) | 0 | 0 | 411 | 568, none unexpected |
| Tickets written to load files | 0 | 0 | 0: one check failed | 568 |
| Columns mapped exactly right | 0 of 26 | 24 of 26 (new proposal) | same proposal | same proposal |
| Precision of merges with existing people | nothing to merge | 411 of 417 rows | same | same |
| Recall of existing people | 0 | 411 of 429 rows | same | same |
| New people grouped exactly right | 0 of 127 | 123 of 127 | same | same |
| Rows with the right event | 0 of 827 | 0 of 827 | 260 of 827 | 684 of 827 |
| New events proposed (6 true) | 0 | 0 | 23 | 6 |

**Only the first column is a blind result.** The second column, below the first two
measures, comes from a run where the purchase time column was unmapped by hand to get past
the crash. No ticket is built because Polish event dates cannot be read, and without
the time no purchase date can either. The mappings were approved only to measure.

The reading fix was written after seeing the answers. It does not touch how values or
people are handled, so those figures are the first look at the `ticketera_d` fixes on
other data. They show a gap: all 6 new people who share a customer's email were still
merged into that customer. In the case inspected they share a surname.

The date fixes (a date and a time in two columns, and the Polish way of writing an
hour) let tickets be built, but **this file still cannot be loaded**: some new events
would be created twice, and the check stops the load. Of the 411 tickets built, 4 were
priced in PLN and read as euros, because the currency column has no target field.
No human event decisions were given.

A later currency check holds those rows back, without converting anything: 407 tickets
are built, all expected, and none in PLN. The file still cannot be loaded.

New event rules (last column) make the file load: no human event decisions were given.
**What loads is not all correct.** Of the 568 tickets, 12 refunded ones load as valid,
because the refund date column and refund lines are not read, and 23 have the wrong
buyer. The other 259 expected tickets are held, mostly because one channel word has no
translation or a Polish festival day needs a person's decision. These rules were
written while looking at this file's events.

### Recipes and format changes

| Measure | Result |
| --- | --- |
| Model requests, first load of a platform | 1 for `ticketera_b`, 2 for `ticketera_c` (about $0.06 and $0.07) |
| Model requests, later loads | 0 |
| Same results as mapping every time | yes, on both |
| Planted format changes detected and graded right | 5 of 5 |
| Patching version 2 | 2 model requests (about $0.015), then 0 |

The format changes and the detector were written together, so this is not an
independent test. One removed column (the sales channel) can only be filled with a
fixed value chosen by a person, which does not recover the data: 562 box office rows
load as `web` that way.

### Discovering the target model

| Measure | warehouse | with trap columns | traps and no names |
| --- | --- | --- | --- |
| Primary keys | 4 of 4 | 4 of 4 | 4 of 4 |
| Relationships found, none invented | 4 of 4 | 4 of 4 | 4 of 4 |
| Chance overlaps rejected | 3 of 3 | 10 of 10 | 10 of 10 |

With the discovered schema, recipes give identical load files. These perfect scores
come from a small, clean, synthetic warehouse with readable ID prefixes. A real one,
with broken references or mixed ID formats, would be much harder.

### Cashless

| Purchases (73,896 EUR) | Puente | naive join, no rules |
| --- | --- | --- |
| Linked to the right ticket | 60.5% | 61.2% |
| Linked to somebody else | 0.4% | 2.7% |
| Anonymous | 39.1% | 36.1% |

One model request to write the recipe, none to run it. The goal was zero wrong
assignments and it was not met, see below.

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
- **The second platform loaded nothing at first.** Category words were fixed lists in
  code, a time with seconds was unreadable, one venue written two ways doubled the new
  events, and the city column was mapped and then silently ignored. Translations are
  now proposed and approved, and any mapped field that is not loaded is named.
- **A third platform loaded nothing, and the checks passed.** German dates were
  unreadable, one row with an extra field crashed the run, and an empty load counted as
  valid. The mapping screen also described cleaning that no code performed. It now lists
  what the code cannot read before anyone approves.
- **A shared email merged different people.** All 9 new people who used a customer's
  email were merged into that customer. An email now needs a shared word in the name.
  On the next file that was not enough: 6 of 6 such people were still merged.
- **A title above the header hid the whole table.** The separator was guessed from the
  first line, so a Polish report became one column. The header is now searched for in
  the first records, and the lines above it are listed.
- **One new event was created several times.** Venue spellings and titles in Polish
  gave 23 new events where 6 were true. Titles are now also joined by the rare words
  they share.
- **Prices in another currency passed as euros.** Nothing read the currency column of
  the Polish file. A currency column is now recognised by its values, and rows not in
  euros are held back. A foreign price with nothing saying so still cannot be seen.
- **Cashless still assigns some spending to the wrong person.** 269.50 EUR, from 6
  wristbands whose ticket code was mistyped into the valid ticket of someone who wore
  none. The files hold nothing that contradicts it. A check at activation time, such as
  scanning the ticket instead of typing it, would.
- **A metric was wrong before the code was.** The first duplicate measurement said 12
  of 21 because it required removing a particular copy of two identical rows.

## Limitations

- Cashless spending is linked to a ticket, and the warehouse only knows its buyer. In
  orders of several tickets, the spending may be a companion's.
- Cashless has no screen in the app and no detection of format changes: a changed file
  is rejected.
- Only CSV files are read, no `.xlsx`. Separator and encoding are guessed by simple
  rules (the separator that gives the most regular table in the first 50 records, with
  lines less than half as wide above the header skipped; UTF-8, otherwise Windows-1252).
- A purchase date and time in two columns are joined when mapping, but recipes still
  refuse two columns for one field.
- Discovery only accepts a relationship if every value is found, so one orphan row
  hides it. Categories are limited to values already in the warehouse.
- A column that is renamed and changes format at once is seen as one missing and one
  new column.
- For a series the warehouse does not know, the whole title becomes the event name and
  artist, and the series stays empty. Check new events before loading.
- A venue whose words are all contained in another (of at least two words) counts as
  the same place, which could confuse two rooms of one building on the same night.
- The target has no app channel, so the rules load `App` as `web`.
- The first word of a name is taken as the first name.
- A new kind of object in the schema would be ordered automatically, but needs its own
  builder.
- Existing people who bought with a new email or phone are listed, not updated.

## What I would do next

1. Test on a real export with labelled matches.
2. Give the matching model evidence the rules cannot weigh, such as purchase history,
   and remove the step if it still does not help.
3. Propose series and artist for new events, for a person to approve.
4. Let the target model keep the channel per ticket.

---

Built with Claude Code.

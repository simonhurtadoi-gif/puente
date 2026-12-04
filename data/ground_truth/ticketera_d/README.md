# Ground truth for ticketera D

SPOILER. Only for evaluation. The pipeline must never read this folder.
All files here are UTF-8 with comma separators.

| File | Content |
|---|---|
| `column_mapping.json` | Delimiter, encoding and the target field(s) of each source column. An empty list means no target field. |
| `rows.csv` | One line per record of the export (`row_number` 1 = first record after the header, counted by a CSV parser, not by text lines). |
| `individuals.csv` | Every person who should end up with a loaded ticket. |
| `events.csv` | Every event with a loaded ticket: existing ID or to be created. |
| `orders.csv` | Orders expected in the load. |
| `tickets.csv` | Tickets expected in the load. |
| `summary.json` | Counts. |

`outcome` in `rows.csv`: `load`, `duplicate`, `merge_into_ticket`,
`unresolved` (must appear in the report), `exclude` (not a ticket; should be
reported, not loaded).

`person_key` and `event_key` join the files. Existing events use their
warehouse ID as key. New IDs are not fixed: compare through the source refs.

## Judgement calls (open to disagreement)

- `match_evidence = name_only`: really the same person, but with a new email and
  no phone. A name alone is weak evidence, so sending it to review is a
  reasonable answer. Score these separately.
- `scenario = new_shared_phone` / `new_shared_email`: different people who share
  a contact detail with a warehouse customer. The names differ.
- `scenario = new_namesake`: same name as a warehouse customer, different email
  and phone.
- The target phone field only holds Spanish mobiles, so German numbers are
  expected to stay empty (kept in `foreign_phone_not_loadable`).
- Matched individuals show the current warehouse values; the export is not
  expected to overwrite them.
- For new individuals, compare names ignoring case, accents and umlaut
  spelling: some rows have lost that information. The same person may appear
  with two emails; `email` is the first one.
- People, orders and events that only occur in unresolved rows are not expected.
- Unmapped categories and pending payments are left unresolved because the
  schema has no allowed value for them.

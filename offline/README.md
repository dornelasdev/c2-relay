# Fictional Scenario Records

This standalone example is a fixed, fictional input for later offline timeline work. It is not
an export from Relay or a record of real activity. The reader uses only the Python standard
library and does not import the installed package, contact services, or perform scenario actions.

From the repository root, validate the example with:

```bash
python3 offline/scenario_records.py offline/fictional-observations.json
```

Show its static timeline with:

```bash
python3 offline/scenario_records.py offline/fictional-observations.json --timeline
```

Each timeline row is labeled **FICTIONAL** and shows its UTC timestamp, elapsed time since the
first record, record ID, observation, and existing analyst note. Scope and unobserved intervals
are stated explicitly. Text is escaped for terminal display; the view does not imply that anything
happened outside these invented records. The default invocation above still prints only a
validation summary.

To advance one saved row per keypress, use the display-only step view:

```bash
python3 offline/scenario_records.py offline/fictional-observations.json --step
python3 offline/scenario_records.py offline/fictional-observations.json --step --record-id obs-002
```

Press Enter to display the next row or `q` to stop. End of input also stops cleanly. The exact
ID filter changes only which row is displayed; timestamps and elapsed times still refer to the
original sample. This view does not wait for recorded intervals, perform actions, or infer what
happened between observations.

## Static Sample Walkthrough

From the repository root, run these against the committed fictional sample:

```bash
python3 offline/scenario_records.py offline/fictional-observations.json
python3 offline/scenario_records.py offline/fictional-observations.json --timeline
python3 offline/scenario_records.py offline/fictional-observations.json --step --record-id obs-002
```

The first command prints `Validated fictional scenario v1: 3 records`. The second prints three
fictional rows in `obs-001`, `obs-002`, `obs-003` order, at `+00:00:00`, `+00:15:00`, and
`+00:30:00`. For the third command, press Enter once. It displays only `obs-002` at
`2026-01-01T09:15:00Z` with the original `+00:15:00` elapsed time, then ends. Enter `q` before
displaying a row to stop without showing it. The view does not fill unobserved intervals.

The v1 JSON shape has a `schema_version`, `scenario_id`, and nonempty `records` array. Each record
has a unique `obs-NNN` ID, a UTC `YYYY-MM-DDTHH:MM:SSZ` timestamp, an observation, and an analyst
note. Records must be in timestamp/ID order. Unknown or missing fields, duplicate JSON keys or
IDs, invalid timestamps, and files over 256 KiB are rejected. These annotations are context, not
evidence of anything beyond this fictional sample.

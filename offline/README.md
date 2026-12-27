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

The v1 JSON shape has a `schema_version`, `scenario_id`, and nonempty `records` array. Each record
has a unique `obs-NNN` ID, a UTC `YYYY-MM-DDTHH:MM:SSZ` timestamp, an observation, and an analyst
note. Records must be in timestamp/ID order. Unknown or missing fields, duplicate JSON keys or
IDs, invalid timestamps, and files over 256 KiB are rejected. These annotations are context, not
evidence of anything beyond this fictional sample.

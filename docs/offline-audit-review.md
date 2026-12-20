# Offline Audit Review

Review an already-saved audit file locally:

```bash
uv run c2-relay-audit-review ./audit.json
```

The command reads one UTF-8 JSON file (maximum 2 MiB), without collecting records, loading
credentials, connecting to anything, or writing to the input. It accepts a saved audit page
with an `items` array and `total`, `offset`, and `limit` metadata, or a plain array of audit
records. A malformed document or unsupported top-level shape produces a fixed error. A
malformed individual record is skipped and its position is noted in the report.

The report prints known event types, UTC timestamps, event IDs, and related UUIDs. Other input
fields, including freeform messages and token material, are not copied. The timestamp, event ID,
and source position determine the sort order. `Record N` points to the one-based position in the
original array, not the sorted position or a physical line number.

Repeated event IDs are flagged as matching or conflicting **on the reviewed fields**. Every
valid record stays in the timeline. Similar records with different IDs are not classified as
duplicates, and a repeated ID is not a finding of replay or tampering.

Use the observations section to describe what the supplied records show. Use the uncertainty
section to note skipped records, incomplete pages, or missing pagination metadata. Even a full
page may come from a filtered or incomplete export. Missing records do not prove an event did
not occur, and this timeline is not tamper evidence. Verify provenance and corroborate significant
findings independently before sharing. The report still contains event and entity identifiers.

## Compare Two Saved Exports

`uv run c2-relay-audit-review ./before.json --compare ./after.json` prints a plain-text
comparison. It counts unchanged IDs and lists differences or unresolved IDs with original
record numbers from each file. Changed rows name the reviewed fields, not their values.
Repeated IDs are ambiguous; incomplete input can prevent a one-sided observation. A
record observed in only one export is not proof of deletion or tampering.

### Markdown Handoff

```bash
uv run c2-relay-audit-review ./before.json --compare ./after.json --markdown
```

The handoff goes to standard output. It separates observations, repeated-ID ambiguities, and
evidence gaps, citing one-based record positions in each original export. A dash means no
identified record on that side in the supplied data, not proof of absence. The handoff includes
changed field names but omits their values, event IDs, filenames, and raw records. Without
`--markdown`, comparison stays plain text; the single-file handoff is unchanged.

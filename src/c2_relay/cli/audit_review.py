"""Build a local analyst handoff from a saved audit file."""

import argparse
import json
import os
import stat
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import NoReturn

from c2_relay.audit_comparison import (
    AUDIT_REFERENCE_FIELDS,
    AuditComparison,
    AuditExport,
    AuditExportError,
    ComparisonKind,
    PageCoverage,
    compare_audit_exports,
    parse_audit_export,
)
from c2_relay.models.audit import AuditEvent

_MAX_BYTES = 2 * 1024 * 1024
_PAGE_NOTES = {
    PageCoverage.NO_METADATA: "No pagination metadata was supplied; completeness is unknown.",
    PageCoverage.UNKNOWN_PAGE: (
        "Pagination metadata is missing or inconsistent; completeness is unknown."
    ),
    PageCoverage.PARTIAL_PAGE: (
        "Pagination metadata indicates the file may not contain all matching records."
    ),
}
_COMPARISON_LABELS = {
    ComparisonKind.ONLY_BEFORE: "Only observed before",
    ComparisonKind.ONLY_AFTER: "Only observed after",
    ComparisonKind.CHANGED: "Changed",
    ComparisonKind.UNCHANGED: "Unchanged",
    ComparisonKind.AMBIGUOUS: "Ambiguous (repeated ID)",
    ComparisonKind.INSUFFICIENT: "Insufficient evidence",
}


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        self.exit(2, "Expected one local audit JSON file. See --help.\n")


def _reject_constant(_value: str) -> NoReturn:
    raise ValueError("non-JSON constant")


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _load(path: Path) -> object:
    try:
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NONBLOCK), "rb") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise AuditExportError("Audit input must be a regular file.")
            raw = stream.read(_MAX_BYTES + 1)
    except (OSError, ValueError):
        raise AuditExportError("Could not read the audit file.") from None
    if len(raw) > _MAX_BYTES:
        raise AuditExportError("Audit file exceeds the 2 MiB limit.")
    try:
        return json.loads(
            raw.decode("utf-8"), object_pairs_hook=_unique_object, parse_constant=_reject_constant
        )
    except (ValueError, RecursionError):
        raise AuditExportError(
            "Audit file must be valid UTF-8 JSON with unique object keys."
        ) from None


def _handoff(payload: object) -> str:
    export = parse_audit_export(payload)
    pagination_note = _PAGE_NOTES.get(export.coverage)
    timeline = [(r.number, r.event) for r in export.records if r.event is not None]
    skipped = [record.number for record in export.records if record.event is None]

    by_id: dict[str, list[tuple[int, AuditEvent]]] = {}
    for number, event in timeline:
        by_id.setdefault(str(event.id), []).append((number, event))
    lines = [
        "# Offline audit handoff",
        "",
        "## Observations",
        "",
        f"- Reviewed {len(timeline)} of {len(export.records)} input records.",
    ]
    for event_id, sightings in sorted(by_id.items()):
        if len(sightings) < 2:
            continue
        references = ", ".join(str(number) for number, _ in sightings)
        matching = all(event == sightings[0][1] for _, event in sightings[1:])
        note = "matching reviewed fields" if matching else "conflicting reviewed fields"
        lines.append(f"- Repeated event ID `{event_id}` at records {references}: {note}.")

    lines.extend(["", "## Timeline (UTC)", ""])
    if timeline:
        lines.extend(
            [
                "| Source | Time | Event | Event ID | References |",
                "| --- | --- | --- | --- | --- |",
            ]
        )
        for number, event in sorted(
            timeline, key=lambda record: (record[1].occurred_at, record[1].id, record[0])
        ):
            refs = ", ".join(
                f"`{field}={value}`"
                for field in AUDIT_REFERENCE_FIELDS
                if (value := getattr(event, field)) is not None
            )
            timestamp = event.occurred_at.isoformat().replace("+00:00", "Z")
            lines.append(
                f"| Record {number} | {timestamp} | `{event.event_type.value}` | "
                f"`{event.id}` | {refs or '-'} |"
            )
    else:
        lines.append("No valid records to display.")

    lines.extend(["", "## Missing Evidence and Uncertainty", ""])
    if pagination_note is not None:
        lines.append(f"- {pagination_note}")
    if skipped:
        references = ", ".join(map(str, skipped))
        lines.append(f"- Records {references} were skipped because required fields were invalid.")
    lines.extend(
        [
            "- Missing records do not prove an event did not occur.",
            "- This is not tamper evidence. Origin, integrity, and completeness are unverified.",
        ]
    )
    return "\n".join(lines)


def _read_comparison_side(path: Path, label: str) -> AuditExport:
    try:
        return parse_audit_export(_load(path))
    except AuditExportError as error:
        raise AuditExportError(f"{label} file: {error}") from None


def _record_positions(positions: tuple[int, ...]) -> str:
    return ", ".join(map(str, positions)) or "-"


def _comparison_summary(comparison: AuditComparison) -> str:
    counts = Counter(event.kind for event in comparison.events)
    summary = "; ".join(f"{label}: {counts[kind]}" for kind, label in _COMPARISON_LABELS.items())
    lines = ["Offline audit comparison", summary]
    for label, coverage, unidentified in (
        ("Before", comparison.before_coverage, comparison.unidentified_before),
        ("After", comparison.after_coverage, comparison.unidentified_after),
    ):
        if (note := _PAGE_NOTES.get(coverage)) is not None:
            lines.append(f"{label}: {note}")
        if unidentified:
            lines.append(
                f"{label} records without usable event IDs: {_record_positions(unidentified)}."
            )

    for event in comparison.events:
        if event.kind is ComparisonKind.UNCHANGED:
            continue
        line = (
            f"{_COMPARISON_LABELS[event.kind]}: {event.event_id} | "
            f"before records: {_record_positions(event.before)} | "
            f"after records: {_record_positions(event.after)}"
        )
        if event.changed_fields:
            line += f" | fields: {', '.join(event.changed_fields)}"
        lines.append(line)
    lines.append(
        "Observations are limited to these exports. Missing records are not proof of "
        "deletion or tampering."
    )
    return "\n".join(lines)


def _comparison_handoff(comparison: AuditComparison) -> str:
    observations: list[str] = []
    ambiguities: list[str] = []
    gaps: list[str] = []
    unchanged = 0
    for event in comparison.events:
        if event.kind is ComparisonKind.UNCHANGED:
            unchanged += 1
            continue
        # Source positions are enough to locate each finding without copying identifiers.
        line = (
            f"- **{_COMPARISON_LABELS[event.kind]}**: "
            f"before records: {_record_positions(event.before)}; "
            f"after records: {_record_positions(event.after)}."
        )
        if event.changed_fields:
            fields = ", ".join(f"`{field}`" for field in event.changed_fields)
            line += f" Changed fields: {fields}."
        if event.kind is ComparisonKind.AMBIGUOUS:
            ambiguities.append(line)
        elif event.kind is ComparisonKind.INSUFFICIENT:
            gaps.append(line)
        else:
            observations.append(line)

    for label, coverage, unidentified in (
        ("Before", comparison.before_coverage, comparison.unidentified_before),
        ("After", comparison.after_coverage, comparison.unidentified_after),
    ):
        if (note := _PAGE_NOTES.get(coverage)) is not None:
            gaps.append(f"- **{label}**: {note}")
        if unidentified:
            gaps.append(
                f"- **{label}** records without usable event IDs: "
                f"{_record_positions(unidentified)}."
            )

    lines = [
        "# Offline audit comparison handoff",
        "",
        "Record numbers are one-based positions in the original exports.",
        "A dash means no identified record on that side in the supplied data.",
        "",
        "## Observations",
        "",
        f"- Unchanged on reviewed fields: {unchanged}.",
        *(observations or ["- No changed or one-sided observations."]),
        "",
        "## Ambiguities",
        "",
        *(ambiguities or ["- No repeated usable event IDs flagged."]),
        "",
        "## Evidence Gaps",
        "",
        *gaps,
        "- Observations apply only to the supplied exports. Origin, integrity, and completeness "
        "are unverified.",
        "- Presence in only one export is not proof of deletion or tampering.",
    ]
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> None:
    parser = _Parser(prog="c2-relay-audit-review", description=__doc__)
    parser.add_argument("audit_file", type=Path, help="saved UTF-8 audit JSON file")
    parser.add_argument(
        "--compare",
        metavar="AFTER",
        type=Path,
        help="treat audit_file as before and compare it with a second saved JSON file",
    )
    parser.add_argument(
        "--markdown", action="store_true", help="print a Markdown handoff (requires --compare)"
    )
    args = parser.parse_args(argv)
    if args.markdown and args.compare is None:
        parser.exit(2, "--markdown requires --compare AFTER. See --help.\n")
    try:
        if args.compare is None:
            report = _handoff(_load(args.audit_file))
        else:
            before = _read_comparison_side(args.audit_file, "Before")
            after = _read_comparison_side(args.compare, "After")
            comparison = compare_audit_exports(before, after)
            render = _comparison_handoff if args.markdown else _comparison_summary
            report = render(comparison)
    except AuditExportError as error:
        parser.exit(1, f"{error}\n")
    print(report)

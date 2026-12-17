"""Build a local analyst handoff from a saved audit file."""

import argparse
import json
import os
import stat
from collections.abc import Sequence
from pathlib import Path
from typing import NoReturn

from c2_relay.models.audit import AuditEvent

_MAX_BYTES = 2 * 1024 * 1024
_REFERENCES = ("operator_id", "agent_id", "task_id", "enrollment_grant_id")
_FIELDS = ("id", "event_type", "occurred_at", *_REFERENCES)


class _InputError(Exception):
    """A fixed message that can be shown without leaking file contents."""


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
                raise _InputError("Audit input must be a regular file.")
            raw = stream.read(_MAX_BYTES + 1)
    except (OSError, ValueError):
        raise _InputError("Could not read the audit file.") from None
    if len(raw) > _MAX_BYTES:
        raise _InputError("Audit file exceeds the 2 MiB limit.")
    try:
        return json.loads(
            raw.decode("utf-8"), object_pairs_hook=_unique_object, parse_constant=_reject_constant
        )
    except (ValueError, RecursionError):
        raise _InputError("Audit file must be valid UTF-8 JSON with unique object keys.") from None


def _records(payload: object) -> tuple[list[object], str | None]:
    if isinstance(payload, list):
        return payload, "No pagination metadata was supplied; completeness is unknown."
    if not isinstance(payload, dict) or not isinstance(items := payload.get("items"), list):
        raise _InputError("Expected an audit page with an items array or a JSON array of records.")
    total, offset, limit = (payload.get(key) for key in ("total", "offset", "limit"))
    if (
        type(total) is not int
        or type(offset) is not int
        or type(limit) is not int
        or total < 0
        or offset < 0
        or limit < 1
        or len(items) > limit
        or (items and offset + len(items) > total)
    ):
        return items, "Pagination metadata is missing or inconsistent; completeness is unknown."
    if offset > 0 or len(items) < total:
        return items, "Pagination metadata indicates the file may not contain all matching records."
    return items, None


def _event(record: object) -> AuditEvent:
    if not isinstance(record, dict):
        raise ValueError("invalid record")
    values = {key: record[key] for key in _FIELDS if key in record}
    if any(value is not None and not isinstance(value, str) for value in values.values()):
        raise ValueError("expected string or null")
    return AuditEvent.model_validate_json(json.dumps(values))


def _handoff(payload: object) -> str:
    items, pagination_note = _records(payload)
    timeline: list[tuple[int, AuditEvent]] = []
    skipped: list[int] = []
    for number, item in enumerate(items, start=1):
        try:
            event = _event(item)
        except (ValueError, OverflowError):
            skipped.append(number)
        else:
            timeline.append((number, event))

    by_id: dict[str, list[tuple[int, AuditEvent]]] = {}
    for number, event in timeline:
        by_id.setdefault(str(event.id), []).append((number, event))
    lines = [
        "# Offline audit handoff",
        "",
        "## Observations",
        "",
        f"- Reviewed {len(timeline)} of {len(items)} input records.",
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
                for field in _REFERENCES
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


def main(argv: Sequence[str] | None = None) -> None:
    parser = _Parser(prog="c2-relay-audit-review", description=__doc__)
    parser.add_argument("audit_file", type=Path, help="saved UTF-8 audit JSON file")
    args = parser.parse_args(argv)
    try:
        report = _handoff(_load(args.audit_file))
    except _InputError as error:
        parser.exit(1, f"{error}\n")
    print(report)

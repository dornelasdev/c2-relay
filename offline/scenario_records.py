"""Validate plainly fictional, pre-recorded observations without external services."""

from __future__ import annotations

import argparse
import json
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1
MAX_BYTES = 256 * 1024
_TIMESTAMP = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z\Z")
_RECORD_ID = re.compile(r"obs-[0-9]{3}\Z")


class ScenarioError(ValueError):
    """The saved fictional scenario does not match the supported format."""


@dataclass(frozen=True, slots=True)
class Record:
    record_id: str
    timestamp: datetime
    observation: str
    analyst_note: str


@dataclass(frozen=True, slots=True)
class Scenario:
    scenario_id: str
    records: tuple[Record, ...]


def _object_without_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ScenarioError("duplicate JSON key")
        result[key] = value
    return result


def _nonempty_text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip() or value != value.strip():
        raise ScenarioError(f"invalid {field}")
    return value


def parse_scenario(raw: bytes) -> Scenario:
    """Parse a bounded JSON document with a fixed, inert v1 record shape."""
    if len(raw) > MAX_BYTES:
        raise ScenarioError("scenario file exceeds size limit")
    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=_object_without_duplicate_keys)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ScenarioError("invalid UTF-8 JSON") from exc
    if not isinstance(data, dict) or set(data) != {"schema_version", "scenario_id", "records"}:
        raise ScenarioError("invalid scenario fields")
    if type(data["schema_version"]) is not int or data["schema_version"] != SCHEMA_VERSION:
        raise ScenarioError("unsupported schema version")
    scenario_id = _nonempty_text(data["scenario_id"], "scenario ID")
    records_data = data["records"]
    if not isinstance(records_data, list) or not records_data:
        raise ScenarioError("records must be a nonempty array")

    records: list[Record] = []
    seen_ids: set[str] = set()
    previous: tuple[datetime, str] | None = None
    for index, item in enumerate(records_data, start=1):
        if not isinstance(item, dict) or set(item) != {
            "record_id",
            "timestamp",
            "observation",
            "analyst_note",
        }:
            raise ScenarioError(f"invalid fields in record {index}")
        record_id = _nonempty_text(item["record_id"], "record ID")
        if not _RECORD_ID.fullmatch(record_id):
            raise ScenarioError(f"invalid record ID in record {index}")
        if record_id in seen_ids:
            raise ScenarioError(f"duplicate record ID in record {index}")
        timestamp_text = item["timestamp"]
        if not isinstance(timestamp_text, str) or not _TIMESTAMP.fullmatch(timestamp_text):
            raise ScenarioError(f"invalid timestamp in record {index}")
        try:
            timestamp = datetime.fromisoformat(timestamp_text.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ScenarioError(f"invalid timestamp in record {index}") from exc
        key = (timestamp, record_id)
        if previous is not None and key <= previous:
            raise ScenarioError(f"records out of order at record {index}")
        observation = _nonempty_text(item["observation"], "observation")
        analyst_note = _nonempty_text(item["analyst_note"], "analyst note")
        records.append(Record(record_id, timestamp, observation, analyst_note))
        seen_ids.add(record_id)
        previous = key
    return Scenario(scenario_id, tuple(records))


def read_scenario(path: Path) -> Scenario:
    """Read only the specified local file, rejecting oversized input."""
    try:
        with path.open("rb") as source:
            raw = source.read(MAX_BYTES + 1)
    except OSError as exc:
        raise ScenarioError("cannot read scenario file") from exc
    return parse_scenario(raw)


def _timeline_header(scenario: Scenario) -> list[str]:
    return [
        "FICTIONAL OFFLINE TIMELINE (schema v1)",
        f"Scenario: {json.dumps(scenario.scenario_id, ensure_ascii=True)}",
        "Scope: Only supplied fictional records are shown; no live data is read.",
        "Unknowns: Intervals before, between, and after records are unobserved. "
        "No activity or absence is inferred.",
        "",
    ]


def _timeline_row(record: Record, first: datetime) -> list[str]:
    elapsed = int((record.timestamp - first).total_seconds())
    hours, remainder = divmod(elapsed, 3600)
    minutes, seconds = divmod(remainder, 60)
    timestamp = record.timestamp.isoformat(timespec="seconds").replace("+00:00", "Z")
    return [
        f"[FICTIONAL] +{hours:02}:{minutes:02}:{seconds:02} | {timestamp} | {record.record_id}",
        f"  Observation: {json.dumps(record.observation, ensure_ascii=True)}",
        f"  Analyst note: {json.dumps(record.analyst_note, ensure_ascii=True)}",
    ]


def render_timeline(scenario: Scenario) -> str:
    """Render validated records as a static, terminal-safe fictional timeline."""
    first = scenario.records[0].timestamp
    lines = _timeline_header(scenario)
    for record in scenario.records:
        lines.extend(_timeline_row(record, first))
    return "\n".join(lines)


def step_timeline(scenario: Scenario, record_id: str | None = None) -> None:
    """Wait for a person before displaying each saved fictional row."""
    records = tuple(
        record for record in scenario.records if record_id is None or record.record_id == record_id
    )
    print("\n".join(_timeline_header(scenario)))
    print("Mode: Manual display only; no timing or actions are replayed.")
    if record_id is not None:
        print(f"Exact ID filter: {record_id} ({len(records)} of {len(scenario.records)} records)")
        print("Filter scope: Other supplied fictional rows are hidden, not absent.")
    first = scenario.records[0].timestamp
    for record in records:
        while True:
            try:
                answer = input("[FICTIONAL] Enter=next, q=quit: ")
            except EOFError:
                print("\nStopped fictional step view (end of input).")
                return
            if answer == "":
                print("\n".join(_timeline_row(record, first)))
                break
            if answer.strip().casefold() == "q":
                print("Stopped fictional step view.")
                return
            print("Use Enter for next or q to quit.")
    print("End of supplied fictional records.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path, help="saved fictional scenario JSON file")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--timeline", action="store_true", help="show a static fictional timeline")
    mode.add_argument("--step", action="store_true", help="manually display fictional rows")
    parser.add_argument("--record-id", help="exact record ID to display with --step")
    args = parser.parse_args(argv)
    if args.record_id is not None:
        if not args.step:
            parser.error("--record-id requires --step")
        if not _RECORD_ID.fullmatch(args.record_id):
            parser.error("invalid record ID filter")
    try:
        scenario = read_scenario(args.file)
    except ScenarioError as exc:
        parser.exit(2, f"scenario validation failed: {exc}\n")
    if args.record_id is not None and not any(
        record.record_id == args.record_id for record in scenario.records
    ):
        parser.error("record ID not found in saved fictional scenario")
    if args.timeline:
        print(render_timeline(scenario))
    elif args.step:
        step_timeline(scenario, args.record_id)
    else:
        print(f"Validated fictional scenario v{SCHEMA_VERSION}: {len(scenario.records)} records")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

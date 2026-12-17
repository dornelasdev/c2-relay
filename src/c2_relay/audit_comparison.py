"""Pure comparison of saved audit records, not proof of absence or tampering."""

import json
from dataclasses import dataclass
from enum import StrEnum
from uuid import UUID

from c2_relay.models.audit import AuditEvent, AuditEventId

AUDIT_REFERENCE_FIELDS = ("operator_id", "agent_id", "task_id", "enrollment_grant_id")
_COMPARE_FIELDS = ("event_type", "occurred_at", *AUDIT_REFERENCE_FIELDS)
_REVIEW_FIELDS = ("id", *_COMPARE_FIELDS)


class AuditExportError(Exception):
    """The input is not a supported audit export."""


class PageCoverage(StrEnum):
    FULL_PAGE = "full_page"
    PARTIAL_PAGE = "partial_page"
    UNKNOWN_PAGE = "unknown_page"
    NO_METADATA = "no_metadata"


@dataclass(frozen=True)
class AuditRecord:
    number: int
    event_id: AuditEventId | None
    event: AuditEvent | None


@dataclass(frozen=True)
class AuditExport:
    coverage: PageCoverage
    records: tuple[AuditRecord, ...]


class ComparisonKind(StrEnum):
    ONLY_BEFORE = "only_before"
    ONLY_AFTER = "only_after"
    CHANGED = "changed"
    UNCHANGED = "unchanged"
    AMBIGUOUS = "ambiguous"
    INSUFFICIENT = "insufficient"


@dataclass(frozen=True)
class EventComparison:
    event_id: AuditEventId
    kind: ComparisonKind
    before: tuple[int, ...]
    after: tuple[int, ...]
    changed_fields: tuple[str, ...] = ()


@dataclass(frozen=True)
class AuditComparison:
    events: tuple[EventComparison, ...]
    before_coverage: PageCoverage
    after_coverage: PageCoverage
    unidentified_before: tuple[int, ...]
    unidentified_after: tuple[int, ...]


def _page(payload: object) -> tuple[list[object], PageCoverage]:
    if isinstance(payload, list):
        return payload, PageCoverage.NO_METADATA
    if not isinstance(payload, dict) or not isinstance(items := payload.get("items"), list):
        raise AuditExportError(
            "Expected an audit page with an items array or a JSON array of records."
        )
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
        return items, PageCoverage.UNKNOWN_PAGE
    if offset > 0 or len(items) < total:
        return items, PageCoverage.PARTIAL_PAGE
    return items, PageCoverage.FULL_PAGE


def _review_event(record: dict[str, object]) -> AuditEvent:
    values = {key: record[key] for key in _REVIEW_FIELDS if key in record}
    if any(value is not None and not isinstance(value, str) for value in values.values()):
        raise ValueError("expected string or null")
    return AuditEvent.model_validate_json(json.dumps(values))


def _parse_record(number: int, record: object) -> AuditRecord:
    if not isinstance(record, dict):
        return AuditRecord(number, None, None)
    try:
        event = _review_event(record)
    except (ValueError, OverflowError):
        raw_id = record.get("id")
        if isinstance(raw_id, str):
            try:
                return AuditRecord(number, AuditEventId(UUID(raw_id)), None)
            except ValueError:
                pass
        return AuditRecord(number, None, None)
    return AuditRecord(number, event.id, event)


def parse_audit_export(payload: object) -> AuditExport:
    """Project decoded JSON onto reviewed fields. Retain positions, not rejected values."""
    items, coverage = _page(payload)
    return AuditExport(coverage, tuple(_parse_record(i, item) for i, item in enumerate(items, 1)))


def _by_id(export: AuditExport) -> tuple[dict[AuditEventId, list[AuditRecord]], tuple[int, ...]]:
    grouped: dict[AuditEventId, list[AuditRecord]] = {}
    unidentified = []
    for record in export.records:
        if record.event_id is None:
            unidentified.append(record.number)
        else:
            grouped.setdefault(record.event_id, []).append(record)
    return grouped, tuple(unidentified)


def _classify(
    before: list[AuditRecord],
    after: list[AuditRecord],
    *,
    before_coverage: PageCoverage,
    after_coverage: PageCoverage,
    has_unidentified: bool,
) -> tuple[ComparisonKind, tuple[str, ...]]:
    if len(before) > 1 or len(after) > 1:
        return ComparisonKind.AMBIGUOUS, ()
    if has_unidentified or any(record.event is None for record in (*before, *after)):
        return ComparisonKind.INSUFFICIENT, ()
    if not before:
        kind = (
            ComparisonKind.ONLY_AFTER
            if before_coverage is PageCoverage.FULL_PAGE
            else ComparisonKind.INSUFFICIENT
        )
        return kind, ()
    if not after:
        kind = (
            ComparisonKind.ONLY_BEFORE
            if after_coverage is PageCoverage.FULL_PAGE
            else ComparisonKind.INSUFFICIENT
        )
        return kind, ()

    changed = tuple(
        field
        for field in _COMPARE_FIELDS
        if getattr(before[0].event, field) != getattr(after[0].event, field)
    )
    kind = ComparisonKind.CHANGED if changed else ComparisonKind.UNCHANGED
    return kind, changed


def compare_audit_exports(before: AuditExport, after: AuditExport) -> AuditComparison:
    """Compare by event ID, retaining original one-based source positions.

    One-sided observations require a page claiming all matches on the other side. Even a
    full page says nothing about unexported events, provenance, or integrity. Rows without
    a usable ID could belong to any group, so they preclude pairing or claiming absence.
    """
    before_groups, unidentified_before = _by_id(before)
    after_groups, unidentified_after = _by_id(after)
    comparisons = []
    for event_id in sorted(before_groups.keys() | after_groups.keys()):
        left, right = before_groups.get(event_id, []), after_groups.get(event_id, [])
        kind, changed = _classify(
            left,
            right,
            before_coverage=before.coverage,
            after_coverage=after.coverage,
            has_unidentified=bool(unidentified_before or unidentified_after),
        )
        comparisons.append(
            EventComparison(
                event_id,
                kind,
                tuple(r.number for r in left),
                tuple(r.number for r in right),
                changed,
            )
        )
    return AuditComparison(
        tuple(comparisons), before.coverage, after.coverage, unidentified_before, unidentified_after
    )

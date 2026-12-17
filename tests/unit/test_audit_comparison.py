from uuid import UUID

import pytest

from c2_relay.audit_comparison import (
    AuditComparison,
    ComparisonKind,
    EventComparison,
    PageCoverage,
    compare_audit_exports,
    parse_audit_export,
)
from c2_relay.models.audit import AuditEventId

_CANARY = "synthetic-credential-canary"
_UNTRUSTED = "\x1b[31m\n\x07| [link](https://example.invalid) <script>\u202e"


def event(number: int, timestamp: str = "2026-12-17T02:00:00Z") -> dict[str, object]:
    return {
        "id": str(UUID(int=number)),
        "event_type": "agent.enrolled",
        "occurred_at": timestamp,
        "agent_id": str(UUID(int=100)),
    }


def page(*items: object) -> dict[str, object]:
    return {"items": list(items), "total": len(items), "offset": 0, "limit": 50}


def compare(before: object, after: object) -> AuditComparison:
    return compare_audit_exports(parse_audit_export(before), parse_audit_export(after))


def expected(
    event_id: int,
    kind: ComparisonKind,
    before: tuple[int, ...],
    after: tuple[int, ...],
    *changed: str,
) -> EventComparison:
    return EventComparison(AuditEventId(UUID(int=event_id)), kind, before, after, changed)


def test_comparison_preserves_positions_and_sorts_by_event_id() -> None:
    before = page(event(4), event(1), event(3))
    after = page(
        event(3, "2026-12-17T01:00:00Z") | {"agent_id": str(UUID(int=101))},
        event(2),
        event(1, "2026-12-17T03:00:00+01:00") | {"ignored": "not a comparison field"},
    )
    result = compare(before, after)

    assert result.events == (
        expected(1, ComparisonKind.UNCHANGED, (2,), (3,)),
        expected(2, ComparisonKind.ONLY_AFTER, (), (2,)),
        expected(3, ComparisonKind.CHANGED, (3,), (1,), "occurred_at", "agent_id"),
        expected(4, ComparisonKind.ONLY_BEFORE, (1,), ()),
    )
    assert result == compare(before, after)
    assert result.before_coverage is result.after_coverage is PageCoverage.FULL_PAGE
    assert result.unidentified_before == result.unidentified_after == ()


def test_type_and_related_ids_are_reviewed_fields() -> None:
    before = page(event(1))
    after = page(
        event(1)
        | {
            "event_type": "task.created",
            "operator_id": str(UUID(int=201)),
            "task_id": str(UUID(int=202)),
        }
    )
    assert compare(before, after).events == (
        expected(1, ComparisonKind.CHANGED, (1,), (1,), "event_type", "operator_id", "task_id"),
    )


@pytest.mark.parametrize("repeat_on", ["before", "after", "both"])
def test_repeated_ids_are_ambiguous_even_if_the_reviewed_fields_match(repeat_on: str) -> None:
    valid = event(1)
    before = (valid, valid) if repeat_on in {"before", "both"} else (valid,)
    after = (valid, valid) if repeat_on in {"after", "both"} else (valid,)
    assert compare(page(*before), page(*after)).events == (
        expected(
            1,
            ComparisonKind.AMBIGUOUS,
            tuple(range(1, len(before) + 1)),
            tuple(range(1, len(after) + 1)),
        ),
    )


def test_malformed_records_with_usable_ids_keep_references_without_being_paired() -> None:
    before = page(
        event(1),
        event(1) | {"occurred_at": _UNTRUSTED},
        {"id": str(UUID(int=2)), "credential": _CANARY},
        event(3),
    )
    after = page(event(2), event(3), event(4), {"id": str(UUID(int=5))})
    result = compare(before, after)
    assert result.events == (
        expected(1, ComparisonKind.AMBIGUOUS, (1, 2), ()),
        expected(2, ComparisonKind.INSUFFICIENT, (3,), (1,)),
        expected(3, ComparisonKind.UNCHANGED, (4,), (2,)),
        expected(4, ComparisonKind.ONLY_AFTER, (), (3,)),
        expected(5, ComparisonKind.INSUFFICIENT, (), (4,)),
    )
    assert _CANARY not in repr(result)


def test_unidentified_rows_are_reported_and_do_not_allow_certain_pairing() -> None:
    before_payload = page(event(1), {"id": _CANARY}, {"id": 3}, _UNTRUSTED)
    after_payload = page(event(1), event(2), {"event_type": "agent.enrolled", "notes": _UNTRUSTED})
    before = parse_audit_export(before_payload)
    after = parse_audit_export(after_payload)
    result = compare_audit_exports(before, after)

    assert result.unidentified_before == (2, 3, 4)
    assert result.unidentified_after == (3,)
    assert result.events == (
        expected(1, ComparisonKind.INSUFFICIENT, (1,), (1,)),
        expected(2, ComparisonKind.INSUFFICIENT, (), (2,)),
    )
    for data in (before, after, result):
        rendered = repr(data)
        for rejected in (_CANARY, "[link]", "<script>", "\\x1b", "\\x07", "\\u202e"):
            assert rejected not in rendered


def test_unknown_fields_do_not_survive_parsing_or_count_as_changes() -> None:
    record = event(1)
    before = parse_audit_export(page(record | {"token": _CANARY, "message": _UNTRUSTED}))
    after = parse_audit_export(page(record | {"token": "another", "message": "different"}))
    assert before == after
    assert compare_audit_exports(before, after).events == (
        expected(1, ComparisonKind.UNCHANGED, (1,), (1,)),
    )
    assert _CANARY not in repr(before)
    assert "<script>" not in repr(before)


@pytest.mark.parametrize(
    ("incomplete", "coverage"),
    [
        (page(event(1)) | {"total": 2}, PageCoverage.PARTIAL_PAGE),
        ({"items": [event(1)]}, PageCoverage.UNKNOWN_PAGE),
        ([event(1)], PageCoverage.NO_METADATA),
    ],
)
def test_one_sided_observations_require_coverage_on_the_missing_side(
    incomplete: object, coverage: PageCoverage
) -> None:
    full = page(event(1, "2026-12-17T02:01:00Z"), event(2))
    forward = compare(full, incomplete)
    reverse = compare(incomplete, full)
    assert forward.after_coverage is reverse.before_coverage is coverage
    assert forward.events == (
        expected(1, ComparisonKind.CHANGED, (1,), (1,), "occurred_at"),
        expected(2, ComparisonKind.INSUFFICIENT, (2,), ()),
    )
    assert reverse.events == (
        expected(1, ComparisonKind.CHANGED, (1,), (1,), "occurred_at"),
        expected(2, ComparisonKind.INSUFFICIENT, (), (2,)),
    )

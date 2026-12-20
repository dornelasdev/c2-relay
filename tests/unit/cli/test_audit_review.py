import json
import os
from pathlib import Path
from uuid import UUID

import pytest

from c2_relay.cli.audit_review import main

_CANARY = "synthetic-credential-CANARY"
_INJECTION = "\x1b[31m\n\x07| [link](https://example.invalid) <script>\u202e"


def event(number: int, timestamp: str = "2026-12-17T02:00:00Z") -> dict[str, object]:
    return {
        "id": str(UUID(int=number)),
        "event_type": "agent.enrolled",
        "occurred_at": timestamp,
        "agent_id": str(UUID(int=100)),
    }


def review(tmp_path: Path, capsys: pytest.CaptureFixture[str], payload: object) -> str:
    source = tmp_path / "saved.json"
    original = json.dumps(payload)
    source.write_text(original, encoding="utf-8")
    main([str(source)])
    output = capsys.readouterr()
    assert output.err == ""
    assert source.read_text(encoding="utf-8") == original
    return output.out


def test_saved_page_is_sorted_in_utc_and_keeps_original_record_positions(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    payload = {
        "items": [
            event(3, "2026-12-17T04:30:00+02:00"),
            event(2),
            event(1),
        ],
        "limit": 50,
        "offset": 0,
        "total": 3,
    }
    report = review(tmp_path, capsys, payload)

    assert report == review(tmp_path, capsys, payload)
    assert report.index("| Record 3 |") < report.index("| Record 2 |")
    assert report.index("| Record 2 |") < report.index("| Record 1 |")
    assert "| Record 1 | 2026-12-17T02:30:00Z | `agent.enrolled` |" in report
    assert "Reviewed 3 of 3" in report
    assert "Repeated event ID" not in report
    assert "Pagination metadata" not in report
    assert "## Observations" in report
    assert "## Missing Evidence and Uncertainty" in report
    assert "Missing records do not prove an event did not occur" in report
    assert "not tamper evidence" in report


def test_repeated_ids_are_flagged_without_merging_or_equating_similar_events(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    items = [
        event(1),
        event(2),
        event(1, "2026-12-17T03:00:00+01:00") | {"detail": "ignored freeform value"},
        event(2, "2026-12-17T04:00:00Z"),
        event(3),
    ]
    report = review(tmp_path, capsys, items)

    assert f"`{UUID(int=1)}` at records 1, 3: matching reviewed fields." in report
    assert f"`{UUID(int=2)}` at records 2, 4: conflicting reviewed fields." in report
    assert report.count("Repeated event ID") == 2
    assert report.count("| Record ") == 5
    assert report.index("| Record 1 |") < report.index("| Record 3 |")
    assert "No pagination metadata" in report


def test_invalid_records_are_located_and_untrusted_fields_never_render(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    payload = [
        event(1) | {"token": _CANARY, "message": _INJECTION},
        event(2) | {"event_type": _CANARY + _INJECTION},
        event(3) | {"id": _INJECTION},
        event(4) | {"occurred_at": "2026-12-17T02:00:00"},
        event(5) | {"occurred_at": 1765908000},
        event(6) | {"agent_id": None},
        {"id": _CANARY},
        _INJECTION,
    ]
    report = review(tmp_path, capsys, payload)

    assert "Reviewed 1 of 8" in report
    assert "Records 2, 3, 4, 5, 6, 7, 8 were skipped" in report
    assert report.count("| Record ") == 1
    for rejected in (_CANARY, "message", "token", "\x1b", "\x07", "\u202e", "[link]", "<script>"):
        assert rejected not in report


@pytest.mark.parametrize(
    ("page", "note"),
    [
        ({"items": [], "total": 0, "offset": 0, "limit": 50}, "No valid records"),
        ({"items": [event(1)], "total": 2, "offset": 0, "limit": 1}, "may not contain all"),
        ({"items": [], "total": 0, "offset": 1, "limit": 50}, "may not contain all"),
        ({"items": [event(1)]}, "missing or inconsistent"),
        ({"items": [], "total": True, "offset": 0, "limit": 2}, "missing or inconsistent"),
        ({"items": [], "total": 0, "offset": "0", "limit": 2}, "missing or inconsistent"),
        ({"items": [], "total": 0, "offset": 0, "limit": "2"}, "missing or inconsistent"),
        ({"items": [], "total": -1, "offset": 0, "limit": 2}, "missing or inconsistent"),
        ({"items": [], "total": 0, "offset": -1, "limit": 2}, "missing or inconsistent"),
        ({"items": [], "total": 0, "offset": 0, "limit": 0}, "missing or inconsistent"),
        ({"items": [event(1), event(2)], "total": 2, "offset": 0, "limit": 1}, "inconsistent"),
        ({"items": [event(1)], "total": 1, "offset": 1, "limit": 2}, "missing or inconsistent"),
    ],
)
def test_empty_and_incomplete_pages_report_uncertainty(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], page: object, note: str
) -> None:
    report = review(tmp_path, capsys, page)
    assert note in report
    assert "Missing records do not prove" in report


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        (b'{"items": [', "valid UTF-8 JSON"),
        (b"\xff", "valid UTF-8 JSON"),
        (b'{"items": [], "items": []}', "unique object keys"),
        (b'{"items": [NaN]}', "valid UTF-8 JSON"),
        (b'{"items": "not-an-array"}', "Expected an audit page"),
        (b"42", "Expected an audit page"),
    ],
)
def test_unusable_files_fail_without_echoing_input(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], payload: bytes, message: str
) -> None:
    source = tmp_path / f"{_CANARY}.json"
    source.write_bytes(payload)
    with pytest.raises(SystemExit) as exc:
        main([str(source)])
    output = capsys.readouterr()
    assert exc.value.code == 1
    assert message in output.err
    assert output.out == ""
    assert _CANARY not in output.err


@pytest.mark.parametrize(
    ("kind", "message"),
    [
        ("missing", "Could not read the audit file"),
        ("fifo", "must be a regular file"),
        ("oversized", "exceeds the 2 MiB limit"),
    ],
)
def test_file_input_errors_are_bounded_and_do_not_echo_the_path(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], kind: str, message: str
) -> None:
    source = tmp_path / _CANARY
    if kind == "fifo":
        os.mkfifo(source)
    elif kind == "oversized":
        with source.open("wb") as stream:
            stream.truncate(2 * 1024 * 1024 + 1)
    with pytest.raises(SystemExit) as exc:
        main([str(source)])
    output = capsys.readouterr()
    assert exc.value.code == 1
    assert message in output.err
    assert _CANARY not in output.err
    assert output.out == ""


def test_cli_help_and_usage_do_not_echo_untrusted_arguments(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as help_exit:
        main(["--help"])
    assert help_exit.value.code == 0
    help_text = capsys.readouterr().out
    assert "saved UTF-8 audit JSON file" in help_text
    assert "--compare AFTER" in help_text
    assert "--markdown" in help_text

    with pytest.raises(SystemExit) as usage_exit:
        main(["audit.json", _CANARY + _INJECTION])
    assert usage_exit.value.code == 2
    output = capsys.readouterr()
    assert output.err == "Expected one local audit JSON file. See --help.\n"
    assert output.out == ""


def audit_page(*items: object) -> dict[str, object]:
    return {"items": list(items), "total": len(items), "offset": 0, "limit": 50}


def compare_files(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    before: object,
    after: object,
    *,
    markdown: bool = False,
) -> str:
    sources = (tmp_path / f"before-{_CANARY}.json", tmp_path / f"after-{_CANARY}.json")
    originals = (json.dumps(before), json.dumps(after))
    for path, content in zip(sources, originals, strict=True):
        path.write_text(content, encoding="utf-8")
    arguments = [str(sources[0]), "--compare", str(sources[1])]
    if markdown:
        arguments.append("--markdown")
    main(arguments)
    output = capsys.readouterr()
    assert output.err == ""
    assert tuple(path.read_text(encoding="utf-8") for path in sources) == originals
    return output.out


def test_comparison_summary_is_deterministic_and_uses_original_record_positions(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    before = audit_page(event(4), event(3), event(2), event(5), event(5))
    after = audit_page(
        event(3, "2026-12-17T02:01:00Z") | {"message": _INJECTION, "credential": _CANARY},
        event(1),
        event(2),
        event(5),
    )
    output = compare_files(tmp_path, capsys, before, after)
    assert output == compare_files(tmp_path, capsys, before, after)
    assert output.splitlines() == [
        "Offline audit comparison",
        "Only observed before: 1; Only observed after: 1; Changed: 1; Unchanged: 1; "
        "Ambiguous (repeated ID): 1; Insufficient evidence: 0",
        f"Only observed after: {UUID(int=1)} | before records: - | after records: 2",
        f"Changed: {UUID(int=3)} | before records: 2 | after records: 1 | fields: occurred_at",
        f"Only observed before: {UUID(int=4)} | before records: 1 | after records: -",
        f"Ambiguous (repeated ID): {UUID(int=5)} | before records: 4, 5 | after records: 4",
        "Observations are limited to these exports. Missing records are not proof of "
        "deletion or tampering.",
    ]
    for rejected in (_CANARY, "\x1b", "\x07", "\u202e", "[link]", "<script>", "02:01:00"):
        assert rejected not in output


def test_comparison_summary_surfaces_incomplete_evidence_without_pairing_bad_rows(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    before = [event(1), {"id": _CANARY, "message": _INJECTION}, event(2)]
    after = audit_page(event(1) | {"occurred_at": _INJECTION}, event(2), event(2)) | {"total": 5}
    output = compare_files(tmp_path, capsys, before, after)
    assert "Only observed before: 0; Only observed after: 0; Changed: 0" in output
    assert "Before: No pagination metadata was supplied" in output
    assert "After: Pagination metadata indicates the file may not contain all" in output
    assert "Before records without usable event IDs: 2." in output
    assert f"Insufficient evidence: {UUID(int=1)} | before records: 1 | after records: 1" in output
    assert (
        f"Ambiguous (repeated ID): {UUID(int=2)} | before records: 3 | after records: 2, 3"
        in output
    )
    assert _CANARY not in output
    assert "\x1b" not in output


@pytest.mark.parametrize(
    ("side", "contents", "message"),
    [
        ("Before", b'{"token": "' + _CANARY.encode() + b'"', "valid UTF-8 JSON"),
        ("After", json.dumps({"items": _CANARY}).encode(), "Expected an audit page"),
        ("After", None, "Could not read the audit file"),
    ],
)
def test_comparison_file_errors_name_only_the_side(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    side: str,
    contents: bytes | None,
    message: str,
) -> None:
    paths = (tmp_path / f"before-{_CANARY}.json", tmp_path / f"after-{_CANARY}.json")
    bad = 0 if side == "Before" else 1
    paths[1 - bad].write_text("[]", encoding="utf-8")
    if contents is not None:
        paths[bad].write_bytes(contents)
    with pytest.raises(SystemExit) as exc:
        main([str(paths[0]), "--compare", str(paths[1])])
    output = capsys.readouterr()
    assert exc.value.code == 1
    assert output.out == ""
    assert output.err.startswith(f"{side} file:")
    assert message in output.err
    assert _CANARY not in output.err


@pytest.mark.parametrize("arguments", [["--compare", "after.json"], ["before.json", "--compare"]])
def test_comparison_requires_two_explicit_files(
    capsys: pytest.CaptureFixture[str], arguments: list[str]
) -> None:
    with pytest.raises(SystemExit) as exc:
        main(arguments)
    assert exc.value.code == 2
    output = capsys.readouterr()
    assert output.out == ""
    assert "See --help" in output.err


def test_comparison_markdown_separates_findings_without_leaking_input(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    before = audit_page(event(4), event(3), event(2), event(5), event(5), event(6))
    after = audit_page(
        event(3, "2026-12-17T02:01:00Z")
        | {"agent_id": str(UUID(int=101)), "message": _INJECTION, "credential": _CANARY},
        event(1),
        event(2),
        event(5),
        event(6) | {"occurred_at": _INJECTION},
    )
    report = compare_files(tmp_path, capsys, before, after, markdown=True)
    assert report == compare_files(tmp_path, capsys, before, after, markdown=True)
    assert report.startswith("# Offline audit comparison handoff\n")
    assert "one-based positions in the original exports" in report
    observations, remainder = report.split("## Observations\n\n")[1].split("## Ambiguities\n\n")
    ambiguities, gaps = remainder.split("## Evidence Gaps\n\n")
    assert observations.splitlines() == [
        "- Unchanged on reviewed fields: 1.",
        "- **Only observed after**: before records: -; after records: 2.",
        "- **Changed**: before records: 2; after records: 1. "
        "Changed fields: `occurred_at`, `agent_id`.",
        "- **Only observed before**: before records: 1; after records: -.",
        "",
    ]
    assert "- **Ambiguous (repeated ID)**: before records: 4, 5; after records: 4." in ambiguities
    assert "- **Insufficient evidence**: before records: 6; after records: 5." in gaps
    assert "not proof of deletion or tampering" in gaps
    for rejected in (
        _CANARY,
        "before-",
        "after-",
        "02:01:00",
        str(UUID(int=3)),
        str(UUID(int=101)),
        "agent.enrolled",
        "\x1b",
        "\x07",
        "\u202e",
        "[link]",
        "<script>",
    ):
        assert rejected not in report


def test_comparison_markdown_calls_out_coverage_and_unidentified_records(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    before = [event(1), {"id": _CANARY, "message": _INJECTION}]
    after = audit_page(event(1), event(2)) | {"total": 5}
    report = compare_files(tmp_path, capsys, before, after, markdown=True)
    overview, gaps = report.split("## Evidence Gaps\n\n")
    assert "No changed or one-sided observations" in overview
    assert "No repeated usable event IDs flagged" in overview
    assert "**Before**: No pagination metadata was supplied" in gaps
    assert "**Before** records without usable event IDs: 2." in gaps
    assert "**After**: Pagination metadata indicates the file may not contain all" in gaps
    assert "**Insufficient evidence**: before records: -; after records: 2." in gaps
    assert _CANARY not in report


def test_markdown_switch_without_comparison_is_a_usage_error(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as exc:
        main([f"{_CANARY}.json", "--markdown"])
    output = capsys.readouterr()
    assert exc.value.code == 2
    assert output.out == ""
    assert output.err == "--markdown requires --compare AFTER. See --help.\n"

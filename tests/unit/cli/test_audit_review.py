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
    assert "saved UTF-8 audit JSON file" in capsys.readouterr().out

    with pytest.raises(SystemExit) as usage_exit:
        main(["audit.json", _CANARY + _INJECTION])
    assert usage_exit.value.code == 2
    output = capsys.readouterr()
    assert output.err == "Expected one local audit JSON file. See --help.\n"
    assert output.out == ""

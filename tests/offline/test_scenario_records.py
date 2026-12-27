"""Focused stdlib tests for the standalone fictional scenario reader."""

import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from offline.scenario_records import MAX_BYTES, ScenarioError, parse_scenario, read_scenario

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = ROOT / "offline" / "fictional-observations.json"
SCRIPT = ROOT / "offline" / "scenario_records.py"


class ScenarioRecordsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.data = json.loads(EXAMPLE.read_text(encoding="utf-8"))

    def parse(self, data: object) -> object:
        return parse_scenario(json.dumps(data).encode("utf-8"))

    def test_example_and_entry_point(self) -> None:
        scenario = read_scenario(EXAMPLE)
        self.assertEqual(len(scenario.records), 3)
        self.assertEqual(scenario.records[0].record_id, "obs-001")
        result = subprocess.run(
            [sys.executable, str(SCRIPT), str(EXAMPLE)],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "Validated fictional scenario v1: 3 records\n")
        self.assertEqual(result.stderr, "")
        self.assertNotIn("reading room", result.stdout)

    def test_timeline_entry_point_is_ordered_and_explicit_about_unknowns(self) -> None:
        result = subprocess.run(
            [sys.executable, str(SCRIPT), str(EXAMPLE), "--timeline"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stderr, "")
        self.assertIn("FICTIONAL OFFLINE TIMELINE", result.stdout)
        self.assertIn("Only supplied fictional records", result.stdout)
        self.assertIn("Intervals before, between, and after records are unobserved", result.stdout)
        self.assertIn("No activity or absence is inferred", result.stdout)
        self.assertEqual(result.stdout.count("[FICTIONAL]"), 3)
        self.assertLess(result.stdout.index("obs-001"), result.stdout.index("obs-002"))
        self.assertLess(result.stdout.index("obs-002"), result.stdout.index("obs-003"))
        self.assertIn("[FICTIONAL] +00:00:00 | 2026-01-01T09:00:00Z | obs-001", result.stdout)
        self.assertIn("[FICTIONAL] +00:15:00 | 2026-01-01T09:15:00Z | obs-002", result.stdout)
        self.assertIn("[FICTIONAL] +00:30:00 | 2026-01-01T09:30:00Z | obs-003", result.stdout)
        self.assertIn('Observation: "A fictional inventory sheet was reviewed."', result.stdout)
        self.assertIn(
            'Analyst note: "The record does not establish who reviewed the sheet."', result.stdout
        )

    def test_timeline_escapes_display_controls(self) -> None:
        data = copy.deepcopy(self.data)
        data["scenario_id"] = "fictional\x1b[2Jscope"
        data["records"][0]["observation"] = "Quiet\nroom\x1b[31m"
        data["records"][0]["analyst_note"] = "unknown\u202econtext"
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "scenario.json"
            path.write_text(json.dumps(data), encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(SCRIPT), str(path), "--timeline"],
                cwd=directory,
                capture_output=True,
                text=True,
                check=False,
            )
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stderr, "")
        self.assertNotIn("\x1b", result.stdout)
        self.assertNotIn("\u202e", result.stdout)
        self.assertNotIn("Quiet\nroom", result.stdout)
        self.assertIn(r"Quiet\nroom\u001b[31m", result.stdout)
        self.assertIn(r"unknown\u202econtext", result.stdout)

    def test_step_advances_only_after_input(self) -> None:
        result = subprocess.run(
            [sys.executable, str(SCRIPT), str(EXAMPLE), "--step"],
            input="\n\n\n",
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stderr, "")
        self.assertIn("Manual display only", result.stdout)
        self.assertEqual(result.stdout.count(" | obs-"), 3)
        self.assertIn("End of supplied fictional records.", result.stdout)
        self.assertLess(result.stdout.index("obs-001"), result.stdout.index("obs-003"))

    def test_step_quit_eof_and_invalid_answer(self) -> None:
        cases = (
            ("q\n", 0, "Stopped fictional step view."),
            ("\nq\n", 1, "Stopped fictional step view."),
            ("", 0, "Stopped fictional step view (end of input)."),
            ("x\n\n", 1, "Use Enter for next or q to quit."),
        )
        for answer, count, message in cases:
            with self.subTest(answer=answer):
                result = subprocess.run(
                    [sys.executable, str(SCRIPT), str(EXAMPLE), "--step"],
                    input=answer,
                    cwd=ROOT,
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(result.returncode, 0)
                self.assertEqual(result.stdout.count(" | obs-"), count)
                self.assertIn(message, result.stdout)

    def test_step_exact_id_preserves_original_elapsed_time(self) -> None:
        result = subprocess.run(
            [sys.executable, str(SCRIPT), str(EXAMPLE), "--step", "--record-id", "obs-002"],
            input="\n",
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout.count(" | obs-"), 1)
        self.assertIn("Exact ID filter: obs-002 (1 of 3 records)", result.stdout)
        self.assertIn("Other supplied fictional rows are hidden, not absent", result.stdout)
        self.assertIn("[FICTIONAL] +00:15:00 | 2026-01-01T09:15:00Z | obs-002", result.stdout)
        self.assertNotIn(" | obs-001", result.stdout)
        self.assertNotIn(" | obs-003", result.stdout)

    def test_timeline_and_filtered_step_match_across_day_boundary(self) -> None:
        data = copy.deepcopy(self.data)
        data["records"][1]["timestamp"] = "2026-01-02T09:15:00Z"
        data["records"][2]["timestamp"] = "2026-01-02T09:30:00Z"
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "scenario.json"
            path.write_text(json.dumps(data), encoding="utf-8")
            timeline = subprocess.run(
                [sys.executable, str(SCRIPT), str(path), "--timeline"],
                cwd=directory,
                capture_output=True,
                text=True,
                check=False,
            )
            stepped = subprocess.run(
                [sys.executable, str(SCRIPT), str(path), "--step", "--record-id", "obs-002"],
                input="\n",
                cwd=directory,
                capture_output=True,
                text=True,
                check=False,
            )
        row = "[FICTIONAL] +24:15:00 | 2026-01-02T09:15:00Z | obs-002"
        self.assertEqual(timeline.returncode, 0)
        self.assertEqual(stepped.returncode, 0)
        self.assertIn(row, timeline.stdout)
        self.assertIn(row, stepped.stdout)
        self.assertIn('Observation: "A fictional inventory sheet was reviewed."', timeline.stdout)
        self.assertIn('Observation: "A fictional inventory sheet was reviewed."', stepped.stdout)
        self.assertNotIn(" | obs-001", stepped.stdout)
        self.assertNotIn(" | obs-003", stepped.stdout)

    def test_step_rejects_bad_filter_without_rendering(self) -> None:
        cases = (
            (["--record-id", "obs-001"], "requires --step"),
            (["--step", "--record-id", "obs-999"], "record ID not found"),
            (["--step", "--record-id", "obs-001\x1b[2J"], "invalid record ID filter"),
        )
        for options, message in cases:
            with self.subTest(options=options):
                result = subprocess.run(
                    [sys.executable, str(SCRIPT), str(EXAMPLE), *options],
                    input="\n",
                    cwd=ROOT,
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, "")
                self.assertIn(message, result.stderr)
                self.assertNotIn("\x1b", result.stderr)

    def test_step_escapes_display_controls_and_rejects_invalid_input(self) -> None:
        data = copy.deepcopy(self.data)
        data["records"][0]["observation"] = "fictional\x1b[31m\nobservation"
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "scenario.json"
            path.write_text(json.dumps(data), encoding="utf-8")
            shown = subprocess.run(
                [sys.executable, str(SCRIPT), str(path), "--step"],
                input="\nq\n",
                cwd=directory,
                capture_output=True,
                text=True,
                check=False,
            )
            data["records"][1]["timestamp"] = "invalid"
            path.write_text(json.dumps(data), encoding="utf-8")
            rejected = subprocess.run(
                [sys.executable, str(SCRIPT), str(path), "--step"],
                input="\n",
                cwd=directory,
                capture_output=True,
                text=True,
                check=False,
            )
        self.assertEqual(shown.returncode, 0)
        self.assertIn(r"fictional\u001b[31m\nobservation", shown.stdout)
        self.assertNotIn("\x1b", shown.stdout)
        self.assertEqual(rejected.returncode, 2)
        self.assertEqual(rejected.stdout, "")
        self.assertIn("invalid timestamp in record 2", rejected.stderr)

    def test_invalid_timeline_input_does_not_render_partial_records(self) -> None:
        data = copy.deepcopy(self.data)
        data["records"][1]["timestamp"] = "invalid"
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "scenario.json"
            path.write_text(json.dumps(data), encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(SCRIPT), str(path), "--timeline"],
                cwd=directory,
                capture_output=True,
                text=True,
                check=False,
            )
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
        self.assertIn("invalid timestamp in record 2", result.stderr)
        self.assertNotIn("reading room", result.stderr)

    def test_missing_and_unknown_fields(self) -> None:
        for field in ("schema_version", "scenario_id", "records"):
            data = copy.deepcopy(self.data)
            del data[field]
            with self.subTest(field=field), self.assertRaises(ScenarioError):
                self.parse(data)
        for field in ("record_id", "timestamp", "observation", "analyst_note"):
            data = copy.deepcopy(self.data)
            del data["records"][0][field]
            with self.subTest(field=field), self.assertRaises(ScenarioError):
                self.parse(data)
        data = copy.deepcopy(self.data)
        data["records"][0]["action"] = "ignored"
        with self.assertRaises(ScenarioError):
            self.parse(data)

    def test_schema_version_and_empty_records(self) -> None:
        for version in (0, 2, True, "1"):
            data = copy.deepcopy(self.data)
            data["schema_version"] = version
            with self.subTest(version=version), self.assertRaises(ScenarioError):
                self.parse(data)
        self.data["records"] = []
        with self.assertRaises(ScenarioError):
            self.parse(self.data)

    def test_invalid_text_and_record_container(self) -> None:
        for field, value in (("scenario_id", " "), ("scenario_id", 7)):
            data = copy.deepcopy(self.data)
            data[field] = value
            with self.subTest(field=field, value=value), self.assertRaises(ScenarioError):
                self.parse(data)
        for record_field, record_value in (("observation", ""), ("analyst_note", None)):
            data = copy.deepcopy(self.data)
            data["records"][0][record_field] = record_value
            with (
                self.subTest(field=record_field, value=record_value),
                self.assertRaises(ScenarioError),
            ):
                self.parse(data)
        self.data["records"] = {"record_id": "obs-001"}
        with self.assertRaises(ScenarioError):
            self.parse(self.data)

    def test_duplicate_ids_and_order(self) -> None:
        data = copy.deepcopy(self.data)
        data["records"][1]["record_id"] = "obs-001"
        with self.assertRaisesRegex(ScenarioError, "duplicate record ID"):
            self.parse(data)
        data = copy.deepcopy(self.data)
        data["records"].reverse()
        with self.assertRaisesRegex(ScenarioError, "out of order"):
            self.parse(data)

    def test_timestamp_validation(self) -> None:
        for timestamp in ("2026-02-30T09:00:00Z", "2026-01-01T09:00:00+00:00", "bad", 1):
            data = copy.deepcopy(self.data)
            data["records"][0]["timestamp"] = timestamp
            with self.subTest(timestamp=timestamp), self.assertRaises(ScenarioError):
                self.parse(data)

    def test_malformed_and_duplicate_json_keys(self) -> None:
        for raw in (b"{", b"\xff", b'[{"record_id": "obs-001"}]'):
            with self.subTest(raw=raw), self.assertRaises(ScenarioError):
                parse_scenario(raw)
        raw = EXAMPLE.read_bytes().replace(
            b'"schema_version": 1,', b'"schema_version": 1, "schema_version": 1,'
        )
        with self.assertRaisesRegex(ScenarioError, "duplicate JSON key"):
            parse_scenario(raw)

    def test_size_bound_and_read_error(self) -> None:
        with self.assertRaisesRegex(ScenarioError, "size limit"):
            parse_scenario(b" " * (MAX_BYTES + 1))
        with self.assertRaisesRegex(ScenarioError, "cannot read"):
            read_scenario(Path("nonexistent-fictional-scenario.json"))

    def test_invalid_cli_does_not_echo_input(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "scenario.json"
            path.write_text('{"secret-canary": "fictional-private-value"}', encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(SCRIPT), str(path)],
                cwd=directory,
                capture_output=True,
                text=True,
                check=False,
            )
        self.assertEqual(result.returncode, 2)
        self.assertIn("scenario validation failed", result.stderr)
        self.assertNotIn("fictional-private-value", result.stderr)
        self.assertEqual(result.stdout, "")


if __name__ == "__main__":
    unittest.main()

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

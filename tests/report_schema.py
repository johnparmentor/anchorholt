# SPDX-License-Identifier: Apache-2.0
"""Validate real CLI responses, including negative controls for downstream readers."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from jsonschema import Draft202012Validator


class SchemaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        schema = json.loads(Path("schemas/report-v1.json").read_bytes())
        Draft202012Validator.check_schema(schema)
        cls.validator = Draft202012Validator(schema)

    def response(self, code, *, budget=512, generation=7, target="demo-site", invalid=False, change=None, command="check-update"):
        doc = json.loads(Path("examples/host.json").read_bytes())
        doc["capacity"]["memoryMiB"] = budget
        if change:
            change(doc["current"][0])
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "host.json"
            path.write_text("{" if invalid else json.dumps(doc))
            candidate = {"check-update": "examples/site-next.json",
                         "check-compose": "examples/compose.json",
                         "check-quadlet": "examples/demo-site.container"}[command]
            result = subprocess.run(
                [sys.executable, "-ESBs", "preflight.py", command, path,
                 candidate, "--target", target, "--generation", str(generation)],
                capture_output=True, timeout=10)
        self.assertEqual(result.returncode, code, result.stderr)
        report = json.loads(result.stdout)
        self.validator.validate(report)
        self.assertFalse(self.validator.is_valid(report | {"unexpected": True}))
        return report

    def test_adapter_reports(self):
        for command in ("check-compose", "check-quadlet"):
            with self.subTest(command=command):
                self.response(0, command=command)
                self.response(1, command=command, budget=300)
                self.response(1, command=command, generation=6)
                self.response(2, command=command, target="wrong")

    def test_fit(self):
        report = self.response(0)
        for invalid in ({"shortfall": {"pids": 2}}, {"target": "demo-site\n"},
                        {"candidateSha256": "A" * 64}, {"nextGeneration": 1},
                        {"schemaVersion": 2}, {"status": "approved"}, {"expectedGeneration": True}):
            self.assertFalse(self.validator.is_valid(report | invalid), invalid)
        for key in report:
            self.assertFalse(self.validator.is_valid({k: v for k, v in report.items() if k != key}), key)

    def test_capacity_refusal(self):
        report = self.response(1, budget=300)
        for invalid in ({}, {"pids": 0}, {"other": 1}):
            self.assertFalse(self.validator.is_valid(report | {"shortfall": invalid}))
        self.assertFalse(self.validator.is_valid(report | {"peak": {"memoryMiB": 384}}))

    def test_precondition_refusal(self):
        report = self.response(1, generation=6)
        self.response(1, target="demo-api")
        self.assertFalse(self.validator.is_valid(report | {"nextGeneration": 8}))
        self.assertFalse(self.validator.is_valid(report | {"shortfall": {"pids": 1}}))
        maximum = (1 << 63) - 1
        self.response(1, generation=maximum, change=lambda e: e.update(generation=maximum))
        self.response(1, change=lambda e: e["manifest"].update(name="other-site"))
        same = json.loads(Path("examples/site-next.json").read_bytes())
        self.response(1, change=lambda e: e.update(manifest=same))

    def test_invalid(self):
        report = self.response(2, invalid=True)
        self.assertFalse(self.validator.is_valid(report | {"target": "demo-site"}))


if __name__ == "__main__":
    unittest.main()

# SPDX-License-Identifier: Apache-2.0
"""Black-box checks for deployment strategy comparisons."""

import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile


class StrategyTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.host = Path(temp.name) / "host.json"
        self.doc = json.loads(Path("examples/host.json").read_bytes())
        self.budget = self.doc["capacity"]
        self.old = self.doc["current"][0]
        self.candidate = Path("examples/site-next.json")

    def invoke(self, code, *options, command="compare-strategies", generation=7, app="preflight.py"):
        self.host.write_bytes(json.dumps(self.doc).encode())
        flags = ["-ESBs"] if app == "preflight.py" else ["-ISB"]
        result = subprocess.run([sys.executable, *flags, app, command, self.host, self.candidate,
                                 "--target", "demo-site", "--generation", str(generation), *options],
                                capture_output=True, timeout=10,
                                cwd=None if app == "preflight.py" else app.parent)
        self.assertEqual(result.returncode, code, result.stderr)
        return result.stdout

    def test_formats_and_raw_binding(self):
        for fmt, name, command in (("manifest", "site-next.json", "check-update"),
                                   ("compose", "compose.json", "check-compose"),
                                   ("quadlet", "demo-site.container", "check-quadlet")):
            self.candidate = Path("examples") / name
            for budget, code in ((384, 0), (256, 1)):
                self.budget["memoryMiB"] = budget
                result = json.loads(self.invoke(code, "--format", fmt))
                self.assertEqual(result["format"], fmt)
                self.assertEqual(result["overlap"], json.loads(self.invoke(code, command=command)))
                self.assertEqual(result["overlap"]["candidateSha256"],
                                 hashlib.sha256(self.candidate.read_bytes()).hexdigest())
                self.assertEqual(result["stopFirst"]["status"], "fits")
                self.assertTrue(result["stopFirst"]["requiresInterruption"])
                self.assertEqual(result["stopFirst"]["peak"]["memoryMiB"], 256)

    def test_mixed_endpoint_peaks_and_shortages(self):
        self.old["manifest"]["resources"].update(cpuMillis=500, memoryMiB=64, pids=24, scratchMiB=8)
        self.budget.update(cpuMillis=700, memoryMiB=240, pids=39, scratchMiB=30)
        result = json.loads(self.invoke(1))
        stop = result["stopFirst"]
        self.assertEqual(stop["status"], "refused")
        self.assertEqual(stop["peak"], dict(cpuMillis=750, memoryMiB=256, pids=40, scratchMiB=32))
        self.assertEqual(stop["shortfall"], dict(cpuMillis=50, memoryMiB=16, pids=1, scratchMiB=2))
        self.assertEqual(stop["peakSavings"], dict(cpuMillis=250, memoryMiB=64, pids=16, scratchMiB=8))

    def test_either_endpoint_can_exceed_budget(self):
        for old, budget in ((256, 300), (64, 224)):
            self.old["manifest"]["resources"]["memoryMiB"] = old
            self.budget["memoryMiB"] = budget
            stop = json.loads(self.invoke(1))["stopFirst"]
            self.assertEqual(stop["status"], "refused")
            self.assertEqual(stop["shortfall"], {"memoryMiB": 128 + max(old, 128) - budget})

    def test_preconditions(self):
        for generation, code in ((6, 1), ("bad", 2)):
            self.assertIsNone(json.loads(self.invoke(code, generation=generation))["stopFirst"])
        self.old["manifest"] = json.loads(self.candidate.read_bytes())
        self.assertIsNone(json.loads(self.invoke(1))["stopFirst"])
        self.old["manifest"]["name"] = "other"
        self.assertIsNone(json.loads(self.invoke(1))["stopFirst"])

    def test_table_and_arguments(self):
        self.budget["memoryMiB"] = 300
        table = self.invoke(1, "--table").decode()
        self.assertIn("memoryMiB 300 256 256 384 84 256 0 128", " ".join(table.split()))
        self.assertIn("requires interruption", table)
        self.assertIn(b"unavailable", self.invoke(1, "--table", generation=6))
        self.assertEqual(self.invoke(2, "--table", command="check-update"), b"")
        self.assertEqual(self.invoke(2, "--format", "unknown"), b"")

    def test_archive_parity(self):
        app = self.host.with_suffix(".pyz")
        with zipfile.ZipFile(app, "w") as archive:
            for name in ("__main__.py", "contract.py", "planner.py", "preflight.py",
                         "schemas/report-v1.json", "schemas/comparison-v1.json", "LICENSE"):
                archive.write(name)
        staged = app.parent / "candidate.json"
        staged.write_bytes(self.candidate.read_bytes())
        self.candidate = staged
        for budget, code in ((512, 0), (300, 1), (0, 2)):
            self.budget["memoryMiB"] = budget
            self.assertEqual(self.invoke(code, app=app), self.invoke(code))

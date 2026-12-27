# SPDX-License-Identifier: Apache-2.0

"""Subprocess tests for the offline rollout preflight CLI."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
EXAMPLES = ROOT / "examples"


def resources(cpu, memory, pids, scratch):
    return dict(cpuMillis=cpu, memoryMiB=memory, pids=pids, scratchMiB=scratch)


class PreflightTests(unittest.TestCase):
    def invoke(self, snapshot, candidate, *, generation=7, target="demo-site"):
        with tempfile.TemporaryDirectory() as directory:
            paths = [Path(directory) / name for name in ("snapshot.json", "candidate.json")]
            for path, value in zip(paths, (snapshot, candidate)):
                raw = value if isinstance(value, bytes) else json.dumps(value).encode("utf-8")
                path.write_bytes(raw)
            result = subprocess.run(
                [sys.executable, "-ESBs", str(ROOT / "preflight.py"), "check-update",
                 *map(str, paths), "--target", target, "--generation", str(generation)],
                cwd=ROOT, capture_output=True, timeout=10,
            )
            self.assertNotIn(b"Traceback", result.stderr)
            for path in paths:
                self.assertNotIn(str(path).encode(), result.stdout + result.stderr)
            return result

    def fixtures(self):
        return ((EXAMPLES / "host.json").read_bytes(), (EXAMPLES / "site-next.json").read_bytes())

    def verdict(self, result, status):
        self.assertEqual(result.returncode, {"fits": 0, "refused": 1, "invalid": 2}[status],
                         (result.stdout, result.stderr))
        report = json.loads(result.stdout)
        self.assertEqual(report["status"], status)
        return report

    def assert_usage(self, report, capacity, shortfall):
        self.assertEqual(report["current"], resources(500, 256, 32, 32))
        self.assertEqual(report["peak"], resources(750, 384, 48, 48))
        self.assertEqual(report["steady"], resources(500, 256, 32, 32))
        self.assertEqual(report["capacity"], capacity)
        self.assertEqual(report["shortfall"], shortfall)

    def test_example_fits_and_stdout_is_deterministic(self):
        snapshot, candidate = self.fixtures()
        first = self.invoke(snapshot, candidate)
        self.assert_usage(self.verdict(first, "fits"), resources(1000, 512, 64, 64), {})
        second = self.invoke(snapshot, candidate)
        self.verdict(second, "fits")
        self.assertEqual(first.stdout, second.stdout)

    def test_exact_overlap_and_each_budget_shortfall(self):
        snapshot_raw, candidate = self.fixtures()
        snapshot = json.loads(snapshot_raw)
        peak = resources(750, 384, 48, 48)
        snapshot["capacity"] = peak
        self.assert_usage(self.verdict(self.invoke(snapshot, candidate), "fits"), peak, {})
        for field, value in peak.items():
            with self.subTest(field=field):
                capacity = peak | {field: value - 1}
                snapshot["capacity"] = capacity
                self.assert_usage(self.verdict(self.invoke(snapshot, candidate), "refused"),
                                  capacity, {field: 1})
        capacity = resources(748, 384, 45, 48)
        snapshot["capacity"] = capacity
        self.assert_usage(self.verdict(self.invoke(snapshot, candidate), "refused"),
                          capacity, {"cpuMillis": 2, "pids": 3})

    def test_stale_generation_and_target_mismatch_are_refused(self):
        snapshot, candidate = self.fixtures()
        self.verdict(self.invoke(snapshot, candidate, generation=6), "refused")
        self.verdict(self.invoke(snapshot, candidate, target="demo-api", generation=3), "refused")

    def test_byte_bounds(self):
        snapshot, candidate = self.fixtures()
        at_cap = (snapshot.ljust(1048576), candidate.ljust(4096))
        self.verdict(self.invoke(*at_cap), "fits")
        self.verdict(self.invoke(at_cap[0] + b" ", candidate), "invalid")
        self.verdict(self.invoke(snapshot, at_cap[1] + b" "), "invalid")

    def test_invalid_json_and_duplicate_keys(self):
        snapshot, candidate = self.fixtures()
        for label, host, proposed in (
            ("malformed host", b"{", candidate),
            ("malformed candidate", snapshot, b"{"),
            ("duplicate host key", snapshot.replace(b'"schemaVersion"', b'"schemaVersion":1,"schemaVersion"', 1), candidate),
            ("duplicate capacity key", snapshot.replace(b'"cpuMillis"', b'"cpuMillis":1000,"cpuMillis"', 1), candidate),
            ("duplicate candidate key", snapshot, candidate.replace(b'"name"', b'"name":"demo-site","name"', 1)),
        ):
            with self.subTest(case=label):
                self.verdict(self.invoke(host, proposed), "invalid")

    def test_invalid_fields_and_types_do_not_echo_input(self):
        snapshot, candidate = self.fixtures()
        host, workload = json.loads(snapshot), json.loads(candidate)
        marker = "sensitive-fixture-do-not-echo"
        bad_entry = host["current"][0] | {"generation": True}
        current = [bad_entry, *host["current"][1:]]
        for label, bad_host, bad_candidate in (
            ("host field", host | {marker: marker}, candidate),
            ("host version type", host | {"schemaVersion": True}, candidate),
            ("capacity type", host | {"capacity": host["capacity"] | {"pids": "64"}}, candidate),
            ("current generation type", host | {"current": current}, candidate),
            ("candidate field", snapshot, workload | {marker: marker}),
            ("candidate type", snapshot, workload | {"name": [marker]}),
        ):
            with self.subTest(case=label):
                result = self.invoke(bad_host, bad_candidate)
                self.verdict(result, "invalid")
                self.assertNotIn(marker.encode(), result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()

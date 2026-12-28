# SPDX-License-Identifier: Apache-2.0
"""Compose tests use only synthetic data, never the operator's own project."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile

import contract
from preflight import compose_manifest

ROOT = Path(__file__).resolve().parent
EXAMPLES = ROOT / "examples"
DIRECT = (EXAMPLES / "compose.json").read_bytes()
DEPLOY = (EXAMPLES / "compose-deploy.json").read_bytes()
HOST = (EXAMPLES / "host.json").read_bytes()
CANDIDATE = (EXAMPLES / "site-next.json").read_bytes()
TARGET = "demo-site"


def altered(**changes):
    doc = json.loads(DIRECT)
    doc["services"][TARGET].update(changes)
    return json.dumps(doc).encode()


class ComposeTests(unittest.TestCase):
    def invoke(self, raw, code, *, host=HOST, generation=7, app=None, native=False):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "host").write_bytes(host)
            Path(tmp, "input").write_bytes(raw)
            result = subprocess.run(
                [sys.executable, "-ISB" if app else "-ESBs", app or ROOT / "preflight.py",
                 "check-update" if native else "check-compose", "host", "input",
                 "--target", TARGET, "--generation", str(generation)],
                cwd=tmp, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, code, result.stderr)
        self.assertNotIn(b"Traceback", result.stderr)
        self.assertNotIn(b"private-value", result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["status"], ["fits", "refused", "invalid"][code])
        if code != 2:
            self.assertEqual(report["candidateSha256"], hashlib.sha256(raw).hexdigest())
            self.assertEqual(report["snapshotSha256"], hashlib.sha256(host).hexdigest())
        return report

    def test_native_parity_and_raw_input_binding(self):
        expected = self.invoke(CANDIDATE, 0, native=True)
        del expected["candidateSha256"]
        for raw in (DIRECT, DEPLOY, DIRECT + b"\n", altered(environment={"KEY": "private-value"})):
            report = self.invoke(raw, 0)
            del report["candidateSha256"]
            self.assertEqual(expected, report)

    def test_neighbor_overlap_all_four_dimensions(self):
        doc = json.loads(HOST)
        doc["capacity"] = dict(cpuMillis=750, memoryMiB=384, pids=48, scratchMiB=48)
        self.assertEqual(self.invoke(DIRECT, 0, host=json.dumps(doc).encode())["peak"], doc["capacity"])
        doc["capacity"] = dict(cpuMillis=700, memoryMiB=300, pids=47, scratchMiB=46)
        report = self.invoke(DEPLOY, 1, host=json.dumps(doc).encode())
        self.assertEqual(report["current"], report["steady"])
        self.assertEqual(report["shortfall"], dict(cpuMillis=50, memoryMiB=84, pids=1, scratchMiB=2))

    def test_refusals_keep_planner_semantics(self):
        self.assertIn("stale", self.invoke(DIRECT, 1, generation=6)["reason"])
        old = json.loads(HOST)["current"][0]["manifest"]["image"]
        self.assertIn("does not change", self.invoke(altered(image=old, command=["new"]), 1)["reason"])

    def test_decimal_and_byte_conversions(self):
        for cpu, expected in [(1, 1000), ("0.2500", 250), (0.101, 101)]:
            raw = altered(cpus=cpu, mem_limit=33554432, pids_limit=4)
            resources = contract.validate(compose_manifest(raw, TARGET)).resources
            self.assertEqual(resources, contract.Resources(expected, 32, 4, 16))
        with self.assertRaises(ValueError):
            contract.decode_document(b'{"v":0.25}')

    def test_ambiguous_or_out_of_profile(self):
        for key, values in {
            "cpus": [None, 0, True, 0.2501, "0.099", "1.001", "1e-1"],
            "mem_limit": [None, True, "128m", 33554433, 0, "536870913"],
            "pids_limit": [0, -1, 16.0, True, "16", 65],
            "image": ["registry.example.org/demo/site:latest", "private-value", None],
            "scale": [1, 2], "profiles": [["test"]], "build": ["."],
            "deploy": [{"replicas": 2}, {"replicas": True}, {"mode": "global"},
                       {"resources": {"limits": {"memory": "33554432"}}}],
            "volumes": [[], None, [{"type": "bind"}], [{"type": "tmpfs", "target": "/tmp"}]],
            "tmpfs": [["/extra:size=16m"]],
        }.items():
            for value in values:
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    compose_manifest(altered(**{key: value}), TARGET)
        for key in ("image", "cpus", "mem_limit", "pids_limit", "volumes"):
            doc = json.loads(DIRECT)
            del doc["services"][TARGET][key]
            with self.assertRaises(ValueError):
                compose_manifest(json.dumps(doc).encode(), TARGET)

    def test_tmpfs(self):
        mount = json.loads(DIRECT)["services"][TARGET]["volumes"][0]
        for mounts in ([mount, mount], [mount | {"target": "/cache"}], [mount | {"read_only": True}],
                       [mount | {"tmpfs": {"size": 1024}}], [mount | {"tmpfs": {"size": "0"}}]):
            with self.assertRaises(ValueError):
                compose_manifest(altered(volumes=mounts), TARGET)

    def test_invalid_documents_and_redaction(self):
        for raw in (b"", b"\xff", b"[" * 1200, DIRECT.ljust(1048577),
                    DIRECT.replace(b'"cpus":', b'"cpus":0.1,"cpus":'),
                    DIRECT.replace(b"0.25", b"0.25000000000000000001"),
                    DIRECT.replace(b"0.25", b"NaN"),
                    DIRECT.replace(b'"demo-site":', b'"private-value": {}, "demo-site":'),
                    DIRECT.replace(b"demo-site", b"private-value"),
                    altered(image="private-value"), b"services: {}"):
            self.invoke(raw, 2)

    def test_portable_archive(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp, "anchorholt.pyz")
            with zipfile.ZipFile(app, "w") as archive:
                for name in ("__main__.py", "preflight.py", "planner.py", "contract.py",
                             "schemas/report-v1.json", "LICENSE"):
                    archive.write(ROOT / name, name)
            for raw, code in ((DIRECT, 0), (b"{}", 2)):
                self.assertEqual(self.invoke(raw, code, app=app), self.invoke(raw, code))
            self.invoke(DEPLOY, 1, app=app, generation=6)

    @unittest.skipUnless(os.environ.get("GITHUB_ACTIONS") == "true", "hosted Compose integration")
    def test_render_with_runner_compose(self):
        for stem in ("compose", "compose-deploy"):
            with tempfile.TemporaryDirectory() as tmp:
                rendered = subprocess.check_output(
                    ["docker", "compose", "-f", "-", "config", "--format", "json"],
                    cwd=tmp, input=(EXAMPLES / (stem + ".yaml")).read_bytes(), timeout=30)
            self.assertEqual(contract.validate(compose_manifest(rendered, TARGET)),
                             contract.validate(CANDIDATE))

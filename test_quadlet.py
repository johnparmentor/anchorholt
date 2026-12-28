# SPDX-License-Identifier: Apache-2.0
"""Offline capacity checks plus an optional native Quadlet generator comparison."""
import hashlib
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest
import zipfile

import contract
from preflight import quadlet_manifest

ROOT = Path(__file__).resolve().parent
EXAMPLES = ROOT / "examples"
UNIT = (EXAMPLES / "demo-site.container").read_bytes()
TARGET = "demo-site"
HOST = (EXAMPLES / "host.json").read_bytes()
NATIVE = (EXAMPLES / "site-next.json").read_bytes()
GENERATOR = Path("/usr/lib/systemd/system-generators/podman-system-generator")


class QuadletTests(unittest.TestCase):
    def invoke(self, raw, code=0, *, host=HOST, generation=7, app=None, native=False):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "host").write_bytes(host)
            Path(tmp, "candidate").write_bytes(raw)
            p = subprocess.run(
                [sys.executable, "-ISB" if app else "-ESBs", app or ROOT / "preflight.py",
                 "check-update" if native else "check-quadlet", "host", "candidate",
                 "--target", TARGET, "--generation", str(generation)],
                cwd=tmp, capture_output=True, timeout=10)
        self.assertEqual(p.returncode, code, p.stderr)
        self.assertNotIn(b"private-value", p.stdout + p.stderr)
        self.assertNotIn(b"Traceback", p.stderr)
        report = json.loads(p.stdout)
        self.assertEqual(report["status"], ("fits", "refused", "invalid")[code])
        if code != 2:
            self.assertEqual(report["candidateSha256"], hashlib.sha256(raw).hexdigest())
            self.assertEqual(report["snapshotSha256"], hashlib.sha256(host).hexdigest())
        return report

    def test_native_parity_and_byte_binding(self):
        expected = self.invoke(NATIVE, native=True)
        del expected["candidateSha256"]
        for raw in (UNIT, UNIT.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"),
                    b"# private-value\n" + UNIT, UNIT.replace(b"0.25", b"0.250")):
            report = self.invoke(raw)
            del report["candidateSha256"]
            self.assertEqual(report, expected)

    def test_host_and_refusal_semantics(self):
        doc = json.loads(HOST)
        doc["capacity"] = dict(cpuMillis=750, memoryMiB=384, pids=48, scratchMiB=48)
        self.assertEqual(self.invoke(UNIT, host=json.dumps(doc).encode())["peak"], doc["capacity"])
        doc["capacity"] = dict(cpuMillis=700, memoryMiB=300, pids=47, scratchMiB=46)
        result = self.invoke(UNIT, 1, host=json.dumps(doc).encode())
        self.assertEqual(result["shortfall"], dict(cpuMillis=50, memoryMiB=84, pids=1, scratchMiB=2))
        self.assertIn("stale", self.invoke(UNIT, 1, generation=6)["reason"])
        self.assertIn("does not change", self.invoke(UNIT.replace(b"1234" * 16, b"abcd" * 16), 1)["reason"])

    def test_explicit_bind_paths_and_metadata(self):
        extra = (b"UserNS=keep-id:uid=65532,gid=65532\nUser=65532\nGroup=65532\n"
                 b"Volume=%t/demo-site:/endpoint:rw\nVolume=%h/project/book:/book:ro\n"
                 b"Environment=NOTE=private-value\n")
        data = UNIT.replace(b"PidsLimit", extra + b"PidsLimit")
        self.invoke(data)
        self.assertEqual(contract.validate(quadlet_manifest(data, TARGET)), contract.validate(NATIVE))

    def test_minimal_and_unit_conversions(self):
        raw = (b"[Container]\nImage=" + json.loads(NATIVE)["image"].encode()
               + b"\nPidsLimit=4\nTmpfs=/tmp:size=1M\nPodmanArgs=--memory=32M --cpus=0.101")
        self.assertEqual(contract.validate(quadlet_manifest(raw, TARGET)).resources,
                         contract.Resources(101, 32, 4, 1))

    def test_malformed_and_sensitive_input(self):
        for raw in (b"", b"\xff", b"[" * 1048577, b"\xef\xbb\xbf" + UNIT,
                    UNIT + b"\0", UNIT + b"\n[Container]", UNIT.replace(b"16m", b"16m\\\n"),
                    UNIT.replace(b"demo-site", b"private-value"),
                    UNIT.replace(b"0.25", b"private-value"), b'{"services":{}}'):
            self.invoke(raw, 2)

    def test_unsupported_overrides_and_directives(self):
        for item in ("PidsLimit=16", "Image=", "PodmanArgs=--cpus=1", "Tmpfs=/work:size=1m",
                     "Volume=/a:/tmp:rw", "Volume=cache.volume:/book:ro", "Memory=256m",
                     "GlobalArgs=--root=/other", "EnvironmentFile=other", "Pod=service.pod",
                     "Network=other.network", "Exec=start", "Include=other"):
            with self.subTest(item=item), self.assertRaises(ValueError):
                quadlet_manifest(UNIT.replace(b"Image=", item.encode() + b"\nImage="), TARGET)
        for key in (b"Image", b"Tmpfs", b"PidsLimit", b"PodmanArgs", b"ReadOnlyTmpfs"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                quadlet_manifest(b"\n".join(line for line in UNIT.splitlines()
                                            if not line.startswith(key + b"=")), TARGET)

    def test_ambiguous_values(self):
        for old, bad in {
            "0.25": ("1e-1", "0.2501", "0.099", "$CPU", "%i", "0.5 --cpus=1"),
            "128m": ("128", "1g", "-1m", "513m", "128m --memory=256m", "128m --privileged"),
            "PidsLimit=16": ("PidsLimit=-1", "PidsLimit=65", "PidsLimit=16 # note"),
            "size=16m": ("size=0m", "size=16m,size=8m", "ro,size=16m", "size=129m", "size=1.5m"),
            "/tmp:": ("/work:", "/tmp/sub:", "/tmp:rw,"),
            "ReadOnlyTmpfs=false": ("ReadOnlyTmpfs=true", "ReadOnlyTmpfs="),
            "[Unit]": ("[Unit]\nWants=other.service", "[Unit]\n[Unit]"),
            "[Service]": ("[Service]\nMemoryMax=64M", "[Service]\nExecStartPre=other"),
            "--no-hosts": ("--pids-limit=32", "--no-hosts --no-hosts", "--tmpfs=/work", "--env-file=f"),
        }.items():
            for value in bad:
                with self.subTest(value=value), self.assertRaises(ValueError):
                    quadlet_manifest(UNIT.replace(old.encode(), value.encode()), TARGET)

    def test_zipapp_outside_checkout(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp, "app.pyz")
            with zipfile.ZipFile(app, "w") as archive:
                for name in ("__main__.py", "preflight.py", "planner.py", "contract.py",
                             "schemas/report-v1.json", "LICENSE"):
                    archive.write(ROOT / name, name)
            self.invoke(UNIT, app=app)
            self.invoke(UNIT, 1, generation=6, app=app)
            self.invoke(b"[Container]", 2, app=app)

    def test_native_generator_dry_run(self):
        if not GENERATOR.is_file():
            self.skipTest("optional Linux Podman generator")
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "demo-site.container").write_bytes(UNIT)
            result = subprocess.run([GENERATOR, "--user", "--dryrun"], cwd=tmp,
                                    env=dict(os.environ, QUADLET_UNIT_DIRS=tmp),
                                    text=True, capture_output=True, check=True, timeout=15)
        line, = [s for s in (result.stdout + result.stderr).splitlines() if s.startswith("ExecStart=")]
        argv = shlex.split(line)
        self.assertIn("--cpus=0.25", argv)
        self.assertIn("--memory=128m", argv)
        self.assertEqual(argv[argv.index("--pids-limit") + 1], "16")
        self.assertEqual(argv[argv.index("--tmpfs") + 1], "/tmp:rw,nosuid,nodev,noexec,size=16m")
        self.assertIn(json.loads(NATIVE)["image"], argv)

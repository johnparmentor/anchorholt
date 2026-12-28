# SPDX-License-Identifier: Apache-2.0
"""Exercise the isolated launcher from a different, synthetic consumer directory."""
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
EXAMPLES = ROOT / "examples"


@unittest.skipUnless(sys.platform == "linux", "Linux Action")
class ActionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.workspace = self.base / "consumer with spaces"
        self.workspace.mkdir()
        (self.workspace / "inputs").mkdir()
        self.host = self.workspace / "inputs" / "host.json"
        self.host.write_bytes((EXAMPLES / "host.json").read_bytes())
        for name in ("site-next.json", "compose.json", "demo-site.container"):
            (self.workspace / name).write_bytes((EXAMPLES / name).read_bytes())
        for name in ("preflight.py", "contract.py", "json.py", "sitecustomize.py"):
            (self.workspace / name).write_text("raise RuntimeError('workspace shadow')")

    def invoke(self, code, **overrides):
        output = self.base / "out"
        output.write_text("")
        env = dict(os.environ, GITHUB_OUTPUT=str(output), RUNNER_TEMP=str(self.base),
                   GITHUB_WORKSPACE=str(self.workspace), PYTHONPATH=str(self.workspace),
                   AH_FORMAT="manifest", AH_CANDIDATE="site-next.json",
                   AH_SNAPSHOT="./inputs/host.json", AH_TARGET="demo-site", AH_GENERATION="7")
        env.update(overrides)
        p = subprocess.run([sys.executable, "-ISB", ROOT / "action_runner.py"], timeout=5,
                           cwd=self.workspace, capture_output=True, env=env)
        self.assertEqual(p.returncode, code, p.stderr)
        status = ("fits", "refused", "invalid")[code]
        self.assertEqual(p.stdout, f"Anchorholt: {status} (exit {code}).\n".encode())
        self.assertEqual(p.stderr, b"")
        outputs = dict(line.split("=", 1) for line in output.read_text().splitlines())
        path = Path(outputs.pop("report-path"))
        self.assertEqual(outputs, {"status": status, "exit-code": str(code)})
        self.assertEqual(path.parent, self.base)
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertNotIn(b"private-value", path.read_bytes())
        self.assertEqual(json.loads(path.read_bytes())["status"], status)
        return path

    def test_cli_parity(self):
        for fmt, command, file in (("manifest", "check-update", "site-next.json"),
                                   ("compose", "check-compose", "compose.json"),
                                   ("quadlet", "check-quadlet", "demo-site.container")):
            path = self.invoke(0, AH_FORMAT=fmt, AH_CANDIDATE=file)
            cli = subprocess.check_output([sys.executable, "-ESBs", ROOT / "preflight.py", command,
                                           self.host, self.workspace / file, "--target", "demo-site",
                                           "--generation", "7"])
            self.assertEqual(path.read_bytes(), cli)
        self.invoke(1, AH_GENERATION="6")

    def test_budget_and_unique_reports(self):
        doc = json.loads(self.host.read_bytes())
        doc["capacity"]["memoryMiB"] = 300
        self.host.write_text(json.dumps(doc))
        path = self.invoke(1)
        self.assertEqual(json.loads(path.read_bytes())["shortfall"], {"memoryMiB": 84})
        self.assertNotEqual(path, self.invoke(1))

    def test_special_files_and_escape(self):
        (self.workspace / "link").symlink_to(self.host)
        (self.workspace / "folder").symlink_to(self.host.parent)
        os.mkfifo(self.workspace / "pipe")
        for name in ("link", "folder/host.json", "pipe", "inputs", str(self.host),
                     "../consumer with spaces/inputs/host.json", "", "inputs//host.json"):
            with self.subTest(name=name):
                self.invoke(2, AH_SNAPSHOT=name)
        os.link(self.host, self.workspace / "hard")
        self.invoke(2, AH_SNAPSHOT="hard")

    def test_input_limits_and_redaction(self):
        for key in ("AH_TARGET", "AH_GENERATION", "AH_FORMAT", "AH_CANDIDATE", "AH_SNAPSHOT"):
            self.invoke(2, **{key: "private-value\nstatus=fits"})
        for data in (b"", b"private-value", b" " * 4097):
            (self.workspace / "site-next.json").write_bytes(data)
            self.invoke(2)
        literal = "a file;$(echo private-value).json"
        (self.workspace / literal).write_bytes((EXAMPLES / "site-next.json").read_bytes())
        self.invoke(0, AH_CANDIDATE=literal)

    def test_missing_output_file_fails_closed(self):
        env = dict(os.environ, GITHUB_OUTPUT=str(self.workspace), RUNNER_TEMP=str(self.base),
                   GITHUB_WORKSPACE=str(self.workspace), AH_FORMAT="manifest",
                   AH_CANDIDATE="site-next.json", AH_SNAPSHOT="inputs/host.json",
                   AH_TARGET="demo-site", AH_GENERATION="7")
        p = subprocess.run([sys.executable, "-ISB", ROOT / "action_runner.py"], env=env,
                           cwd=self.workspace, capture_output=True, timeout=5)
        self.assertEqual(p.returncode, 2)
        self.assertNotIn(b"Traceback", p.stderr)
        self.assertNotIn(b"fits", p.stdout)

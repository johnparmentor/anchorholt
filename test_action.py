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
from unittest.mock import patch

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
        self.summary = self.base / "summary.md"
        (self.workspace / "inputs").mkdir()
        self.host = self.workspace / "inputs" / "host.json"
        self.host.write_bytes((EXAMPLES / "host.json").read_bytes())
        for name in ("site-next.json", "compose.json", "demo-site.container"):
            (self.workspace / name).write_bytes((EXAMPLES / name).read_bytes())
        for name in ("preflight.py", "contract.py", "json.py", "sitecustomize.py"):
            (self.workspace / name).write_text("raise RuntimeError('workspace shadow')")

    def invoke(self, code, *, warning=False, **overrides):
        output = self.base / "out"
        output.write_text("")
        env = dict(os.environ, GITHUB_OUTPUT=str(output), RUNNER_TEMP=str(self.base),
                   GITHUB_WORKSPACE=str(self.workspace), PYTHONPATH=str(self.workspace),
                   AH_COMPARE="false", AH_FORMAT="manifest", AH_CANDIDATE="site-next.json",
                   AH_SNAPSHOT="./inputs/host.json", AH_TARGET="demo-site", AH_GENERATION="7")
        env.update(AH_SUMMARY="false", GITHUB_STEP_SUMMARY=str(self.summary))
        env.update(overrides)
        p = subprocess.run([sys.executable, "-ISB", ROOT / "action_runner.py"], timeout=5,
                           cwd=self.workspace, capture_output=True, env=env)
        self.assertEqual(p.returncode, code, p.stderr)
        status = ("fits", "refused", "invalid")[code]
        self.assertEqual(p.stdout, f"Anchorholt: {status} (exit {code}).\n".encode())
        expected = b"::warning::Anchorholt could not write the optional summary.\n" if warning else b""
        self.assertEqual(p.stderr, expected)
        outputs = dict(line.split("=", 1) for line in output.read_text().splitlines())
        path = Path(outputs.pop("report-path"))
        self.comparison = None
        if env["AH_COMPARE"] == "true" and env["AH_FORMAT"] in ("manifest", "compose", "quadlet"):
            extra = Path(outputs.pop("comparison-path"))
            self.assertNotEqual(extra, path)
            self.assertEqual(extra.parent, self.base)
            self.assertEqual(stat.S_IMODE(extra.stat().st_mode), 0o600)
            self.assertNotIn(b"private-value", extra.read_bytes())
            self.assertEqual(json.loads(extra.read_bytes())["overlap"], json.loads(path.read_bytes()))
            self.comparison = extra
        self.assertEqual(outputs, {"status": status, "exit-code": str(code)})
        self.assertEqual(path.parent, self.base)
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertNotIn(b"private-value", path.read_bytes())
        self.assertEqual(json.loads(path.read_bytes())["status"], status)
        return path

    def test_summary_opt_in(self):
        self.invoke(0)
        self.invoke(0, AH_COMPARE="true")
        for value in ("", "1", "True", "private-value"):
            self.invoke(2, AH_SUMMARY=value)
        self.assertFalse(self.summary.exists())
        self.summary.write_text("Earlier summary\n")
        self.invoke(0, AH_SUMMARY="true")
        self.assertEqual(self.summary.read_text(), "Earlier summary\n### Anchorholt capacity check\n\n"
                         "**Overlap** — Fits\n\nOverlap determines the check result. No deployment was performed.\n\n")

    def test_status_only(self):
        doc = json.loads(self.host.read_bytes())
        for budget, generation, code, outcome, alternative in (
                (512, "7", 0, "Fits", "Fits (requires interruption)"),
                (300, "7", 1, "Refused", "Fits (requires interruption)"),
                (200, "7", 1, "Refused", "Refused (requires interruption)"),
                (512, "6", 1, "Refused", "Unavailable"),
                (512, "private-value\n# injected", 2, "Invalid input", "Unavailable")):
            doc["capacity"]["memoryMiB"] = budget
            self.host.write_text(json.dumps(doc))
            self.summary.write_text("")
            self.invoke(code, AH_COMPARE="true", AH_SUMMARY="true", AH_GENERATION=generation)
            self.assertEqual(self.summary.read_text(), "### Anchorholt capacity check\n\n"
                             f"**Overlap** — {outcome}\n\n**Stop-first** — {alternative}\n\n"
                             "Overlap determines the check result. No deployment was performed.\n\n")

    def test_optional_summary_unwritable(self):
        for generation, code in (("7", 0), ("6", 1), ("0", 2)):
            self.invoke(code, AH_SUMMARY="true", AH_GENERATION=generation, warning=True,
                        GITHUB_STEP_SUMMARY="/dev/full")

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

    def test_comparison_parity(self):
        for fmt, file in (("manifest", "site-next.json"), ("compose", "compose.json"),
                          ("quadlet", "demo-site.container")):
            self.invoke(0, AH_COMPARE="true", AH_FORMAT=fmt, AH_CANDIDATE=file)
            cli = subprocess.check_output([sys.executable, "-ESBs", ROOT / "preflight.py",
                                           "compare-strategies", self.host, self.workspace / file,
                                           "--target", "demo-site", "--generation", "7", "--format", fmt])
            self.assertEqual(self.comparison.read_bytes(), cli)

    def test_comparison_refusals(self):
        for budget, expected in ((300, "fits"), (200, "refused")):
            doc = json.loads(self.host.read_bytes())
            doc["capacity"]["memoryMiB"] = budget
            self.host.write_text(json.dumps(doc))
            self.invoke(1, AH_COMPARE="true")
            self.assertEqual(json.loads(self.comparison.read_bytes())["stopFirst"]["status"], expected)
        self.invoke(1, AH_COMPARE="true", AH_GENERATION="6")
        self.assertIsNone(json.loads(self.comparison.read_bytes())["stopFirst"])
        self.invoke(2, AH_COMPARE="true", AH_TARGET="private-value!")
        self.assertIsNone(json.loads(self.comparison.read_bytes())["stopFirst"])

    def test_comparison_options(self):
        for value in ("", "1", "True", "false ", "private-value"):
            self.invoke(2, AH_COMPARE=value)
        self.invoke(2, AH_COMPARE="true", AH_FORMAT="private-value")

    def test_second_write_failure(self):
        import action_runner

        output = self.base / "out"
        env = dict(GITHUB_OUTPUT=str(output), RUNNER_TEMP=str(self.base), AH_COMPARE="true",
                   GITHUB_WORKSPACE=str(self.workspace), AH_FORMAT="manifest",
                   AH_CANDIDATE="site-next.json", AH_SNAPSHOT="inputs/host.json",
                   AH_TARGET="demo-site", AH_GENERATION="7")
        dump = json.dump

        def fail_comparison(data, stream, **kwargs):
            if data.get("kind") == "strategy-comparison":
                stream.write("{")
                raise OSError
            dump(data, stream, **kwargs)

        with patch.dict(os.environ, env), patch("action_runner.json.dump", fail_comparison), \
                patch("action_runner.workspace_read", wraps=action_runner.workspace_read) as read:
            with self.assertRaises(OSError):
                action_runner.main()
            self.assertEqual(read.call_count, 2)
        self.assertFalse(output.exists())
        self.assertEqual(list(self.base.glob("anchorholt-*.json")), [])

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

    def test_output_flush_failure(self):
        # Linux /dev/full opens successfully but rejects the buffered write on close.
        env = dict(os.environ, GITHUB_OUTPUT="/dev/full", RUNNER_TEMP=str(self.base),
                   GITHUB_WORKSPACE=str(self.workspace), AH_FORMAT="manifest", AH_COMPARE="true",
                   AH_CANDIDATE="site-next.json", AH_SNAPSHOT="inputs/host.json",
                   AH_TARGET="demo-site", AH_GENERATION="7")
        result = subprocess.run([sys.executable, "-ISB", ROOT / "action_runner.py"], env=env,
                                cwd=self.workspace, capture_output=True, timeout=5)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, b"")
        self.assertIn(b"could not write", result.stderr)
        self.assertEqual(list(self.base.glob("anchorholt-*.json")), [])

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
        self.assertEqual(list(self.base.glob("anchorholt-*.json")), [])

# SPDX-License-Identifier: Apache-2.0

from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent


class CommandTests(unittest.TestCase):
    def invoke(self, *args):
        return subprocess.run(
            [sys.executable, "-ISB", str(ROOT / "contract.py"), *args],
            capture_output=True, timeout=10,
        )

    def test_example(self):
        result = self.invoke(ROOT / "examples" / "site.json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, b"")

    def test_rejection_and_usage(self):
        self.assertEqual(self.invoke().returncode, 2)
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "input.json"
            self.assertEqual(self.invoke(path).returncode, 2)
            raw = (ROOT / "examples" / "site.json").read_bytes()
            for data in (raw.ljust(4097), b'{"sensitive-example":42}', b"[" * 2000 + b"]" * 2000):
                path.write_bytes(data)
                result = self.invoke(path)
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stdout, b"")
                self.assertNotIn(b"sensitive-example", result.stderr)
                self.assertNotIn(b"Traceback", result.stderr)

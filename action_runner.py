# SPDX-License-Identifier: Apache-2.0
"""Linux GitHub Actions entry point. Never import code from the consumer checkout."""
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
from types import SimpleNamespace

sys.path.append(str(Path(__file__).resolve().parent))
import preflight

COMMANDS = {"manifest": "check-update", "compose": "check-compose", "quadlet": "check-quadlet"}


def workspace_read(name, limit):
    """Walk relative to open directory descriptors. Never follow links or block on FIFOs."""
    parts = name.split("/")
    if not all(parts) or ".." in parts or "\\" in name or any(ord(c) < 32 for c in name):
        raise ValueError
    directory = os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW
    fd = os.open(os.environ["GITHUB_WORKSPACE"], directory)
    try:
        for component in parts[:-1]:
            child = os.open(component, directory, dir_fd=fd)
            os.close(fd)
            fd = child
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_NOCTTY
        with os.fdopen(os.open(parts[-1], flags, dir_fd=fd), "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not 0 < info.st_size <= limit:
                raise ValueError
            raw = stream.read(limit + 1)
            if len(raw) != info.st_size:
                raise ValueError
            return raw
    finally:
        os.close(fd)


def evaluate():
    env = os.environ
    try:
        args = SimpleNamespace(command=COMMANDS[env["AH_FORMAT"]], target=env["AH_TARGET"],
                               generation=env["AH_GENERATION"], snapshot=env["AH_SNAPSHOT"],
                               candidate=env["AH_CANDIDATE"])
        return preflight.check(args, reader=workspace_read)
    except (KeyError, ValueError, OSError, RecursionError):
        return 2, dict(status="invalid", reason="check snapshot, candidate and generation")


def main():
    if not sys.platform.startswith("linux") or sys.version_info < (3, 12):
        print("Anchorholt requires Linux and Python 3.12 or newer.", file=sys.stderr)
        return 2
    code, result = evaluate()
    directory = os.environ["RUNNER_TEMP"]
    if not os.path.isabs(directory) or any(ord(c) < 32 for c in directory):
        raise ValueError
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", prefix="anchorholt-",
                                     suffix=".json", dir=directory, delete=False) as report:
        json.dump(dict(schemaVersion=1, **result), report, sort_keys=True, separators=(",", ":"))
        report.write("\n")
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
        output.write(f"status={result['status']}\nexit-code={code}\nreport-path={report.name}\n")
    print(f"Anchorholt: {result['status']} (exit {code}).")
    return code


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, KeyError):
        print("Anchorholt could not write the report or step outputs.", file=sys.stderr)
        raise SystemExit(2)

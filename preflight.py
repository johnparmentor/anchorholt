# SPDX-License-Identifier: Apache-2.0
"""Offline single-host update check. No image or runtime access."""

import argparse
import hashlib
import json
import re

from contract import MAX_MANIFEST_BYTES, Resources, decode_document, valid_name
from planner import Active, MAX_WORKLOADS, OverBudget, Refusal, plan_update

MAX_SNAPSHOT_BYTES = 1 << 20
FIELDS = ("cpuMillis", "memoryMiB", "pids", "scratchMiB")


def read(path, limit):
    with open(path, "rb") as stream:
        raw = stream.read(limit + 1)
    if not 0 < len(raw) <= limit:
        raise ValueError
    return raw


def require_fields(obj, *keys):
    if type(obj) is not dict or obj.keys() != set(keys):
        raise ValueError


def parse_snapshot(snapshot):
    doc = decode_document(snapshot)
    require_fields(doc, "schemaVersion", "capacity", "current")
    if type(doc["schemaVersion"]) is not int or doc["schemaVersion"] != 1:
        raise ValueError
    budget = doc["capacity"]
    require_fields(budget, *FIELDS)
    entries = doc["current"]
    if type(entries) is not list or not 1 <= len(entries) <= MAX_WORKLOADS:
        raise ValueError
    current = []
    for entry in entries:
        require_fields(entry, "generation", "manifest")
        raw = json.dumps(entry["manifest"], separators=(",", ":")).encode("ascii")
        current.append(Active(raw, entry["generation"]))
    return tuple(current), Resources(*(budget[key] for key in FIELDS))


def resources(value):
    return dict(zip(FIELDS, (value.cpu_millis, value.memory_mib, value.pids, value.scratch_mib)))


def report(capacity, current, peak, steady):
    budget, high = resources(capacity), resources(peak)
    return dict(capacity=budget, current=resources(current), peak=high, steady=resources(steady),
                shortfall={k: high[k] - budget[k] for k in FIELDS if high[k] > budget[k]})


def check(args):
    if not re.fullmatch(r"[1-9][0-9]{0,18}", args.generation):
        raise ValueError
    if not valid_name(args.target):
        raise ValueError
    snapshot = read(args.snapshot, MAX_SNAPSHOT_BYTES)
    current, capacity = parse_snapshot(snapshot)
    candidate = read(args.candidate, MAX_MANIFEST_BYTES)
    inputs = dict(snapshotSha256=hashlib.sha256(snapshot).hexdigest(),
                  candidateSha256=hashlib.sha256(candidate).hexdigest(),
                  target=args.target, expectedGeneration=int(args.generation))
    try:
        plan = plan_update(current, candidate, target=args.target,
                           expected_generation=int(args.generation), capacity=capacity)
    except OverBudget as exc:
        return 1, dict(**inputs, status="refused", reason="overlap exceeds capacity",
                       **report(capacity, exc.current, exc.peak, exc.steady))
    except Refusal as exc:
        return 1, dict(**inputs, status="refused", reason=str(exc))
    return 0, dict(**inputs, status="fits", nextGeneration=plan.after.generation,
                   **report(capacity, plan.current_usage, plan.peak_usage, plan.steady_usage))


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("command", choices=["check-update"])
    parser.add_argument("snapshot")
    parser.add_argument("candidate")
    parser.add_argument("--target", required=True)
    parser.add_argument("--generation", required=True)
    args = parser.parse_args()
    try:
        code, result = check(args)
    except (ValueError, OSError, RecursionError):
        code, result = 2, dict(status="invalid", reason="check snapshot, candidate and generation")
    print(json.dumps(dict(schemaVersion=1, **result), sort_keys=True, separators=(",", ":")))
    return code


if __name__ == "__main__":
    raise SystemExit(main())

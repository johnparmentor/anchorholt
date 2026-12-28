# SPDX-License-Identifier: Apache-2.0
"""Offline single-host update check. No image or runtime access."""

import argparse
import hashlib
import json
import re
import sys

import contract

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


class ComposeError(ValueError):
    """Fixed diagnostics only. Rendered configurations can contain secrets."""


class DecimalToken(str):
    """Preserve decimal spelling without confusing JSON numbers and strings."""


def compose_fields(obj, allowed):
    if type(obj) is not dict or not obj.keys() <= allowed:
        raise ComposeError("unsupported Compose fields or structure")


def whole_mib(value):
    if type(value) is str and re.fullmatch(r"[1-9][0-9]{0,14}", value):
        value = int(value)
    if type(value) is not int or value <= 0 or value % (1 << 20):
        raise ComposeError("expected a positive byte count in whole MiB")
    return value >> 20


def millicpus(value):
    # Compose emits numbers. Some versions stringify the canonical CPU value.
    if type(value) not in (int, str, DecimalToken):
        raise ComposeError("missing or invalid CPU limit")
    match = re.fullmatch(r"([01])(?:[.]([0-9]{1,3})0*)?", str(value))
    if not match:
        raise ComposeError("expected CPU in exact thousandths")
    return int(match[1]) * 1000 + int((match[2] or "").ljust(3, "0"))


def compose_limits(service):
    deploy = service.get("deploy", {})
    compose_fields(deploy, {"replicas", "resources", "placement", "mode"})
    replicas = deploy.get("replicas", 1)
    if (type(replicas) is not int or replicas != 1 or deploy.get("mode", "replicated") != "replicated"
            or deploy.get("placement", {}) != {}):
        raise ComposeError("expected one replicated service without placement constraints")
    direct = {"cpus", "mem_limit", "pids_limit"}
    if "resources" not in deploy:
        return service.get("cpus"), service.get("mem_limit"), service.get("pids_limit")
    if direct.intersection(service):
        raise ComposeError("choose service or deploy limits, not both")
    resources = deploy["resources"]
    compose_fields(resources, {"limits"})
    limits = resources.get("limits")
    compose_fields(limits, {"cpus", "memory", "pids"})
    return limits.get("cpus"), limits.get("memory"), limits.get("pids")


def compose_scratch(service):
    mounts = service.get("volumes")
    if type(mounts) is not list or len(mounts) != 1:
        raise ComposeError("expected one long-form tmpfs volume at /tmp")
    mount = mounts[0]
    compose_fields(mount, {"type", "target", "tmpfs", "read_only"})
    if (mount.get("type") != "tmpfs" or mount.get("target") != "/tmp"
            or mount.get("read_only", False) is not False):
        raise ComposeError("expected writable tmpfs at /tmp")
    options = mount.get("tmpfs")
    compose_fields(options, {"size"})
    return whole_mib(options.get("size"))


def compose_manifest(raw, target):
    doc = contract.decode_numbers(raw, DecimalToken)
    compose_fields(doc, {"name", "services", "networks"})
    services = doc.get("services")
    if type(services) is not dict or services.keys() != {target}:
        raise ComposeError("render only the target service")
    service = services[target]
    compose_fields(service, {"image", "cpus", "mem_limit", "pids_limit", "deploy", "volumes",
                             "networks", "network_mode", "command", "entrypoint", "environment",
                             "labels", "restart", "read_only", "user", "ports", "healthcheck"})
    cpu, memory, pids = compose_limits(service)
    if type(pids) is not int:
        raise ComposeError("expected an integer PID limit")
    limits = dict(cpuMillis=millicpus(cpu), memoryMiB=whole_mib(memory),
                  pids=pids, scratchMiB=compose_scratch(service))
    manifest = dict(schemaVersion=1, name=target, image=service.get("image"), resources=limits)
    result = json.dumps(manifest, separators=(",", ":")).encode("ascii")
    try:
        contract.validate(result)
    except contract.ManifestError:
        raise ComposeError("check the pinned image and v1 resource ranges") from None
    return result


def check(args):
    if not re.fullmatch(r"[1-9][0-9]{0,18}", args.generation):
        raise ValueError
    if not valid_name(args.target):
        raise ValueError
    snapshot = read(args.snapshot, MAX_SNAPSHOT_BYTES)
    current, capacity = parse_snapshot(snapshot)
    compose = args.command == "check-compose"
    candidate = read(args.candidate, MAX_SNAPSHOT_BYTES if compose else MAX_MANIFEST_BYTES)
    proposed = compose_manifest(candidate, args.target) if compose else candidate
    inputs = dict(snapshotSha256=hashlib.sha256(snapshot).hexdigest(),
                  candidateSha256=hashlib.sha256(candidate).hexdigest(),
                  target=args.target, expectedGeneration=int(args.generation))
    try:
        plan = plan_update(current, proposed, target=args.target,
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
    parser.add_argument("command", choices=["check-update", "check-compose"])
    parser.add_argument("snapshot")
    parser.add_argument("candidate")
    parser.add_argument("--target", required=True)
    parser.add_argument("--generation", required=True)
    args = parser.parse_args()
    try:
        code, result = check(args)
    except (ValueError, OSError, RecursionError) as exc:
        if isinstance(exc, ComposeError):
            print(str(exc), file=sys.stderr)
        code, result = 2, dict(status="invalid", reason="check snapshot, candidate and generation")
    print(json.dumps(dict(schemaVersion=1, **result), sort_keys=True, separators=(",", ":")))
    return code


if __name__ == "__main__":
    raise SystemExit(main())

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
    return adapted_manifest(target, service.get("image"), limits, ComposeError)


def adapted_manifest(target, image, limits, error):
    manifest = dict(schemaVersion=1, name=target, image=image, resources=limits)
    result = json.dumps(manifest, separators=(",", ":")).encode("ascii")
    try:
        contract.validate(result)
    except contract.ManifestError:
        raise error("check the pinned image and v1 resource ranges") from None
    return result


class QuadletError(ValueError):
    """Never echo unit text or file paths in a diagnostic."""


# Only literal declarations. No interpolation, includes, or unit merging.
QUADLET_KEYS = {
    "Unit": {"Description", "StartLimitIntervalSec", "StartLimitBurst", "After"},
    "Container": {"Image", "ContainerName", "PidsLimit", "Tmpfs", "PodmanArgs",
                  "Pull", "Network", "ReadOnly", "ReadOnlyTmpfs", "DropCapability",
                  "NoNewPrivileges", "UserNS", "User", "Group", "Environment", "Volume"},
    "Service": {"Restart", "RestartSec", "RuntimeDirectory", "RuntimeDirectoryMode",
                "TimeoutStartSec", "TimeoutStopSec"},
    "Install": {"WantedBy"},
}


def quadlet_fields(raw):
    text = raw.decode("utf-8").replace("\r\n", "\n")
    if re.search(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u2028\u2029\ufeff]", text):
        raise QuadletError("unsupported control character or encoding")
    sections = {}
    section = None
    volumes = set()
    for line in text.split("\n"):
        line = line.strip(" \t")
        if line.endswith("\\"):
            raise QuadletError("line continuations are unsupported")
        if not line or line.startswith(("#", ";")):
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1]
            if section not in QUADLET_KEYS or section in sections:
                raise QuadletError("unsupported or repeated section")
            sections[section] = {}
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(" \t"), value.strip(" \t")
        if not value or key not in QUADLET_KEYS.get(section, ()):
            raise QuadletError("unsupported or empty Quadlet directive")
        if key == "Volume":
            # Only explicit bind paths. Never follow or resolve the source.
            mount = re.fullmatch(r"(?:%[th])?(?:/[a-zA-Z0-9_.-]+)+:(/[a-zA-Z0-9_-]+):(ro|rw)", value)
            if not mount or mount[1] == "/tmp" or mount[1] in volumes:
                raise QuadletError("unsupported or conflicting bind mount")
            volumes.add(mount[1])
            continue
        if key in sections[section] or any(c in value for c in "\\%$\"'"):
            raise QuadletError("duplicate or nonliteral Quadlet directive")
        sections[section][key] = value
    fields = sections.get("Container", {})
    if not {"Image", "PidsLimit", "Tmpfs", "PodmanArgs"} <= fields.keys():
        raise QuadletError("expected Image, PidsLimit, Tmpfs and PodmanArgs")
    return fields


def quadlet_mib(value):
    match = re.fullmatch(r"([1-9][0-9]{0,5})[mM]", value)
    if not match:
        raise QuadletError("expected an integer size with m suffix")
    return int(match[1])


def quadlet_scratch(value):
    target, _, options = value.partition(":")
    parts = options.split(",")
    sizes = [p[5:] for p in parts if p.startswith("size=")]
    if (target != "/tmp" or len(sizes) != 1 or len(set(parts)) != len(parts)
            or not set(parts) <= {"rw", "nosuid", "nodev", "noexec", "size=" + sizes[0]}):
        raise QuadletError("expected one writable /tmp tmpfs with an explicit size")
    return quadlet_mib(sizes[0])


def quadlet_manifest(raw, target):
    fields = quadlet_fields(raw)
    if fields.get("ReadOnly", "false") not in {"true", "false"}:
        raise QuadletError("expected a literal ReadOnly boolean")
    if fields.get("ReadOnlyTmpfs", "false") != "false" or (
            fields.get("ReadOnly") == "true" and "ReadOnlyTmpfs" not in fields):
        raise QuadletError("disable implicit mounts with ReadOnlyTmpfs=false")
    if fields.get("Network", "none") not in {"none", "bridge", "host", "private", "pasta", "slirp4netns"}:
        raise QuadletError("unsupported network or unit dependency")
    if fields.get("ContainerName", target) != target:
        raise QuadletError("explicit ContainerName must match the target")
    if not re.fullmatch(r"[1-9][0-9]{0,4}", fields["PidsLimit"]):
        raise QuadletError("expected a positive integer PidsLimit")
    flags = {}
    for token in re.split(r"[ \t]+", fields["PodmanArgs"]):
        name, _, value = token.partition("=")
        if name in flags or (name not in {"--cpus", "--memory"} and token != "--no-hosts"):
            raise QuadletError("unsupported or duplicate PodmanArgs option")
        flags[name] = value
    try:
        cpu = millicpus(flags.get("--cpus"))
    except ComposeError:
        raise QuadletError("expected --cpus in exact thousandths") from None
    limits = dict(cpuMillis=cpu, memoryMiB=quadlet_mib(flags.get("--memory", "")),
                  pids=int(fields["PidsLimit"]), scratchMiB=quadlet_scratch(fields["Tmpfs"]))
    return adapted_manifest(target, fields["Image"], limits, QuadletError)


ADAPTERS = {"check-compose": compose_manifest, "check-quadlet": quadlet_manifest}


def check(args, reader=read):
    if not re.fullmatch(r"[1-9][0-9]{0,18}", args.generation):
        raise ValueError
    if not valid_name(args.target):
        raise ValueError
    snapshot = reader(args.snapshot, MAX_SNAPSHOT_BYTES)
    current, capacity = parse_snapshot(snapshot)
    adapter = ADAPTERS.get(args.command)
    candidate = reader(args.candidate, MAX_SNAPSHOT_BYTES if adapter else MAX_MANIFEST_BYTES)
    proposed = adapter(candidate, args.target) if adapter else candidate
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


FORMATS = {"manifest": "check-update", "compose": "check-compose", "quadlet": "check-quadlet"}


def compare_strategies(overlap, candidate_format):
    """Compare the same validated inputs without changing the admission decision."""
    stop = None
    if "peak" in overlap:
        # While stopped only neighbors remain, so neither endpoint can be skipped.
        peak = {k: max(overlap["current"][k], overlap["steady"][k]) for k in FIELDS}
        budget = overlap["capacity"]
        deficit = {k: peak[k] - budget[k] for k in FIELDS if peak[k] > budget[k]}
        stop = dict(status="refused" if deficit else "fits", requiresInterruption=True,
                    peak=peak, shortfall=deficit,
                    peakSavings={k: overlap["peak"][k] - peak[k] for k in FIELDS})
    return dict(schemaVersion=1, kind="strategy-comparison", format=candidate_format,
                overlap=overlap, stopFirst=stop)


def print_table(comparison):
    overlap, stop = comparison["overlap"], comparison["stopFirst"]
    if stop is None:
        print(f'Comparison unavailable ({overlap["status"]}): {overlap["reason"]}')
        return
    rows = [("Resource", "Budget", "Current", "Steady", "Overlap", "Short", "Stop-first", "Short", "Saved")]
    for k in FIELDS:
        rows.append((k, overlap["capacity"][k], overlap["current"][k], overlap["steady"][k],
                     overlap["peak"][k], overlap["shortfall"].get(k, 0),
                     stop["peak"][k], stop["shortfall"].get(k, 0), stop["peakSavings"][k]))
    widths = [max(len(str(value)) for value in column) for column in zip(*rows)]
    for row in rows:
        print("  ".join(str(value).rjust(width) for value, width in zip(row, widths)))
    print(f'Overlap (exit decision): {overlap["status"]}. '
          f'Stop-first: {stop["status"]} (requires interruption).')


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("command", choices=[*FORMATS.values(), "compare-strategies"])
    parser.add_argument("snapshot")
    parser.add_argument("candidate")
    parser.add_argument("--target", required=True)
    parser.add_argument("--generation", required=True)
    parser.add_argument("--format", choices=FORMATS, help="comparison input format (default manifest)")
    parser.add_argument("--table", action="store_true", help="print a comparison table instead of JSON")
    args = parser.parse_args()
    compare = args.command == "compare-strategies"
    if compare:
        args.format = args.format or "manifest"
        args.command = FORMATS[args.format]
    elif args.format or args.table:
        parser.error("--format and --table require compare-strategies")
    try:
        code, result = check(args)
    except (ValueError, OSError, RecursionError) as exc:
        if isinstance(exc, (ComposeError, QuadletError)):
            print(str(exc), file=sys.stderr)
        code, result = 2, dict(status="invalid", reason="check snapshot, candidate and generation")
    result = dict(schemaVersion=1, **result)
    if compare:
        result = compare_strategies(result, args.format)
    if args.table:
        print_table(result)
    else:
        print(json.dumps(result, sort_keys=True, separators=(",", ":")))
    return code


if __name__ == "__main__":
    raise SystemExit(main())

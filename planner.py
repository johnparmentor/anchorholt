# SPDX-License-Identifier: Apache-2.0

"""Pure planning for one workload replacement. No runtime or image verification."""

from dataclasses import asdict, dataclass
import hashlib
import json

import contract

MAX_WORKLOADS = 128
MAX_COUNTER = (1 << 63) - 1
_RESOURCE_FIELDS = ("cpu_millis", "memory_mib", "pids", "scratch_mib")


class PlanError(ValueError):
    """The supplied snapshot or replacement cannot produce a plan."""


class Refusal(PlanError):
    """Valid inputs, but the requested transition cannot proceed."""


class OverBudget(Refusal):
    def __init__(self, field, current, peak, steady):
        super().__init__("overlap exceeds host capacity: " + field)
        self.current = current
        self.peak = peak
        self.steady = steady


@dataclass(frozen=True, slots=True)
class Active:
    manifest: bytes
    generation: int


@dataclass(frozen=True, slots=True)
class Revision:
    workload: contract.Workload
    generation: int


@dataclass(frozen=True, slots=True)
class UpdatePlan:
    before: Revision
    after: Revision
    capacity: contract.Resources
    current_usage: contract.Resources
    peak_usage: contract.Resources
    steady_usage: contract.Resources
    snapshot_sha256: str

    @property
    def rollback_image(self) -> str:
        """Prior image reference only, not trusted or verified recoverable."""
        return self.before.workload.image


def _generation(value):
    return type(value) is int and 1 <= value <= MAX_COUNTER


def _manifest(raw, source):
    try:
        return contract.validate(raw)
    except contract.ManifestError:
        raise PlanError(f"invalid {source} manifest") from None


def _values(resources):
    return tuple(getattr(resources, name) for name in _RESOURCE_FIELDS)


def _snapshot_pin(revisions, capacity):
    document = {"schema": "anchorholt-update-snapshot-v1", "capacity": asdict(capacity),
                "current": [asdict(revisions[name]) for name in sorted(revisions)]}
    encoded = json.dumps(document, sort_keys=True, separators=(",", ":")).encode("ascii")
    return hashlib.sha256(encoded).hexdigest()


def plan_update(current: tuple[Active, ...], proposed: bytes, *, target: str,
                expected_generation: int, capacity: contract.Resources) -> UpdatePlan:
    """Plan replacement of one existing workload against a supplied snapshot.

    Charge all four limits for both old and new target revisions during the
    overlap, plus every neighbor's limits. The supplied capacity is the usable
    workload budget after host reserves. No workloads or inputs are changed;
    any future executor must independently recheck live state and capacity.
    """
    if type(current) is not tuple or not 1 <= len(current) <= MAX_WORKLOADS:
        raise PlanError("invalid current snapshot")
    if type(target) is not str or not _generation(expected_generation):
        raise PlanError("invalid update precondition")
    if type(capacity) is not contract.Resources or not all(
            type(n) is int and 1 <= n <= MAX_COUNTER for n in _values(capacity)):
        raise PlanError("invalid host capacity")

    revisions = {}
    totals = [0] * len(_RESOURCE_FIELDS)
    for active in current:
        if type(active) is not Active or not _generation(active.generation):
            raise PlanError("invalid current revision")
        workload = _manifest(active.manifest, "current")
        if workload.name in revisions:
            raise PlanError("duplicate current workload")
        revisions[workload.name] = Revision(workload, active.generation)
        for i, value in enumerate(_values(workload.resources)):
            totals[i] += value

    replacement = _manifest(proposed, "proposed")
    if replacement.name != target:
        raise Refusal("proposed workload does not match target")
    before = revisions.get(target)
    if before is None:
        raise Refusal("target workload is not current")
    if before.generation != expected_generation:
        raise Refusal("stale target generation")
    if before.generation == MAX_COUNTER:
        raise Refusal("target generation exhausted")
    if replacement == before.workload:
        raise Refusal("replacement does not change the workload")

    new_limits = _values(replacement.resources)
    old_limits = _values(before.workload.resources)
    peak = tuple(a + b for a, b in zip(totals, new_limits))
    steady = contract.Resources(*(used - old for used, old in zip(peak, old_limits)))
    for field, used, limit in zip(_RESOURCE_FIELDS, peak, _values(capacity)):
        if used > limit:
            raise OverBudget(field, contract.Resources(*totals), contract.Resources(*peak), steady)
    return UpdatePlan(before, Revision(replacement, before.generation + 1), capacity,
                      contract.Resources(*totals), contract.Resources(*peak), steady,
                      _snapshot_pin(revisions, capacity))

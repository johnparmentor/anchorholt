# SPDX-License-Identifier: Apache-2.0

"""Synthetic tests for offline, single-workload replacement planning."""

from dataclasses import FrozenInstanceError, replace
import json
import unittest

from contract import Resources
from planner import Active, MAX_COUNTER, MAX_WORKLOADS, PlanError, plan_update


def manifest(name, digest_char, resources=Resources(200, 64, 8, 16), *, pretty=False):
    return json.dumps({"schemaVersion": 1, "name": name,
                       "image": f"registry.example.org/demo/{name}@sha256:" + digest_char * 64,
                       "resources": {"cpuMillis": resources.cpu_millis, "memoryMiB": resources.memory_mib,
                                     "pids": resources.pids, "scratchMiB": resources.scratch_mib}},
                      indent=2 if pretty else None).encode("utf-8")


class PlannerTests(unittest.TestCase):
    def setUp(self):
        self.site = Active(manifest("site", "a"), 3)
        self.api = Active(manifest("api", "b", Resources(300, 128, 16, 20)), 9)
        self.current = (self.site, self.api)
        self.replacement = manifest("site", "c", Resources(400, 96, 12, 24))
        self.capacity = Resources(900, 288, 36, 60)  # exactly the overlap, in all four dimensions

    def plan(self, **changes):
        arguments = dict(current=self.current, proposed=self.replacement, target="site",
                         expected_generation=3, capacity=self.capacity)
        arguments.update(changes)
        return plan_update(**arguments)

    def test_atomic_one_app_plan_and_prior_image(self):
        original = self.current
        result = self.plan()
        self.assertEqual((result.before.workload.name, result.before.generation), ("site", 3))
        self.assertEqual((result.after.workload.name, result.after.generation), ("site", 4))
        self.assertTrue(result.rollback_image.endswith("a" * 64))
        self.assertTrue(result.after.workload.image.endswith("c" * 64))
        self.assertEqual(self.current, original)
        self.assertEqual(self.current[1], Active(manifest("api", "b", Resources(300, 128, 16, 20)), 9))
        self.assertIs(self.current[1], self.api)
        with self.assertRaises(FrozenInstanceError):
            result.after.generation = 8
        with self.assertRaises(FrozenInstanceError):
            result.steady_usage.pids = 48

    def test_all_four_budgets_charge_old_new_and_neighbor(self):
        result = self.plan()
        self.assertEqual(result.current_usage, Resources(500, 192, 24, 36))
        self.assertEqual(result.peak_usage, self.capacity)
        self.assertEqual(result.steady_usage, Resources(700, 224, 28, 44))
        for field in ("cpu_millis", "memory_mib", "pids", "scratch_mib"):
            with self.subTest(field=field), self.assertRaisesRegex(PlanError, "overlap exceeds.*" + field):
                self.plan(capacity=replace(self.capacity, **{field: getattr(self.capacity, field) - 1}))
        with self.assertRaisesRegex(PlanError, "overlap exceeds"):
            self.plan(capacity=result.steady_usage)

    def test_stale_wrong_missing_or_exhausted_target(self):
        cases = ((dict(expected_generation=2), "stale target generation"),
                 (dict(expected_generation=True), "invalid update precondition"),
                 (dict(target="api"), "does not match target"),
                 (dict(current=(self.api,)), "target workload is not current"),
                 (dict(current=(replace(self.site, generation=MAX_COUNTER), self.api),
                       expected_generation=MAX_COUNTER), "generation exhausted"))
        for changes, message in cases:
            with self.subTest(message=message), self.assertRaisesRegex(PlanError, message):
                self.plan(**changes)
        self.assertEqual((self.site.generation, self.api.generation), (3, 9))

    def test_strict_contract_for_proposed_and_every_current_manifest(self):
        for raw in (self.replacement.replace(b'"name":', b'"name":"site","name":', 1),
                    self.replacement.replace(b'"name":', b'"privileged":true,"name":', 1),
                    self.replacement.replace(b"@sha256:" + b"c" * 64, b":latest"),
                    self.replacement.decode()):
            with self.subTest(raw=raw), self.assertRaisesRegex(PlanError, "invalid proposed manifest"):
                self.plan(proposed=raw)
        bad_neighbor = replace(self.api, manifest=self.api.manifest.replace(b'"pids": 16', b'"pids": true'))
        with self.assertRaisesRegex(PlanError, "invalid current manifest"):
            self.plan(current=(self.site, bad_neighbor))

    def test_duplicate_bad_generation_snapshot_and_bad_capacity(self):
        for current, message in (((self.site, replace(self.site, generation=5)), "duplicate current workload"),
                                 ((self.site, replace(self.api, generation=False)), "invalid current revision"),
                                 (list(self.current), "invalid current snapshot"),
                                 ((self.site,) * (MAX_WORKLOADS + 1), "invalid current snapshot")):
            with self.subTest(message=message), self.assertRaisesRegex(PlanError, message):
                self.plan(current=current)
        for bad in (False, 0, -1, 1000.0, MAX_COUNTER + 1):
            with self.subTest(bad=bad), self.assertRaisesRegex(PlanError, "invalid host capacity"):
                self.plan(capacity=replace(self.capacity, scratch_mib=bad))

    def test_deterministic_snapshot_binds_neighbors_and_capacity(self):
        original = self.plan()
        self.assertEqual(self.plan(current=tuple(reversed(self.current))), original)
        self.assertEqual(self.plan(current=(replace(self.site, manifest=manifest("site", "a", pretty=True)),
                                            self.api)), original)
        changed_neighbor = self.plan(current=(self.site, replace(self.api, generation=10)))
        self.assertEqual(changed_neighbor.after, original.after)
        self.assertNotEqual(changed_neighbor.snapshot_sha256, original.snapshot_sha256)
        changed_capacity = self.plan(capacity=replace(self.capacity, pids=self.capacity.pids + 1))
        self.assertNotEqual(changed_capacity.snapshot_sha256, original.snapshot_sha256)

    def test_no_op_refuses_but_resource_only_update_can_plan(self):
        with self.assertRaisesRegex(PlanError, "does not change"):
            self.plan(proposed=manifest("site", "a", pretty=True))
        result = self.plan(proposed=manifest("site", "a", Resources(300, 64, 8, 16)))
        self.assertEqual(result.after.workload.image, result.rollback_image)
        self.assertEqual(result.after.workload.resources.cpu_millis, 300)


if __name__ == "__main__":
    unittest.main()

# SPDX-License-Identifier: Apache-2.0

"""Synthetic tests for the offline manifest contract."""

import json
import unittest

from contract import MAX_MANIFEST_BYTES, ManifestError, Resources, Workload, validate

IMAGE = "registry.example.org/team/service@sha256:" + "ab" * 32


def document(**changes):
    value = {"schemaVersion": 1, "name": "demo-web", "image": IMAGE,
             "resources": {"cpuMillis": 250, "memoryMiB": 64, "pids": 16, "scratchMiB": 8}}
    return value | changes


def wire(value):
    return json.dumps(value, separators=(",", ":")).encode("utf-8")


class ContractTests(unittest.TestCase):
    def test_valid_manifest_returns_typed_configuration(self):
        self.assertEqual(validate(wire(document())), Workload("demo-web", IMAGE, Resources(250, 64, 16, 8)))

    def test_duplicate_top_nested_and_decoded_keys(self):
        raw = wire(document())
        for bad in (raw.replace(b'"name":', b'"name":"other","name":'),
                    raw.replace(b'"cpuMillis":', b'"cpuMillis":100,"cpuMillis":'),
                    raw.replace(b'"name":', b'"n\\u0061me":"other","name":')):
            with self.subTest(bad=bad), self.assertRaisesRegex(ManifestError, "duplicate key"):
                validate(bad)

    def test_closed_schema_and_version(self):
        for bad in ([], document(command=["anything"]), document(privileged=True),
                    document(resources=document()["resources"] | {"devices": []}),
                    document(resources={"cpuMillis": 250}), document(resources=[]),
                    {key: value for key, value in document().items() if key != "image"},
                    document(schemaVersion=2), document(schemaVersion=True), document(schemaVersion="1")):
            with self.subTest(bad=bad), self.assertRaises(ManifestError):
                validate(wire(bad))

    def test_invalid_names(self):
        for name in ("", "a" * 64, "../demo", "demo/other", "DEMO", "demo_2", "-test", "test-",
                     "test--next", "demo\n", "démo", "1demo", 42, None):
            with self.subTest(name=name), self.assertRaisesRegex(ManifestError, "invalid workload name"):
                validate(wire(document(name=name)))
        self.assertEqual(validate(wire(document(name="a" * 63))).name, "a" * 63)

    def test_only_explicit_digest_pinned_registry_images(self):
        digest = "@sha256:" + "ab" * 32
        for image in ("service:latest", "registry.example.org/team/service", "team/service" + digest,
                      "registry.example.org/team/service:v1" + digest, "https://registry.example.org/service" + digest,
                      "registry.example.org//service" + digest, "registry.example.org/team/../service" + digest,
                      "registry.example.org/team/service@sha256:" + "aa" * 31,
                      "registry.example.org/team/service@sha256:" + "AA" * 32,
                      "registry.example.org/team/service@sha256:" + "00" * 32, IMAGE + "\n", None):
            with self.subTest(image=image), self.assertRaisesRegex(ManifestError, "digest-pinned"):
                validate(wire(document(image=image)))

    def test_limits_are_closed_and_integer_only(self):
        bounds = {"cpuMillis": (100, 1000), "memoryMiB": (32, 512),
                  "pids": (4, 64), "scratchMiB": (1, 128)}
        for key, (lo, hi) in bounds.items():
            for ok in (lo, hi):
                validate(wire(document(resources=document()["resources"] | {key: ok})))
            for bad in (lo - 1, hi + 1, -1, True, float(lo), str(lo), None):
                with self.subTest(key=key, value=bad), self.assertRaises(ManifestError):
                    validate(wire(document(resources=document()["resources"] | {key: bad})))

    def test_byte_bound_is_inclusive_and_input_type_is_strict(self):
        raw = wire(document())
        at_cap = raw.ljust(MAX_MANIFEST_BYTES, b" ")
        self.assertEqual(validate(at_cap).image, IMAGE)
        for bad in (at_cap + b" ", b"", raw.decode(), bytearray(raw)):
            with self.assertRaisesRegex(ManifestError, "byte limit"):
                validate(bad)

    def test_malformed_encoding_and_nonstandard_json_refuse(self):
        raw = wire(document())
        for bad in (b"\xef\xbb\xbf" + raw, b"\xff", raw + b"{}", b"[" * 2000 + b"]" * 2000,
                    raw.replace(b"250", b"NaN"), raw.replace(b"250", b"Infinity"),
                    raw.replace(b"250", b"1e2"), raw.replace(b"250", b"9" * 3000)):
            with self.subTest(size=len(bad)), self.assertRaises(ManifestError):
                validate(bad)


if __name__ == "__main__":
    unittest.main()

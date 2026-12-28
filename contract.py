# SPDX-License-Identifier: Apache-2.0

"""Offline workload manifest v1 parser. No image lookup or execution."""

from dataclasses import dataclass
import json
import re

MAX_MANIFEST_BYTES = 4096
_NAME = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*", re.ASCII)
_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
_REGISTRY = re.compile(rf"(?:{_LABEL}\.)+[a-z](?:[a-z0-9-]{{0,61}}[a-z0-9])?", re.ASCII)
_COMPONENT = re.compile(r"[a-z0-9]+(?:[._-][a-z0-9]+)*", re.ASCII)
_DIGEST = re.compile(r"sha256:[0-9a-f]{64}", re.ASCII)
_LIMITS = (
    ("cpuMillis", 100, 1000),
    ("memoryMiB", 32, 512),
    ("pids", 4, 64),
    ("scratchMiB", 1, 128),
)


class ManifestError(ValueError):
    """Invalid manifest; messages contain no supplied values."""


@dataclass(frozen=True)
class Resources:
    cpu_millis: int
    memory_mib: int
    pids: int
    scratch_mib: int


@dataclass(frozen=True)
class Workload:
    name: str
    image: str
    resources: Resources


def _object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ManifestError("duplicate key")
        result[key] = value
    return result


def _not_integer(_token):
    raise ManifestError("non-integer JSON number")


def _integer(token):
    if len(token) > 19:
        raise ManifestError("integer out of range")
    return int(token)


def decode_document(raw: bytes):
    """Decode bounded UTF-8 input with unique keys and integer-only numbers."""
    return decode_numbers(raw, _not_integer)


def decode_numbers(raw, parse_float):
    """Common strict decoder. Only rendered Compose input permits decimal tokens."""
    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=_object, parse_int=_integer,
                         parse_float=parse_float, parse_constant=_not_integer)
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError):
        raise ManifestError("invalid UTF-8 JSON") from None


def valid_name(name):
    return type(name) is str and 1 <= len(name) <= 63 and bool(_NAME.fullmatch(name))


def _image(value):
    if type(value) is not str or len(value) > 255 or value.count("@") != 1:
        return False
    repository, digest = value.split("@")
    registry, slash, path = repository.partition("/")
    return bool(slash and _REGISTRY.fullmatch(registry) and
                all(_COMPONENT.fullmatch(part) for part in path.split("/")) and
                _DIGEST.fullmatch(digest) and digest != "sha256:" + "0" * 64)


def validate(raw: bytes) -> Workload:
    """Parse one bounded UTF-8 JSON document and return its v1 configuration.

    These are per-workload limits, not aggregate admission, image trust, or a
    guarantee that a container engine enforces the limits.
    """
    if type(raw) is not bytes or not 0 < len(raw) <= MAX_MANIFEST_BYTES:
        raise ManifestError("manifest byte limit")
    doc = decode_document(raw)
    if type(doc) is not dict or doc.keys() != {"schemaVersion", "name", "image", "resources"}:
        raise ManifestError("manifest fields")
    if type(doc["schemaVersion"]) is not int or doc["schemaVersion"] != 1:
        raise ManifestError("unsupported schema version")
    name = doc["name"]
    if not valid_name(name):
        raise ManifestError("invalid workload name")
    if not _image(doc["image"]):
        raise ManifestError("image requires a digest-pinned registry reference")
    resources = doc["resources"]
    if type(resources) is not dict or resources.keys() != {key for key, _, _ in _LIMITS}:
        raise ManifestError("resource fields")
    values = []
    for key, minimum, maximum in _LIMITS:
        value = resources[key]
        if type(value) is not int or not minimum <= value <= maximum:
            raise ManifestError("resource limit: " + key)
        values.append(value)
    return Workload(name, doc["image"], Resources(*values))


def main(argv):
    import sys

    if len(argv) != 1:
        print("Usage: python contract.py MANIFEST", file=sys.stderr)
        return 2
    try:
        with open(argv[0], "rb") as stream:
            validate(stream.read(MAX_MANIFEST_BYTES + 1))
    except OSError:
        print("Cannot read manifest", file=sys.stderr)
        return 2
    except ManifestError as error:
        print(f"Rejected: {error}", file=sys.stderr)
        return 1
    print("Valid workload declaration")
    return 0


if __name__ == "__main__":
    import sys

    raise SystemExit(main(sys.argv[1:]))

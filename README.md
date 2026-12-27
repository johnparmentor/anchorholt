# Anchorholt

A container hosting platform for Raspberry Pi, currently in early development.

The goal for 1.0 is to run independent applications on one ARM64 Raspberry Pi. Updating a website should leave a neighboring API running. A failed update should roll back, and a clean host should be able to restore the data.

The first component checks a proposed workload offline. It requires a digest-pinned image and bounded resources. No container runtime, credentials or Raspberry Pi are required. This repository does not deploy anything yet.

## One repository per project

Anchorholt owns the workload schema, admission policy and host lifecycle. Each application owns its source, tests, build, image and versioned workload declaration in its own repository. Applications can use different languages and ship on independent schedules. No application source or Git submodule is needed here.

A release proposes an immutable image digest. A separate operator decision binds that digest to one workload. The target design keeps the last healthy revision for each workload, so rolling back a site leaves a neighboring API alone. Persistent data needs a separate recovery plan. Keep live inventory and secrets private.

## Try it

From the project root with Python 3.12 or newer, run the synthetic tests and validate [the example](examples/site.json).

```sh
python -ISB -m unittest discover -v
python -ISB contract.py examples/site.json
```

Use `python3` where needed. The example uses a fictional image digest. Replace the digest suffix starting at `@` with `:latest` to see the validator reject a mutable reference.

## Manifest version 1

Use one UTF-8 JSON document of at most 4,096 bytes. All fields are required. Duplicate keys, extra fields and fractional numbers are rejected.

| Field | Accepted values |
| --- | --- |
| schemaVersion | Integer 1 |
| name | 1 to 63 lowercase ASCII letters and digits, starting with a letter. Single internal hyphens are allowed. |
| image | Dotted registry hostname and repository path with a nonzero lowercase SHA-256 digest, up to 255 characters total. No tag or port. |
| resources.cpuMillis | 100 to 1,000 thousandths of one CPU |
| resources.memoryMiB | 32 to 512 MiB |
| resources.pids | 4 to 64 tasks |
| resources.scratchMiB | 1 to 128 MiB |

These provisional limits apply to each workload. The [security model](SECURITY.md) describes additional checks needed before running an image.

## Plan an independent update

Run the following in Python from the project root. It simulates a website update while an API stays online. The example host budget already excludes resources reserved for the operating system.

```python
from pathlib import Path
from contract import Resources
from planner import Active, plan_update

site = Path("examples/site.json").read_bytes()
api = site.replace(b"demo-site", b"demo-api").replace(b"/demo/site@", b"/demo/api@")
candidate = site.replace(b"abcd" * 16, b"1234" * 16)
current = (Active(site, 7), Active(api, 3))
plan = plan_update(current, candidate, target="demo-site", expected_generation=7,
                   capacity=Resources(cpu_millis=1000, memory_mib=512, pids=64, scratch_mib=64))
print(plan.after.generation, plan.peak_usage.memory_mib, plan.steady_usage.memory_mib)
```

Expected output is `8 384 256`. During the update the old site, new site and API each reserve 128 MiB. A 300 MiB budget would fit the final pair but fail the overlap check. The planner rejects stale target generations and leaves its inputs unchanged.

The snapshot hash covers current declarations, generations and capacity. It does not authenticate the proposal. An executor must separately verify the proposed image, recheck the live snapshot and reserve capacity atomically. The prior image is a rollback candidate only.

## Hosted container check

The two Linux CI jobs each build a tiny HTTP fixture using the runner's Go standard library and a scratch image. The probe runs inside the same container on loopback. The container runs as an unprivileged user with a read-only root, no external network, no Linux capabilities and explicit CPU, memory and task limits.

To reproduce on a disposable Linux machine with Go and Docker, run `bash tests/smoke.sh`. The test uses the local Docker daemon and leaves the image in its build cache. It does not publish images or attest their provenance. The fixture is test data for the platform. Applications ship independently.

## Road to 1.0

1. Verify image provenance, architecture and total host capacity.
2. Demonstrate rootless isolation with two synthetic services and private administration.
3. Exercise independent upgrades, rejected updates, rollback, reboot and data restore.
4. Document how to onboard a third application without editing the platform.

## License

Licensed under the [Apache License, Version 2.0](LICENSE).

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

## Road to 1.0

1. Verify image provenance, architecture and total host capacity.
2. Demonstrate rootless isolation with two synthetic services and private administration.
3. Exercise independent upgrades, rejected updates, rollback, reboot and data restore.
4. Document how to onboard a third application without editing the platform.

## License

Licensed under the [Apache License, Version 2.0](LICENSE).

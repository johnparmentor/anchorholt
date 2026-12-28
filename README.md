# Anchorholt

**Can a small host run the new version before stopping the old one?**

Anchorholt is an offline preflight check for single-host container updates. It reads declared limits, accounts for every neighboring workload and reports how much CPU, memory, task capacity and scratch space the rollout needs. It runs with Python 3.12+ and the standard library. No cluster, container daemon, credentials or live host access are needed for the check.

## How it works

```mermaid
flowchart LR
    H[Host snapshot] --> P[Offline planner]
    M[Manifest / Compose / Quadlet] --> A[Candidate adapter]
    A --> P
    P --> R[Overlap decision and JSON report]
    P --> C[Optional stop-first comparison]
    R --> G[CLI exit or Action result]
    R -.-> S[Optional status summary]
    C -.-> S
```

The snapshot includes neighbors and a usable budget after host reserves. The candidate replaces one workload. Your deployment tooling decides what to do with the result.

| I want to… | Start here |
| --- | --- |
| Check an existing service | [Compose](docs/compose.md) or [Quadlet](docs/quadlet.md) |
| Explain a capacity refusal | [Strategy comparison](docs/strategies.md) |
| Add a pull request check | [GitHub Action](docs/github-action.md) |
| Test recovery on a disposable host | [Single-host rehearsal](docs/single-host.md) |
| Improve Anchorholt | [Contributing](CONTRIBUTING.md) and [roadmap](ROADMAP.md) |

## Try an update

From a trusted checkout, run the following with `python` or `python3`.

```sh
python -ESBs preflight.py check-update examples/host.json examples/site-next.json --target demo-site --generation 7
```

The [host snapshot](examples/host.json) contains a site and an API. Each reserves 128 MiB. The [replacement site](examples/site-next.json) also reserves 128 MiB. To reproduce a refusal, change only the snapshot's `capacity.memoryMiB` from 512 to 300 and repeat the command.

| Stage | Memory reserved | With a 300 MiB budget |
| --- | ---: | --- |
| Current site and API | 256 MiB | Fits |
| Both site versions and API | 384 MiB | **84 MiB short** |
| Replacement site and API | 256 MiB | Fits |

Even though the final state fits, Anchorholt refuses the update before any service has to stop. The report includes `"shortfall":{"memoryMiB":84}`. Multiple shortages appear together.

## Compare deployment strategies

```sh
python -ESBs preflight.py compare-strategies examples/host.json examples/site-next.json --target demo-site --generation 7 --table
```

The supplied 512 MiB budget fits both strategies and returns exit 0. To reproduce a refusal, use a copy of the snapshot with `capacity.memoryMiB` set to 300. At 300 MiB, stopping the old site first brings the peak down to 256 MiB and interrupts the site. The command still exits 1 because overlap needs 384 MiB. Omit `--table` for the [comparison report](schemas/comparison-v1.json). See [strategy comparisons](docs/strategies.md) for Compose, Quadlet and automation.

## Check a Docker Compose service

Use a rendered service as the proposed replacement. The existing host snapshot supplies the current target, neighboring workloads and available capacity. Try the included example without installing Docker.

```sh
python3 -ESBs preflight.py check-compose examples/host.json examples/compose.json --target demo-site --generation 7
```

See the [Compose guide](docs/compose.md) for the YAML, rendering instructions, supported limits and safety boundaries. Only a single-service capacity check is supported. Keep rendered files private because Compose can resolve secrets.

## Check a Podman Quadlet service

Use a single, self-contained `.container` file directly. The same host snapshot and overlap calculation apply. No Podman installation or connection to the host is required.

```sh
python3 -ESBs preflight.py check-quadlet examples/host.json examples/demo-site.container --target demo-site --generation 7
```

Read the [Quadlet guide](docs/quadlet.md) for the supported subset and a generator dry run. Anchorholt does not resolve drop-ins or prove that two container names, ports or mounts can coexist.

## Use the GitHub Action

Run the same offline check on a Linux runner with Python 3.12+. The [consumer guide](docs/github-action.md) covers manifest, Compose and Quadlet inputs, step failure behavior and private report handling. Set `compare-strategies: 'true'` to get a separate private comparison without changing the overlap decision. Use `summary: 'true'` for a status-only workflow summary visible to run readers. Pin the Action to a reviewed commit from a [release](https://github.com/johnparmentor/anchorholt/releases).

## Run without a checkout

Build a single Python zip application from a trusted commit. From the repository root, run the following commands. The first reads only the seven listed files from the committed revision. The second uses the same example as above.

```sh
git archive --format=zip -0 -o anchorholt.pyz HEAD -- __main__.py preflight.py contract.py planner.py schemas/report-v1.json schemas/comparison-v1.json LICENSE
python -ISB anchorholt.pyz check-update examples/host.json examples/site-next.json --target demo-site --generation 7
```

Copy just `anchorholt.pyz` to a machine with Python 3.12 or newer and supply your own private input paths there. The archive includes the license and both report schemas. CI compares its output with the source checkout and checks both failure exit codes. Keep private inputs outside version control.

## Use in a pipeline

Read the exit code before continuing. For the three `check-*` commands, validate report shape with the [v1 JSON Schema](schemas/report-v1.json). The schema cannot verify the calculation or the authenticity of a report. A valid invocation prints one JSON document on stdout with `schemaVersion` 1. Command syntax errors use stderr.

| Exit | Status | Meaning |
| --- | --- | --- |
| 0 | `fits` | Declared overlap fits the supplied snapshot. Continue with separate trust and operational checks. |
| 1 | `refused` | Capacity is insufficient, the target or generation does not match, or the change is a no-op or exhausts the revision counter. |
| 2 | `invalid` | Check input files, schema, types and arguments. |

The snapshot is one UTF-8 JSON object of at most 1 MiB. Supply `schemaVersion` 1, `capacity` after host reserves, and `current` with 1 to 128 entries. Each entry has a positive `generation` and a `manifest` with a unique workload name. Supply all four capacity fields in the units below. The candidate and target must identify the same existing workload. Use the generation you reviewed.

For a capacity decision, `peak` equals `current` plus the full candidate. `steady` subtracts the old workload from that peak. This conservative model assumes one overlapping replacement. An incomplete or stale inventory can give a false fit. Keep real inventory and reports private. An executor must recheck live state and reserve resources atomically.

## Match a report to a build

A `fits` or `refused` report includes `target`, `expectedGeneration`, `snapshotSha256` and `candidateSha256`. The two digests cover the exact bytes read from the host snapshot and proposed manifest, rendered Compose JSON or Quadlet file. Even a line-ending change produces a different digest. The candidate digest identifies the input file. The `image` reference separately identifies the container image.

On Linux, compare the report values with the files you intend to use.

```sh
sha256sum examples/host.json examples/site-next.json
```

Both hosted CI jobs cross-check the synthetic example with `sha256sum` and `jq`. For a private deployment, keep the report with the trusted job that produced it. Recheck the target, generation, files and live capacity before acting. Anyone able to replace both a report and its inputs can recompute the hashes. Use the digests for traceability and check deployment authority separately.

## Where it belongs

Anchorholt owns a versioned workload contract, rollout arithmetic and explanations. It never pulls, signs, starts or stops a container. Each application keeps its source, CI and release history in its own repository.

| Responsibility | Tool or integration point |
| --- | --- |
| Native testing and build checks | GitHub Actions on x64 and ARM64, exercised here |
| Image vulnerability scanning | [Trivy](https://trivy.dev/docs/latest/target/container_image/) in the application pipeline |
| Image identity and signature verification | [Cosign](https://docs.sigstore.dev/cosign/verifying/verify/) with a trusted signer policy |
| Service execution and restart | [Podman Quadlet and systemd](https://docs.podman.io/en/latest/markdown/podman-systemd.unit.5.html) on the host |

The last three rows are integration recommendations. This CLI does not run those tools. A digest identifies content but cannot establish publisher identity. See [security boundaries](SECURITY.md).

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

## Development

```sh
python -ISB -m unittest discover -v
python -ISB contract.py examples/site.json
```

## Reproduce an update and recovery

[Run the single-host rehearsal](docs/single-host.md) on a disposable Linux machine. GitHub Actions exercises it on native x64 and ARM64 runners. It builds three local images, checks a refused update, routes a client to the replacement and deliberately triggers HTTP 503. It then restores the old revision while checking a neighboring API.

The test uses Docker Buildx, cgroup v2, curl and private Unix sockets. It publishes no ports or images. Anchorholt itself remains an offline decision tool. The [operator guide](docs/single-host.md#integrate-a-private-linux-host) covers verification, scanning and service management with existing tools.

## 1.0 acceptance goals

- Stabilize the CLI, report schema and refusal cases with reproducible examples.
- Document an end-to-end single-host deployment using existing tools for image checks and service management.
- Demonstrate an independent update and recovery of one application on ARM64 while its neighbor stays available. Publish a synthetic reproduction and document the limits of the result.

## Releases

Follow the [release procedure](docs/releases.md) for CI evidence, version tags and immutable publication.

## License

Licensed under the [Apache License, Version 2.0](LICENSE).

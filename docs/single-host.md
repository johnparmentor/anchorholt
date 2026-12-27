# Rehearse one application update

The goal is to catch an update that fits after cutover but would exhaust a single host during the overlap. Anchorholt supplies one decision in that process. The application owner supplies a trusted image and the host operator controls promotion.

## Reproduce the native test

Use a disposable x86-64 or ARM64 Linux machine with Python 3.12+, Go, Bash, curl, cgroup v2 and a local Docker daemon with Buildx at `/var/run/docker.sock`. Use a trusted checkout. Docker daemon access is powerful. The script selects the default local builder and socket explicitly. Do not use a shared or production machine.

```sh
python3 -ISB -m unittest discover -v
python3 -IB tests/report_schema.py -v
bash tests/smoke.sh
```

The second command uses [python-jsonschema](https://python-jsonschema.readthedocs.io/en/stable/validate/) with Draft 2020-12 support. On Ubuntu 24.04 use the system Python with the distribution's `python3-jsonschema` package. The preflight CLI itself uses only the standard library.

The rehearsal uses three scratch images built locally from one Go fixture. A revision value in each image's environment determines its HTTP response. Buildx supplies the manifest digest for the proposed workload and the corresponding local image ID for Docker. Example registry names are placeholders. The test never pulls the example names or pushes an image.

| Phase | Expected observation |
| --- | --- |
| Initial state | A site and an API each answer an HTTP probe over separate Unix sockets. Each has a 128 MiB memory limit. |
| Refusal | A 300 MiB workload budget yields exit 1 and an 84 MiB shortfall. The original site still answers. |
| Overlap | A 384 MiB budget yields exit 0. Both versions respond before the old site stops. |
| Failure | The new site receives a test-only signal and must respond with HTTP 503. A timeout or a crashed process does not count. |
| Recovery | Docker stops the replacement and restarts the prior container. Its response identifies the original revision. |
| Neighbor | Background probes must succeed and the API container's start time must stay unchanged. |

The test removes its own containers on exit. Images and builder cache remain local. The fixtures have no external network. Each sees one empty disposable directory for its Unix socket. Host curl requests use a stable path switched by atomic symlink replacement. Each process checks its cgroup v2 CPU, memory and task limits and the size of its scratch tmpfs before serving. The budget models declared limits. It does not measure resident memory. Sampled success cannot exclude an outage between probes. The exercise does not test a production reverse proxy, persistent data, external ingress, a physical Pi or credentials.

## Integrate a private Linux host

The following is an operator workflow for a stateless service. It is separate from the CI rehearsal. Use a host-controlled deployment process with a single writer. Keep private inventory, verification outputs and runtime credentials off public runners.

### 1. Select a release

Have the application pipeline publish a signed image. Resolve the exact platform image and pin its digest in the candidate manifest. For this example assume a signed, single-platform ARM64 manifest. With a multi-platform index, verify the signed index and its relationship to the selected platform digest before continuing. Never substitute a mutable tag.

Run the following in a trusted environment with a digest-pinned `IMAGE`, a trusted certificate identity and an issuer set by operator policy. A candidate must never choose its own signer. The example rejects high and critical findings. Define exception handling and database freshness for your own environment.

```sh
set -eu
cosign verify --certificate-identity "$SIGNER" --certificate-oidc-issuer "$ISSUER" "$IMAGE"
trivy image --scanners vuln --severity HIGH,CRITICAL --exit-code 1 "$IMAGE"
podman pull --platform linux/arm64 "$IMAGE"
test "$(podman image inspect --format '{{.Os}}/{{.Architecture}}' "$IMAGE")" = linux/arm64
```

Use [Cosign](https://docs.sigstore.dev/cosign/verifying/verify/) for signer verification and [Trivy](https://trivy.dev/docs/latest/target/container_image/) for scanning. Stop on any failure. Confirm the local image matches the verified digest. An architecture match alone is insufficient.

### 2. Evaluate the change

Under the host's deployment lock, read all active revisions and their enforced limits. Subtract OS, proxy, monitoring and recovery reserves from host capacity. Include pending reservations. Reject incomplete inventories, unknown limits and a candidate whose image differs from the verified reference. Check persistent storage, image layers and logs separately from scratch memory.

```sh
set -eu
umask 077
test "$(jq -er .image "$CANDIDATE")" = "$IMAGE"
python3 -ESBs preflight.py check-update "$SNAPSHOT" "$CANDIDATE" \
  --target "$TARGET" --generation "$GENERATION" > "$REPORT"
```

Use private, immutable inputs and a fresh report path. Run both snippets in the same fail-fast shell. Continue only on exit 0. Validate the [report](../schemas/report-v1.json) and match its target, generation and digests with the intended inputs. Recheck the live state before starting. Hold the lock or an equivalent reservation across the overlap. After a failure, reconcile actual containers before a retry.

### 3. Start and recover with existing service management

Use distinct [Podman Quadlet](https://docs.podman.io/en/latest/markdown/podman-systemd.unit.5.html) user units for the old and candidate revisions. Require rootless operation and working cgroup v2 delegation. For the synthetic site's limits map 250 CPU milliseconds per second to `CPUQuota=25%`, 128 MiB to `MemoryMax=128M`, 16 tasks to `PidsLimit=16` and scratch to a 16 MiB tmpfs. Account for supervisor overhead and verify actual enforcement. Keep the root filesystem read-only, drop capabilities, and deny privilege escalation. Use separate private endpoints and expose only the proxy.

1. Retain the last known good image, unit configuration and routing target. Start the candidate with the verified digest and check its readiness from the proxy's network.
2. Test the neighboring service separately. Switch the proxy upstream only after the candidate passes. Drain the old revision and monitor both endpoints.
3. On failure, restore the prior healthy endpoint and routing. If the old unit has stopped, restart it and verify readiness before routing requests to it. Expect an interruption if there is no healthy endpoint.
4. Record the actual active revision and advance its generation even after a rollback. Release reservations after reconciliation. Preserve the decision report and verification records privately.

An image rollback cannot reverse a database migration. Stateful workloads need an independently tested restore or a backward-compatible migration plan. This guide does not qualify stateful recovery.

# Check a Docker Compose replacement

Use this when one service is changing on a host whose current reservations you know. Anchorholt checks the cost of running one replacement beside the current instance. Compose may stop the old container first. This command models the overlap, regardless of how the deployment is executed.

## Try it without Docker

The two examples describe the same workload. One uses service limits, the other uses deploy limits. Both rendered JSON files were produced with Docker Compose v5.8.1.

```sh
python3 -ESBs preflight.py check-compose examples/host.json examples/compose.json --target demo-site --generation 7
python3 -ESBs preflight.py check-compose examples/host.json examples/compose-deploy.json --target demo-site --generation 7
```

The current site and API use 256 MiB together. Adding the new site raises the peak to 384 MiB. With a 300 MiB host budget, exit 1 reports an 84 MiB shortfall even though the steady state fits.

## Render your own input

Start with a trusted checkout and a trusted Compose project. Compose resolves configuration on the machine where you run it. It can read environment files and interpolate secrets. Keep the result private and outside Git. In a POSIX shell, this example removes the temporary file on exit.

```sh
(
  set -eu
  umask 077
  candidate=$(mktemp)
  trap 'rm -f "$candidate"' EXIT
  docker compose -f examples/compose.yaml config --format json demo-site > "$candidate"
  python3 -ESBs preflight.py check-compose examples/host.json "$candidate" --target demo-site --generation 7
)
```

Use the [Docker Compose config command](https://docs.docker.com/reference/cli/docker/compose/config/) for YAML, merges and interpolation. Anchorholt only reads the resulting UTF-8 JSON file, up to 1 MiB. It never calls Docker. A rendered project containing dependencies or other services is rejected. Keep **all** existing workloads, including unrelated projects, in the [host snapshot](../examples/host.json). Target the current generation of a single existing instance. Do not use this calculation for a scaled service or a simultaneous multi-service change.

## Supported input

| Reservation | Service fields | Alternative under deploy.resources.limits |
| --- | --- | --- |
| CPU | cpus | cpus |
| Memory | mem_limit | memory |
| Tasks | pids_limit | pids |
| Scratch | One long-form tmpfs volume at /tmp | Same volume on the service |

- Use all three fields from one column. Reservations, mixed declarations, builds, profiles, scale and deployment policies are unsupported. The default is one replica. An explicit replicas value must be the integer 1.
- Use a digest-pinned image and the [v1 resource ranges](../README.md#manifest-version-1). CPU must convert exactly to thousandths, such as 0.25 for 250. Rendered memory and tmpfs.size must be whole MiB expressed as byte counts. Task limits are JSON integers. No rounding or implicit scratch defaults.
- The only supported volume is a writable, explicitly sized tmpfs at /tmp. Other volumes and short-form tmpfs are rejected. Scratch is charged against the snapshot's scratch budget. Account for memory consumed by tmpfs when sizing the container and host.
- The adapter accepts project name and networks. Service networks, network_mode, command, entrypoint, environment, labels, restart, read_only, user, ports and healthcheck do not affect resource arithmetic. Other service fields are rejected. This is a capacity check, not Compose schema validation.
- A fixed host port can still prevent both containers from running. Check port conflicts, image trust, available resources, runtime enforcement and rollback separately. An environment-only change with the same image and limits counts as a no-op. A fit does not trigger a deployment.

## Result

The [v1 report](../schemas/report-v1.json) and exit codes are unchanged. Exit 0 means fits, 1 means refused, 2 means invalid. Unsupported declarations may also produce a fixed diagnostic on stderr. The candidate hash identifies the exact rendered JSON bytes, including whitespace. It does not identify the YAML source. Compare hashes against the files actually checked. Retain the command name with the report because the schema covers both input formats.

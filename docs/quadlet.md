# Check a Podman Quadlet replacement

Use `check-quadlet` to compare one proposed container with a private host snapshot. Anchorholt reads the literal declarations in one self-contained Quadlet file. It never calls Podman, starts a service, reads a bind mount or evaluates systemd configuration.

## Try the example

From the checkout or extracted source, run this with Python 3.12 or newer.

```sh
python3 -ESBs preflight.py check-quadlet examples/host.json examples/demo-site.container --target demo-site --generation 7
```

The [example unit](../examples/demo-site.container) replaces one site. The [snapshot](../examples/host.json) also lists an API that stays up. Each container reserves 128 MiB. During the overlap, the site, its replacement and the API need 384 MiB. A 300 MiB budget would leave the rollout 84 MiB short.

Use your own snapshot with the full inventory, usable capacity after host reserves and the current generation. The target identifies the workload in that snapshot. The file name never selects the target. If `ContainerName` is present it must match `--target`.

## Supported declarations

Supply one UTF-8 file up to 1 MiB, with one `[Container]` section. This is the resource-bearing part of the example.

```ini
[Container]
Image=registry.example.org/demo/site@sha256:1234123412341234123412341234123412341234123412341234123412341234
PidsLimit=16
Tmpfs=/tmp:rw,nosuid,nodev,noexec,size=16m
PodmanArgs=--cpus=0.25 --memory=128m --no-hosts
```

| Declaration | Mapping |
| --- | --- |
| Image | Full registry path and SHA-256 digest under the v1 contract |
| PidsLimit | Integer task limit, 4 to 64 |
| --cpus | Exact thousandths of one CPU, 0.1 to 1 |
| --memory | 32 to 512 MiB |
| Tmpfs | One writable /tmp mount, 1 to 128 MiB of scratch |

Use an integer followed by `m` or `M` for both sizes. The example's `0.25` means 250 millicores. The two resource flags must appear exactly once on one PodmanArgs line in `--flag=value` form. Only `--no-hosts` is optional. For tmpfs, only size and the optional flags rw, nosuid, nodev and noexec are supported. For a read-only root, set `ReadOnly=true` and `ReadOnlyTmpfs=false` to avoid implicit writable mounts. Budget memory for tmpfs use as well as application memory.

The adapter accepts a limited set of other literal settings without checking their runtime effects.

- **Unit** allows Description, After, StartLimitIntervalSec and StartLimitBurst.
- **Container** also allows ContainerName, Pull, Network (none, bridge, host, private, pasta or slirp4netns), ReadOnly, ReadOnlyTmpfs, DropCapability, NoNewPrivileges, UserNS, User, Group, Environment and simple Volume binds.
- **Volume** may repeat with distinct top-level destinations outside /tmp. Use an absolute source or a source beginning with %t/ or %h/, a destination such as /book, and an explicit ro or rw mode. Anchorholt never expands the paths or budgets storage behind a bind.
- **Service** allows Restart, RestartSec, RuntimeDirectory, RuntimeDirectoryMode, TimeoutStartSec and TimeoutStopSec. **Install** allows WantedBy.

Unsupported keys, repeated sections, other repeated keys, resets, continuations and quoted or interpolated values are rejected. Use whole-line comments. The adapter does not discover drop-ins, templates, other units or changes made by an executor. Do not rely on this result if any of those alter the workload. Keep real units and reports private.

## Interpret the result

Exit 0 means the declared peak fits. Exit 1 means refusal, including a stale generation or unchanged image and limits. Exit 2 means invalid input or usage. The [v1 report](../schemas/report-v1.json) binds the exact input bytes, including comments and line endings. Retain the command name with the report.

A fit says nothing about image trust, port conflicts, bind permissions or actual runtime enforcement. Quadlet may generate `--replace`. A fixed container name cannot identify two running revisions at once. Plan distinct runtime identities and verify the actual service transition separately.

For a trusted unit, use [Podman's Quadlet generator](https://docs.podman.io/en/latest/markdown/podman-systemd.unit.5.html) to inspect the service on the intended host. For example, this dry run reads the synthetic fixtures only and does not install a service.

```sh
QUADLET_UNIT_DIRS="$PWD/examples" /usr/lib/systemd/system-generators/podman-system-generator --user --dryrun
```

Check the generated ExecStart for the pinned image and all four limits. The synthetic unit was checked with Podman 4.9.3 on x64 and 5.4.2 on ARM64. Newer Quadlet versions may support other fields such as Memory. This profile deliberately uses the common PodmanArgs spelling.

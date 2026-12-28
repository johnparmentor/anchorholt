# Use Anchorholt in GitHub Actions

Run a single-host capacity check with the same planner as the CLI. Use Linux with Bash and a trusted Python 3.12+ on PATH. The Action does not install packages, run submitted code, call Docker or Podman, or contact your host. GitHub still fetches the Action and the caller's checkout.

## Add a check

Choose a reviewed release and copy its full 40-character commit SHA from GitHub. Replace `REVIEWED_COMMIT_SHA` below. Pinning a commit keeps the code you reviewed fixed. See [GitHub's guidance](https://docs.github.com/en/actions/reference/security/secure-use).

This example assumes you copied [host.json](../examples/host.json) and [site-next.json](../examples/site-next.json) into your repository's examples folder. Use synthetic inputs on public pull requests.

```yaml
name: Container capacity
on:
  pull_request:
permissions:
  contents: read
jobs:
  capacity:
    runs-on: ubuntu-24.04
    timeout-minutes: 5
    steps:
      - uses: actions/checkout@d23441a48e516b6c34aea4fa41551a30e30af803
        with:
          persist-credentials: false
      - uses: johnparmentor/anchorholt@REVIEWED_COMMIT_SHA
        id: capacity
        with:
          snapshot: examples/host.json
          candidate: examples/site-next.json
          target: demo-site
          generation: '7'
      - name: Check the synthetic peak
        env:
          REPORT: ${{ steps.capacity.outputs.report-path }}
        run: jq -e '.peak.memoryMiB == 384' "$REPORT" > /dev/null
```

## Inputs

| Input | Meaning |
| --- | --- |
| snapshot | Required host snapshot with every current workload and usable capacity |
| candidate | Required file containing one proposed replacement |
| target | Required existing workload name |
| generation | Required positive decimal revision, quoted in YAML |
| format | Optional. Choose manifest (default), compose or quadlet |

Both paths are relative to the root of the caller's workspace, even when the workflow has a default working directory. Use ordinary files with a single hard link. Absolute paths, parent traversal, symlinks and special files are rejected. The manifest limit is 4096 bytes. Snapshots, rendered Compose JSON and Quadlets are each limited to 1 MiB.

For [Docker Compose](compose.md), set `format: compose` and provide the rendered single-service JSON. For [Podman Quadlet](quadlet.md), use `format: quadlet` and provide a literal .container file. Rendering a project can resolve secrets. Only render reviewed input in a trusted environment.

## Outcomes

| status | exit-code | Step outcome |
| --- | --- | --- |
| fits | 0 | success |
| refused | 1 | failure |
| invalid | 2 | failure |

A refusal includes insufficient capacity, a stale generation or a no-op. Invalid inputs include missing files, unsupported formats and malformed declarations. Infrastructure errors such as a missing runtime or an unwritable output file can fail without outputs. Treat missing outputs as a failure.

The `report-path` output points to a unique, owner-only [v1 JSON report](../schemas/report-v1.json) in runner temporary storage for this job. The wrapper prints a fixed status line. GitHub may log input names and values, including file paths, target and generation. Never put secrets in those fields. Other steps running as the same user can read the report. Keep it out of logs, caches, summaries and artifacts. Do not run untrusted code in jobs that can see private snapshots or reports.

By default a failed check stops later success-only steps. For diagnostic steps use `if: always()` and inspect the original `steps.capacity.outcome`. Do not use `continue-on-error` to approve updates. Require a successful step and an explicit fits status before considering any further checks. See the [synthetic consumer workflow](../.github/workflows/action.yml) for how to test failure cases.

The decision only covers the declared overlap. Independently check input authenticity, generation, live reservations, runtime behavior and deployment authorization. Never deploy from a pull request based on this result alone.

# Comparing deployment strategies

Run from the repository root with Python 3.12+. Each command reads one snapshot and one candidate. Only the candidate format changes.

```sh
python -ESBs preflight.py compare-strategies examples/host.json examples/site-next.json --target demo-site --generation 7 --table
python -ESBs preflight.py compare-strategies examples/host.json examples/compose.json --format compose --target demo-site --generation 7 --table
python -ESBs preflight.py compare-strategies examples/host.json examples/demo-site.container --format quadlet --target demo-site --generation 7 --table
```

Use the same [input restrictions](../README.md) as the corresponding check. The default format is `manifest`. Compose takes rendered JSON. Quadlet takes the supported subset of a single .container file.

## Reading the table

With a copy of the example snapshot limited to 300 MiB, the memory row reads as follows.

| Resource | Budget | Current | Steady | Overlap | Short | Stop-first | Short | Saved |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| memoryMiB | 300 | 256 | 256 | 384 | 84 | 256 | 0 | 128 |

The API keeps its 128 MiB throughout. Starting the new site alongside the old one reserves another 128 MiB. Stopping first leaves the site unavailable until its replacement is ready. A failed start can extend that outage. Decide separately whether your application can tolerate it and how to restore the old version.

For each resource, let N be the sum of neighbors, O the old target and C the candidate.

- Overlap peaks at N + O + C. Capacity alone cannot guarantee uninterrupted service.
- Stop-first assumes the old target releases all its reservations first. The peak is the larger of N + O and N + C. An over-budget starting state still counts, even during downsizing.
- Each Short column shows the positive excess over budget or zero. Saved is the difference between peaks. CPU and memory can reach their maxima at different times.

These are declared limits. The check cannot measure actual usage, estimate downtime, detect port conflicts, check storage compatibility or execute a rollout.

## Automation

Omit `--table` for JSON. Resolve the [comparison schema](../schemas/comparison-v1.json) alongside [report-v1.json](../schemas/report-v1.json) locally. The `overlap` object is the complete existing check report with the same input hashes when available. The additional `stopFirst` object includes peak, peakSavings, shortfall, status and requiresInterruption. A null alternative means accounting was unavailable.

| Exit | Meaning |
| --- | --- |
| 0 | Overlap fits the supplied budget. |
| 1 | Overlap was refused. Even if stop-first fits, the exit remains 1. A failed precondition such as a stale generation prevents comparison. |
| 2 | Invalid input or command syntax. Syntax errors have no JSON report. |

No strategy is selected automatically. The [GitHub Action](github-action.md#compare-strategies) can produce the same comparison alongside its overlap check.

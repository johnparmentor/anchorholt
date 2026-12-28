# Anchorholt roadmap

Anchorholt 1.6 evaluates whether one application can be replaced on a single host while preserving capacity for its neighbors.

## Supported workflow

1. Supply a manifest or adapt rendered Compose or Podman Quadlet configuration. Include the host budget and neighboring workloads.
2. Run the CLI or GitHub Action. Compare overlap and stop-first replacement against CPU, memory, task and scratch limits.
3. Inspect the input-bound report privately. Use the optional status summary for workflow visibility.

## Maintenance priorities

1. Correct false capacity decisions, unsafe input handling and reporting leaks.
2. Keep existing reports and exit codes compatible. Test upstream format changes against small, reproducible fixtures on x64 and ARM64.
3. Collect real examples from application maintainers before adding another strategy, adapter or resource dimension.

A useful proposal shows the decision a caller cannot make today and the smallest synthetic example that demonstrates it. See [Contributing](CONTRIBUTING.md). There is no scheduled feature release.

Image scanning, signature verification, live inventory collection, orchestration and recovery remain responsibilities of the surrounding deployment system.

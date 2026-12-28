# Anchorholt roadmap

Anchorholt is in maintenance after 1.6. Its job is to explain whether one replacement fits on one host. The [release history](https://github.com/johnparmentor/anchorholt/releases) records shipped behavior.

| Capability | First release |
| --- | --- |
| Manifest preflight and input-bound report | 1.0 |
| Rendered Compose and Podman Quadlet adapters | 1.1 and 1.2 |
| Reusable GitHub Action | 1.3 |
| Overlap and stop-first comparison in the CLI and Action | 1.4 and 1.5 |
| Optional status-only workflow summaries | 1.6 |

## Maintenance priorities

1. Correct false capacity decisions, unsafe input handling and reporting leaks.
2. Keep existing reports and exit codes compatible. Test upstream format changes against small, reproducible fixtures on x64 and ARM64.
3. Collect real examples from application maintainers before adding another strategy, adapter or resource dimension.

A useful proposal shows the decision a caller cannot make today and the smallest synthetic example that demonstrates it. See [Contributing](CONTRIBUTING.md). There is no scheduled feature release.

Image scanning, signature verification, live inventory collection, orchestration and recovery remain responsibilities of the surrounding deployment system.

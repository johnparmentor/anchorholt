# Contributing to Anchorholt

For a security concern follow [SECURITY.md](SECURITY.md). For other issues, include the version, input format, expected exit code and a minimal synthetic reproduction. Replace real hostnames, digests, paths and workloads. Never attach a production snapshot or rendered environment.

## Local checks

From a trusted checkout with Python 3.12 or later, run

```sh
python3 -ISB -m unittest discover -v
python3 -ESBs preflight.py compare-strategies examples/host.json examples/site-next.json --target demo-site --generation 7 --table
```

The example should fit with 384 MiB at overlap and 256 MiB at stop-first. In a temporary copy of the snapshot, reduce the memory budget to 300 MiB. Expect exit 1 and an 84 MiB overlap shortfall.

On Linux, run `python3 -IB tests/report_schema.py -v` with the development dependency `jsonschema` available to the interpreter. The CLI itself needs only the standard library. Some integration tests require Docker Compose or Podman. Use the [disposable-host instructions](docs/single-host.md) for container tests.

## Pull requests

- Keep the change focused. Include a regression test and, for new behavior, a worked example.
- Keep input parsing bounded and diagnostics safe for public logs. Cover invalid and refused inputs as well as success.
- Preserve the existing overlap exit decision, raw input hashes and versioned schemas. Discuss incompatible changes before implementing them.
- Explain how you tested the change and identify any skipped tests. Hosted checks exercise Linux x64 and ARM64.

See the [roadmap](ROADMAP.md) for scope and the [release procedure](docs/releases.md) for publication checks.

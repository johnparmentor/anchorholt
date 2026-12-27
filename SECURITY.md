# Security model

Treat every workload declaration as untrusted. The validator runs offline. Its output must never grant permission to deploy. An image digest identifies bytes. An operator still needs to authorize the publisher, verify the image and check its target architecture.

## Boundaries

- Public contributions use synthetic examples. Never submit real credentials, host addresses, private keys, machine logs or deployment inventories.
- Public CI runs unit tests on hosted machines. It has no deployment job, signing key or route configured to a private host.
- The operator and runtime must enforce isolation, resource limits, private administration and explicit routing. Never run an untrusted checkout against a private inventory. A supplied generation detects a mismatch within the snapshot only. It cannot prove freshness or detect omitted workloads. Changes to images and persistent data need separate recovery plans.

## Reporting

Use GitHub's private vulnerability reporting feature when available. Otherwise open an issue asking for a private contact channel without including sensitive details or reproduction steps.

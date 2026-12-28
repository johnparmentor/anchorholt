# Release procedure

Anchorholt ships the CLI and the composite GitHub Action together. Use a new stable semantic version for every release. Never move a published tag or publish a floating major tag.

1. Merge through protected main. Confirm the resulting commit is verified, associated with the expected owner and contains the reviewed tree.
2. Verify both the Contract and Action consumer push workflows passed on that exact main commit. Require x64 and ARM64 in both workflows, including CLI recovery and the consumer's negative controls. Test the remote Action by full commit SHA before tagging.
3. Check GitHub repository rules. Only the administrator role may bypass Reserve release tags to create a version tag. Keep the independent Keep version tags immutable rule active with no bypass for updates or deletions. The duplicate restrictions in Reserve do not weaken that independent rule. Confirm release immutability is enabled and the version is unused. Stop on policy drift. Do not edit rules to publish.
4. As the repository administrator, create the lightweight tag on that exact main commit. Verify its target. Publish the source release for the existing tag, with the reviewed commit SHA, consumer example, changes, limits and evidence links. Stage any future release assets before publication.
5. Confirm the release is immutable, verify the tag and GitHub release attestation, and compare the source archive against the reviewed tree. Exercise the packaged CLI, verify backup coverage and record the result. Correct defects in a new version.

The Action consumer workflow is a release check. The separate Contract workflow remains the protected branch check. No new release grants a workflow permission to deploy to a host.

References: [GitHub rulesets](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/creating-rulesets-for-a-repository) and [immutable releases](https://docs.github.com/en/code-security/concepts/supply-chain-security/immutable-releases).

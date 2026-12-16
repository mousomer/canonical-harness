# Numeric ownership 1.9.0 release checklist

This candidate introduces mandatory ownership checks in runtime 1.1.0.
Existing repositories with unreviewed literals will fail the candidate check.
Keep the active distribution and existing checkout locks unchanged until
reviewed adoption. No project inventory is included in this release.

1. Compare the exported runtime, verification suite and control files with
   the source revision. Verify the release manifest against the separately
   recorded SHA-256 using scripts/replay_release.sh. Run scripts/verify_all.sh
   and require hosted verification of the same revision.
2. Check the target interpreter against tests/verification-dependencies.json.
   Ensure every runtime invoking the gate has the parser dependencies.
   Reject missing grammars or incomplete source coverage.
3. In an isolated checkout run the candidate inventory. Review ownership,
   exclusions, exceptions and legacy fingerprints individually. Reject bulk
   approvals. Exercise a changed owner, an independent expectation and a
   copied literal. Confirm the copy fails even with a matching baseline.
4. Require the candidate gov check on every applicable CI lane, including
   summary mode. Supply --numeric-base with the full trusted target commit
   from the CI event. Protect the workflow, owner declarations, classifications,
   exclusions and baseline with independent review. Preserve product verifiers.
5. After release approval, update the distribution through guarded activation.
   Refresh the private registry and plan. Stop on verifier drift, unresolved
   coverage or an ineligible checkout. Apply only the reviewed plan with a
   fresh receipt. Run the declared project verifier and audit the result.
6. On failure retain evidence, use guarded undo with the installation receipt
   and restore the preceding distribution through the activation receipt.
   Stop if preimages differ. Retain the prior immutable release throughout.

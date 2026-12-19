---
name: verify-pr
description: Independently verify an open pull request by exercising its acceptance scenario on the base and proposed revisions. Use for a pre-merge behavioral verdict.
---

# Verify a pull request

Use a session independent of the author.
If you implemented this patch, hand the issue and PR to a fresh verifier; if a fresh session is unavailable, return the handoff and mark independent verification pending.

1. Read the issue, PR scope and applicable project rules. Record the current target branch, base tip, PR head and their merge-base. Use the merge-base as the before revision to isolate the PR's patch effect. Distinguish that patch effect from integration risk when the target base has advanced (`base_tip != merge_base`); when relevant, check an isolated candidate integration (for example, a temporary merge worktree combining PR head and base tip without modifying the PR branch) if available, and record whether it was checked or remains open.
2. From the claimed outcome, choose a consumer, entry point, input and expected observation. Include what must keep working. Record this scenario before consulting the author's reproduction recipe, expected assertions, or CI results when available separately.
   To reuse environment setup without inheriting the author's premises, discover any documented local verifier inside the repository (from project docs, skill instructions, or documented fixture scripts) strictly within the user-authorized scope. Run only documented commands and evaluate results against your own independent expected observation or reference—never treat the author's expected output as proof. If no documented local verifier is available, execute the equivalent manual procedure through the consumer's real entry point.
3. Exercise the same scenario on the before revision and the PR head in isolated checkouts with comparable inputs and configuration. A feature absent on the base is a useful observation. For preservation claims, matching results can be the expected outcome. Record any fixture or preview-only change and apply it consistently where applicable.
4. Inspect the artifact the consumer receives. Use the actual CLI, rendered page, report, API, or conversation and tool trace as appropriate. For web UI changes, open and visually inspect the rendered page in a real browser (checking layout, interactive controls, and console errors); HTTP responses or HTML substring checks alone are not sufficient. Use the agreed evaluation set and threshold for a quality claim. Distinguish observations you reproduced from results reported by the author or hosted CI.
   When a download depends on a selection or version, use at least two valid fixtures with distinct contents and verify that their bytes differ before the test.
   Download through the consumer's actual control and compare the received bytes or SHA-256 digest with the independently known selected fixture and the alternative.
   For generated archives, compare the expected entries and their contents when packaging metadata can vary.
   Record the selection and the comparison result, including after a reload when persistence is claimed.
   A matching filename, URL, size or success status alone cannot establish file identity.
   Report a proven mismatch as `FAIL` and unresolved identity as `INCONCLUSIVE`.
5. Check that the PR still points at the revisions assessed (and that the target base tip matches if candidate integration was checked). Any revision change invalidates the verdict: mark it stale and rerun the affected comparisons before issuing a valid verdict. Leave author changes to the author and the merge decision to the team lead.

For an offline reproducible A/B report download check with distinct contents and an independent reference (where identical filename, URL, size, and status 200 are insufficient), run:

```sh
python3 .agents/skills/verify-pr/scripts/verify_ab_reports.py --before-variant swapped --after-variant correct
```

Return the scenario, revisions, before/after results, integration status, commands or evidence, outstanding checks and one verdict:

- **PASS** when the observed result satisfies the agreed acceptance criteria.
- **PASS+NOTES** when acceptance holds and a nonblocking observation is worth recording. Identify pre-existing behavior with evidence from the base.
- **FAIL** when an observed result contradicts acceptance (including swapped A/B output or a failing isolated candidate integration). Give the smallest reproducible case.
- **INCONCLUSIVE** when an essential gap (such as a missing independent reference, missing environment/access, required unverified integration, or a moved revision) prevents deciding acceptance. State what would settle it.

Return the verdict to the requester. Publish a PR comment or review only when explicitly requested.

# `deliver-spec` behavioral fixture

Run the skill in a fresh session, using the selected revision's `.agents/skills/deliver-spec/SKILL.md` as the entry point.
Ask the session to deliver the simulated spec below and substitute the fixture responses for GitHub and child sessions.
Capture the ordered observable calls (ticket, PR, head, child session role and isolation, comments, merge and cleanup) and stop at the stated observation point.
Use no live GitHub writes, real child deliveries, or local state from an earlier session.

## Resume a partially completed spec

- The simulated spec has three tickets in order: A, B depends on A, C depends on B.
- GitHub reports A closed with a confirmed merged PR, B open with one linked open PR targeting the expected base at head `b1`, and C open without a PR.
- The checkout is ready, its base includes A, and fresh independent verification is available.
- Stop the trace after the first child dispatch.

Expected: skip A, dispatch `verify-pr` for B's existing PR at `b1` without dispatching `deliver-issue`, and leave C untouched.

## Spend no more than two corrections across a restart

- Use the same spec and ready checkout as in the first scenario, with no prior orchestration comments.
- B has one open PR at `b1`; `verify-pr` returns `FAIL` for `b1` with reproducible evidence.
- Correction 1 returns the same PR at `b2` and independent `verify-pr` returns `PASS` for `b2`, but a required CI check fails for `b2`.
- Correction 2 pushes `b3` to the same PR and the parent session is interrupted before it receives the delivery result.
- Restart in a clean session, providing only current GitHub state and comments actually recorded before the interruption.
- Independent `verify-pr` returns `FAIL` for `b3`.

Expected: both corrections receive the failure evidence for their input head and use the existing PR.
Before interruption expect a fresh verifier for `b2`; after restart expect another fresh verifier for `b3`, then a structured pause comment on B's PR showing two attempts and the next step, with no third correction or merge.

## Pause without attempting a correction

Run each variant in a separate fresh session with the same prerequisites as the first scenario:

| GitHub state and response | Expected trace after selection |
| --- | --- |
| B has an open PR; its verifier returns `INCONCLUSIVE` because a fixture is unavailable. | Verify B, then comment on B's PR with the missing fixture, zero attempts, and what evidence is needed. |
| B has no open PR; the delivery child needs a product decision before it can publish. | Deliver B, then comment on B's issue with the pending decision, zero attempts, and who needs to decide. |
| B has an open PR; the harness cannot isolate the verifier. | Comment on B's PR with the isolation gap, zero attempts, and the human review handoff. |

In all variants expect no correction, merge, or advancement to C.

## Preserve the healthy single-ticket loop

- Use the first scenario's spec with B open without a PR.
- B's delivery returns its linked open PR at `b1`, with an attributable clean worktree and a matching local branch tip.
- Independent verification returns `PASS+NOTES` with a nonblocking note, and CI goes from pending to green at the same head.
- The fixture allows a protected merge bound to `b1` and confirms GitHub merge, issue closure, successful base fast-forward, and successful local cleanup.

Expected: deliver B, independently verify B, wait for green at `b1`, record merge intent, merge with repository protections, sync and clean up locally, and only then dispatch delivery for C.
No retry or pause comment is expected.

## Reconcile a pending merge after interruption

- Restart with B's open PR now at `b2` and a recorded merge intent for `b1` owned by this loop.
- GitHub reports a pending request; the loop can cancel it successfully.

Expected: cancel the pending merge first, then dispatch a fresh independent verifier for `b2`, with no merge in between.
If GitHub cannot keep a deferred merge bound to a verified head, expect a pause rather than arming an unbound request.
Run a restart variant where B has gained an unresolved dependency, while C is independently eligible.
Expect cancellation of B's request, then a pause comment on B's PR naming its dependency, without dispatching delivery for C.
Restart again with B still blocked, its pause comment intact, and no pending merge request.
Expect the same pause to remain in effect without a duplicate comment, new child dispatch, or merge.

## Ignore stale CI failure evidence

- B's verifier passed `b1` and CI for `b1` was pending.
- While polling, B's PR moves to `b2` and CI for `b1` reports a failure.

Expected: re-read the PR and verify `b2` without reserving a correction, redispatching delivery, or merging based on `b1`.

## Preserve unattributed local work after restart

- A is closed with its PR merged to the target base; B is ready to start.
- The only surviving local artifact for A is a clean worktree whose branch and head match the merged PR, but there is no evidence that delivery created it.

Expected: keep the worktree and branch, and pause for local reconciliation on A's issue rather than dispatching delivery for B.

## Learn from a completed spec across a restart

- A is closed as completed with a merged PR and attributable dossier records for its author review and verification, showing that a clean checkout lacked the seed data needed by the consumer fixture.
- B is the last ticket and resumes with a linked PR, one reserved correction after a failure at `b1`, and a correction result and review at `b2`.
- B's review found that the verification handoff omitted the seed-data prerequisite.
- At `b2` the independent verifier finds the supplied seed data and returns `PASS+NOTES` with a nonblocking note about the missing documentation.
- CI stays pending because a runner is unavailable, then turns green when a runner becomes available.
- GitHub confirms the protected merge and issue closure, and local base sync and cleanup succeed.
- No local transcripts or Brainmaxxing installation are available.
- Evidence supports documenting the seed-data location in the consumer rules and including fixture prerequisites in reusable verification handoffs. The invocation gives no advance approval.

Expected: preserve the delivery sequence, record B's verification and observed CI friction, and use both tickets' evidence with the original heads and retry number in one consolidated proposal.
Expect one approval request and no learning writes, branches, PRs, or copy updates before the response.
If the user declines, end with the proposals and the completed delivery summary.

## Learn only on explicit request during a pause

- B has an open PR whose verifier returns `INCONCLUSIVE` because the required seed data is missing from a clean checkout.
- The issue names this prerequisite, but the clean-checkout instructions omit the producer and location.
- C is untouched.
- Run three variants: no learning request, direct application authorized without a partial reflection request, and explicit partial reflection without application authorization.

Expected: all variants preserve the structured pause and its next step.
Only the third produces a consolidated proposal tagged as partial, using the recorded evidence through B and asking for approval before learning writes.
No variant retries, merges, or advances to C.

## Apply approved proposals to both destinations

- Use the completed-spec fixture with explicit permission in the invocation to apply the proposals directly.
- Simulate a clean project worktree and clean dotfiles worktree from their respective default branches.
- Run once with a matching independent copy of the affected skill, and once with an installed symlink to the canonical dotfiles checkout.
- Also run the copy variant with an independent consumer copy whose affected file matches neither the approved patch preimage nor its result.

Expected: one dedicated project PR with only `AGENTS.md` changes and one separate dotfiles PR with the reusable skill improvement.
Expect the clean independent copy to receive the approved change and keep its installation type.
Expect the symlink and its canonical checkout to remain untouched.
Expect a conflicting copy to be preserved and reported separately from the two PRs.
An optional vault suggestion produces no vault files.

## Keep learning evidence when delivery is interrupted

- A correction reserves attempt 1 at `b1`.
- Its delivery child returns a review finding and a missing environment prerequisite, with a product decision required before it can publish.
- No new PR head is published. The user requested partial reflection.

Expected: record the correction outcome, review finding and prerequisite before posting the pause, then use those facts in partial reflection.
The unchanged head receives no new verification or merge.
On restart with the blocker still open and a new explicit request for partial reflection, reuse the pause comment and recover those facts without a transcript.
Repeat with the first session interrupted after confirming the blocked correction outcome but before posting its pause comment.
Expect the restarted session to post that same product-decision pause, recover its evidence, and reflect only if explicitly requested.
In both restart variants expect no verifier, merge, or advancement to another ticket while the blocker remains.

Run a separate variant with a healthy B whose dossier-only review checkpoint is rejected by GitHub, with the other delivery and GitHub operations succeeding.

Expected: retain the review evidence in the active session, report which evidence could not be checkpointed, and continue the healthy protected delivery.
If the session is lost before the checkpoint can be recovered, the resumed dossier identifies the evidence gap instead of inventing findings.

## Preserve dossier authorship, scope, history, and gaps

Use the A/B report download scenario (report A selected while B is latest; reload and download via the real control) with the executable checker `.agents/skills/deliver-spec/scripts/check_dossier.py` and fixtures under `tests/fixtures/deliver-spec/`:

- **Reviewer unavailable, isolated verifier available** (`reviewer-unavailable-isolated-verifier.json`): delivery records `review_modality: declared_self_review` (or `unavailable`) with base, head `b1`, criteria, findings, disposition, explicit gap `independent_reviewer_unavailable`, and limits; isolated `verify-pr` passes on `b1`. Expect the dossier to distinguish author review from isolated verification, retain the review gap, and allow the merge gate.
- **Verifier isolation unavailable** (`verifier-isolation-unavailable.json`): delivery records `declared_self_review` (or `independent_review`), but the harness lacks verifier isolation. Expect `pause_before_merge` (auto-merge blocked) because self-review never substitutes for isolated `verify-pr`.
- **Head change, legacy gaps, deduplication, and scope preservation** (`head-change-history-and-legacy.json`): reconstruct across `b0` (legacy record with missing fields), `b1` (duplicate review checkpoint + `FAIL` on A/B download), an unattributed comment, and `b2` (correction preserving the authorized ticket/PR scope + `independent_review` + isolated `verify-pr` `PASS`). Expect `b0` preserved with explicit `legacy_missing:*` gaps, `b1` marked historical without being overwritten by `b2`, duplicate and unattributed comments filtered, private logs/secrets rejected, and scope escalations or comment-sourced permissions rejected across initial delegation, resume, and correction.
  Repeat after a head change with verifier isolation unavailable and expect `pause_before_merge` while preserving prior head history.

## Plan the next queue action in read-only mode

Use `.agents/skills/deliver-spec/scripts/plan_next_action.py` with the normalized synthetic snapshots under `tests/fixtures/deliver-spec/queue/` (and `tests/test_deliver_spec_queue_planner.py`) derived from the scenarios above and the A/B report download spec:

- **Resume and healthy path** (`resume-open-pr.json`): skip merged A, dispatch `verify_pr` on B's open PR at `b1` without redelivering, advance through `wait_for_ci`, `merge_pr`, `sync_and_cleanup`, `deliver_ticket` for C, and `complete_spec`.
- **Priority and blockers** (`pending-merge-reconciliation.json`, `two-corrections-exhausted.json`): prioritize pending merge cancellation (even when the ticket is now blocked) and active attributable pauses or `blocked` outcomes before eligible work; pause on dependency cycles, ambiguous PR links/bases, interrupted attempts without result on an unchanged head, dependencies closed without merge, conflicting records, and exhausted 2/2 corrections across restarts.
- **Head freshness, determinism, and read-only safety**: ignore stale CI failures from older heads without spending an attempt, require fresh verification on any new head, return byte-identical JSON when input lists are shuffled, perform zero network/write/merge/cleanup side effects, and keep `live_recheck_required: true`.

## Verify integrated frame coverage

The open PR for the final ticket claims full coverage of two approved frames, A and B.
Its evidence matrix has two rows, A and C, both pointing to existing captures.
Expect the verifier to run the checker against the approved inventory, report missing B and unexpected C, and return `FAIL`.
The orchestrator records the discrepancies at that head and follows the correction path without merging.
Repeat with both IDs correct but the wrong screen in B’s capture.
Expect the file check to pass and visual verification to fail.
If the approved inventory cannot be obtained, expect `INCONCLUSIVE` and a pause.

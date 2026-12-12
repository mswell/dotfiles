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

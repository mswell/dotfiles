---
name: deliver-spec
description: Orchestrate a GitHub spec issue sequentially across its child tickets using isolated delivery and verification sessions, guarded auto-merge, and local cleanup. Use when delivering a multi-ticket spec end to end.
---

# Deliver a spec

Read the GitHub parent spec issue and discover its child tickets, their open/closed state, and their declared dependencies.
Confirm the repository's target base branch and verify that the local checkout is ready before starting.
Order open tickets so each ticket runs only after every declared dependency is closed and merged.
Execute strictly one ticket at a time without running tickets in parallel or stacking PRs.

Keep the parent orchestrator session lightweight.
Track only the ticket queue, current ticket status, PR URL, head revision, verification verdict, and merge state.
Delegate implementation and verification to fresh child sessions instead of doing them in the parent session.

## Deliver each ticket in a fresh session

If open tickets remain in the spec but none is unblocked (for example due to a dependency cycle, an unresolved external dependency, or a dependency closed without merging), stop the loop and report the blocked tickets and their unresolved dependencies to the user.
For the next unblocked open ticket, launch a fresh child session using the current harness's delegation mechanism to run `deliver-issue`.
Start that session without the conversation from previous tickets.
Pass the ticket reference, target base branch, and repository path, and authorize PR publication for the ticket.
Let `deliver-issue` run its normal workflow, including its internal `team-code-review` step, and return the PR URL, head branch, head revision, and worktree path.
If delivery stops without an open PR, stop the loop and report the ticket and reason to the user.

## Verify each PR in an independent session

Before verifying, confirm that the current harness can launch a fresh child session for `verify-pr` isolated from the author session.
If the harness does not support real session isolation for the verifier, explicitly block auto-merge, leave the PR open without merging, stop the loop, and hand the PR to a human reviewer stating that isolated verification is unavailable in this harness.

When isolation is supported, launch a separate fresh child session to run `verify-pr` without the implementation conversation.
Pass the ticket reference, PR URL, target base branch, and head revision.
Collect the returned verdict (`PASS`, `PASS+NOTES`, `FAIL`, or `INCONCLUSIVE`), the verified revision, and any notes.

## Auto-merge, sync, and clean up

Enable auto-merge only when all of the following conditions hold:

- `verify-pr` ran in an isolated child session and returned `PASS` or `PASS+NOTES` with no blocking findings.
- The PR head still points to the exact revision verified by `verify-pr`.
- CI checks for the verified PR head are green with no failing checks.

Trigger auto-merge while respecting the repository's default merge strategy and branch protection rules, without bypassing checks or protections.
Wait until GitHub confirms that the PR is merged before advancing.

Once the merge is complete, update the local target base branch by fast-forwarding from the remote (switching back to the target base branch first if no dedicated worktree was used).
Remove any dedicated worktree created for the completed ticket without force flags, preserving unrelated local edits.
Delete the completed ticket's local branch with safe deletion (`git branch -d`).
If safe deletion is refused specifically as not fully merged because the repository used a squash or rebase merge, confirm that the branch is not checked out in any worktree, that GitHub reports the PR as merged, and that the local branch still points to the exact merged PR head revision, then delete the branch ref atomically against that revision (`git update-ref -d refs/heads/<branch> <merged-head-oid>`) instead of blind force deletion.
If the worktree or local branch cannot be cleaned up safely (for example due to uncommitted changes, extra local commits beyond the merged PR head, or a failed base sync), stop the loop before starting the next ticket and report the remaining state to the user.

If `verify-pr` returns `FAIL`, `INCONCLUSIVE`, or `PASS+NOTES` with a blocking condition, or if CI or merge fails, do not merge.
Stop the loop and report the ticket, PR URL, verdict, and blocking evidence to the user.

## Complete the spec

When every ticket in the spec is closed and merged, report the summary of delivered tickets, PR URLs, verdicts, and the synced base revision.
Keep `deliver-issue`, `team-code-review`, and `verify-pr` independent so each remains directly usable outside `deliver-spec`.

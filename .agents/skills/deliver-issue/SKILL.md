---
name: deliver-issue
description: Deliver a ready issue on a branch through test-driven implementation, author verification and a reviewable pull request. Use when the user wants the issue implemented.
---

# Deliver an issue

Read the issue and state its title, intended behavior, agreed test interface and dependencies.
A test interface named in an approved issue counts as agreed.
Resolve facts from the repository; ask about a missing decision when it changes the acceptance criteria or which behavior to test.
When a decision or review trade-off needs user input, explain what each option changes in practice and call out material risks or maintenance costs.
Check the intended base, current worktree, existing branch and PR so a retry resumes the same work and preserves unrelated edits.

## Check for an open PR dependency

When choosing a starting branch, use the issue links and available PR metadata to check whether this delivery needs a change in an open PR.
Recheck candidate dependencies before opening or retargeting a PR, since the parent may have merged.
Confirm that the required contract, migration, or behavior is absent from the intended target branch and present in the candidate PR.
Treat edits to the same file as a possible conflict. Require a concrete dependency to suggest stacking.

In **spec mode**, when a confirmed dependency exists only in an open PR, return to the parent orchestrator with the missing contract and the blocking PR reference. Do not switch the base branch or create a stacked PR.

In **standalone mode**, for a confirmed dependency, name the required change, link the parent PR, and propose its head branch as the base so the child diff contains only this issue's changes.
Explain that the child will target the original destination once the parent lands.
Use an explicitly requested base when the user approves the stack. Until then, leave publication against a different base pending and continue any local work that can proceed safely.
When there is no confirmed dependency, continue with the intended base. If PR metadata is unavailable, state what remains unverified when it affects the base choice.

## Reproduce bugs and compare hypotheses

Before changing implementation for a bug, record:

- **Reproduction** on the agreed test interface (input, action, expected vs observed behavior).
- **Hypothesis** backed by observed **evidence**.
- Pertinent **historical constraint**; if the history is unknown, explicitly declare the gap (`history_unknown` and `history_gap`) rather than omitting it.
- **Preserved behavior** that must continue working after the fix.

When two or more plausible alternatives exist, compare each on `smallest_experiment`, `cost`, `reversibility`, and `product_impact`.
Local analysis is sufficient; do not require an arena, parallel agents, or three implementations.
Skip the comparison step for a direct/trivial fix with a single clear cause.

To validate a delivery brief reproducibly, run:

```sh
python3 .agents/skills/deliver-issue/scripts/check_repro_brief.py <brief.json>
```

## Implement with TDD

1. Take one observable behavior through an agreed public interface. For a bug, reproduce the reported symptom first.
2. Write one focused test. Run it and observe the expected failure before changing the implementation. Fix an unrelated setup failure before counting the test as red.
3. Make the smallest implementation that passes that test. Run it again and capture the result.
4. Repeat one vertical slice at a time. Run focused checks and typechecking as the change grows. Review refactoring opportunities once the behavior is green.
5. Run the project's full applicable suite at the end, report any checks that could not run, and review the diff against the issue and repository standards. Recheck affected behavior after corrections.

For work where an automated red test is impractical, record the reason and the repeatable observation used instead.
For documentation or visual acceptance this may mean following the instructions in a clean environment or inspecting the rendered result.

## Verify as the author

Exercise the issue's scenario through the consumer's real entry point.
Record what ran, the input, expected and observed behavior, and any limits.
For web UI changes, exercise and visually inspect the rendered page in a real browser (checking layout, interactive flows, and console errors) rather than relying only on HTTP status or HTML substring assertions.
For a statistical claim, run the agreed evaluation and report the metric against its threshold.

## Run an independent code review

Once implementation and author checks are ready, launch a fresh subagent to run `/team-code-review` before returning the local delivery or publishing the PR.
Use the current harness's delegation mechanism and start the reviewer without the implementation conversation.
Give it the issue and acceptance criteria, the actual worktree path, the target branch and base revision, and the HEAD to review.
Ask it to read the skill and review the entire delivery against that base, including relevant staged, unstaged, and untracked files.
The reviewer returns findings to the delivery session and leaves edits and publication to the delivering agent.

Wait for the report and check the findings against the issue and code.
Fix confirmed issues within scope and rerun the affected checks.
Ask a fresh reviewer to look at any material behavior changes made in response.
Bring unresolved findings and any remaining coverage gaps into the delivery summary or PR evidence as appropriate.

If the harness has no subagent tool, use a supported fresh local session when one is available and collect its result in the delivery session.
If neither is available, review the diff in the delivery session and report that independent review could not run.

## Hand off the delivery

Keep the branch, commits and PR limited to this issue.
Honor the requested Git scope; when publication is authorized, push and open or update the matching PR with the issue, evidence and checks.
When passing PR or comment bodies to CLI commands like `gh pr create` or `gh pr comment`, use a single-quoted heredoc (`<<'EOF'`) or `--body-file` instead of double-quoted strings so shell metacharacters and backticks are not executed.
If publication is outside the requested scope, provide the local result and PR draft, along with the issue reference, worktree path, target branch, and HEAD.

Once a PR is open, return its URL and head revision and point to `verify-pr` for independent acceptance verification.

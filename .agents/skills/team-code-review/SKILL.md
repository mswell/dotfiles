---
name: team-code-review
description: Review local work before a PR, a branch, or an open PR for regressions, missed requirements, and violations of documented project conventions. Use when the team wants actionable findings on a proposed change.
---

# Review a change

For a second-session review before a PR, open the author's actual checkout or worktree.
Identify the branch and the requested scope from there.
For just the uncommitted edits, compare tracked files against HEAD and read relevant untracked files listed by Git.
For a whole delivery, include commits since the merge-base with the target branch as well as staged, unstaged, and relevant untracked files.
Name the base used and record HEAD. If the author is editing concurrently, recheck the cited hunks before returning findings.

For an existing PR, record the base, head, and merge-base and review the merge-base-to-head diff.
For an empty scope, report what you compared and stop.

Read the linked issue or stated intent and the conventions that apply to the changed files.
If acceptance criteria are unavailable, review what can be established from callers, tests, and documented contracts, and name the missing context.

Trace a changed behavior from a real caller through the affected code and tests.
Check the intended behavior, the failure path, and compatibility with existing inputs where those paths changed.
For changes to AI prompts, models, or tools, check the claim against the relevant conversation, tool trace, or evaluation cases and threshold.
Use a focused test or example when it can settle a finding. Identify conclusions drawn from static inspection and results observed by running a check.

Report findings first, ordered by impact.
For each, cite the smallest relevant file and line, give the triggering input or condition and the observable consequence, and identify the expected behavior or applicable rule.
Compare with the base before attributing a defect to the patch.
Separate confirmed defects from questions that require an owner's decision. Omit unactionable style preferences.
If there are no actionable findings, say so and identify any material gap in coverage.

Return the review to the requester. Editing the patch or publishing comments requires a request for that action.
A request to independently demonstrate the PR's acceptance scenario belongs to the team's verify-pr step.

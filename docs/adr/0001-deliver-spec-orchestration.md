# GitHub-stateless spec orchestration with isolated verification and two-destination learning

Progress state for `deliver-spec` lives in GitHub (closed issues, open PRs, and pause comments on the PR or issue) rather than a versioned state file in consumer repositories. Tickets run strictly sequentially with isolated child sessions for `deliver-issue` and `verify-pr`, blocking auto-merge whenever the harness cannot isolate the verifier; `FAIL` or CI failures trigger up to two automatic correction retries before pausing with a PR comment, while `INCONCLUSIVE` or open product decisions pause immediately. End-of-spec reflection consumes an accumulated run dossier and routes approved learnings into two destinations (`AGENTS.md` via a dedicated PR in the target repo, and a clean branch/PR in `mswell/dotfiles` with local copy sync when not symlinked), keeping `brain/` vault creation optional.

## Considered Options

- **Local state file in the consumer repository**: Rejected because it pollutes target repos with orchestration metadata and drifts from actual GitHub PR/issue state on manual intervention.
- **Parallel or stacked-PR ticket execution**: Rejected for the initial design to avoid merge conflicts, stacked-PR rebasing churn, and auto-merge race conditions across ~10-ticket specs.
- **Single-session verification**: Rejected because author self-verification introduces confirmation bias and context bloat across multiple tickets.
- **Mandatory `brain/` vault**: Rejected to avoid forcing vault setup on repositories that only want actionable `AGENTS.md` and skill improvements.

## Consequences

- Resuming a paused spec is idempotent from GitHub state alone, and pause reasons are visible directly on the blocking PR or issue.
- Harnesses without isolated child-session support can still run implementation loops, but `deliver-spec` will refuse auto-merge and hand off the PR for human verification.
- Local `dotfiles` checkouts used via symlinks stay clean on `main` when skill improvements are proposed, since updates are written on a separate branch/worktree for PR submission.

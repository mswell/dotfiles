# Team code review scenarios

Reproducible scenarios for `team-code-review` (`python3 .agents/skills/team-code-review/scripts/check_review_findings.py <review.json>`):

- `team-code-review/async-late-response-overwrites-b.json`: spec #88 A/B report scenario where a late response for report A arrives out of order and overwrites active report B; traces cancellation, repetition, and out-of-order completion from the consumer and reports a `confirmed_defect` with condition, location, effect, and base comparison plus a `coverage_gap`.
- `team-code-review/async-protected-variant.json`: protected A/B report variant using `AbortController` and a monotonic `requestId` guard so stale responses are dropped; validates that the protected variant receives no false-positive `confirmed_defect`.
- `team-code-review/threshold-relaxed-unapproved.json`: latency threshold relaxed from 100 ms to 900 ms without an approved decision; validates that unapproved acceptance-bar weakening is flagged as `confirmed_defect` and cannot be passed off as `approved_change`.
- `team-code-review/threshold-relaxed-approved.json`: latency threshold relaxed from 100 ms to 900 ms backed by an explicit spec #88 decision; validates `approved_change` classification without false positives while also recording a `hypothesis` for warm-cache coverage.

Status:
- Observed: automated schema, classification, false-positive, and boundary checks executed by `tests/test_team_code_review.py`.
- Simulated: A/B report async traces and 100 ms -> 900 ms threshold diffs are synthetic JSON fixtures.
- Pending: end-to-end dossier aggregation with `deliver-spec` and cross-ticket verification belongs to follow-up tickets (#93, #96, #99).

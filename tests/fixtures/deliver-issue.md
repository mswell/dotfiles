# Delivery brief scenarios

Reproducible scenarios for `deliver-issue` (`python3 .agents/skills/deliver-issue/scripts/check_repro_brief.py <brief.json>`):

- `deliver-issue/bug-ab-selection-vs-download.json`: spec #88 A/B report bug comparing selection-persistence vs download-resolution hypotheses using local analysis (smallest experiment, cost, reversibility, product impact) while recording reproduction, evidence-backed hypothesis, historical constraint, and preserved behavior.
- `deliver-issue/bug-trivial-direct.json`: direct trivial bug fix that declares unknown history as an explicit gap and skips hypothesis comparison.
- `deliver-issue/dep-open-pr-spec.json`: spec-mode open PR dependency returning the missing contract to the parent without changing base or creating a stack.
- `deliver-issue/dep-open-pr-standalone.json`: standalone-mode open PR dependency proposing a stack and keeping base/stack unchanged pending explicit approval.

Status:
- Observed: automated schema and rule checks executed by `tests/test_deliver_issue_brief.py`.
- Simulated: A/B report consumer states and open PR dependency metadata are synthetic JSON fixtures.
- Pending: end-to-end orchestration with `deliver-spec` and `verify-spec` belongs to follow-up tickets (#93, #95, #96, #99).

# `deliver-spec` transversal acceptance fixture (`verify-spec` before and after integration)

Use `.agents/skills/deliver-spec/scripts/plan_next_action.py` together with `.agents/skills/verify-spec/scripts/verify_spec_journeys.py` and the synthetic snapshots under `tests/fixtures/deliver-spec/transversal/` (exercised by `tests/test_deliver_spec_transversal_acceptance.py`) using the A/B report scenario from spec `#88`:

- **Pre-integration candidate journey (`candidate-ab-journey.json`)**: Ticket `#89` (selection persistence) is merged; ticket `#94` has open PR `#105@b1` completing `J-AB-REPORT` with `verify-pr` green.
  - Expect `verify_spec_candidate` for `J-AB-REPORT` without repeating `verify-pr` or re-delivering `#94`.
  - On `FAIL` attributable to `#105@b1` (fixed-B download defect), expect `correct_pr` using the existing 2-attempt budget (pausing at 2/2).
  - On `INCONCLUSIVE` (missing reference A/B), unconfirmed harness isolation or a failure without explicit, consistent attribution to `#105`, expect `pause` on the PR with `attempts_used: 0`.
  - With an isolated harness but no `verifier_isolated: true` on the current PR or candidate verdict, expect `verify_pr` or `verify_spec_candidate` respectively.
  - On base movement (`base1` -> `base2`), expect prior candidate evidence invalidated (`verify_spec_candidate`).
  - On `PASS` + green CI, expect `merge_pr`.
- **Post-integration final base (`final-base-ab-failure.json`)**: All tickets (`#89`, `#94`) are closed and merged to `master`, cleanup is done, and base is synced at `base2`.
  - Without isolated `final_base` evidence on `base2`, expect `verify_spec_final_base` (`integration_status: tickets_integrated`, `acceptance_status: pending`, `reflection_action: none`).
  - On `FAIL` (fixed-B defect on `base2` via `verify_spec_journeys.py --variant fixed-b`), expect `pause` persisted on `parent_spec` (`ticket: null`, `pr: null`) with `integration_status: tickets_integrated`, `acceptance_status: pending`, reproduction, unlock condition, `prohibited_actions: [auto_revert, consume_closed_pr_attempts, reopen_prs]`, and `reflection_action: none` (or `run_partial_reflection` only when `partial_reflection_requested: true`).
  - On restart with that parent pause active on `base2`, expect the pause to persist without reopening PRs or re-delivering tickets.
  - On base movement (`base2` -> `base3`), expect prior `base2` `PASS` or `base2` parent pause to be invalidated and `verify_spec_final_base` dispatched for `base3`.
  - On isolated `PASS` covering all parent criteria on `base3` (via `verify_spec_journeys.py --variant correct`), expect `complete_spec` (`acceptance_status: accepted`, `reflection_action: run_full_reflection`).
- **Proportional single-issue flow**: A single closed/merged ticket with `journeys: []` proceeds directly to `complete_spec` and `run_full_reflection` without requiring `verify_spec_final_base`.

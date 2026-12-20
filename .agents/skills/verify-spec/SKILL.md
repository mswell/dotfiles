---
name: verify-spec
description: Independently verify a parent spec's integrated user journeys against an explicitly identified candidate revision or final base. Use for standalone or post-integration functional acceptance.
---

# Verify a specification

Use a clean session independent of the implementation authors.
If you authored the implementation, hand the parent spec and target revision to a fresh verifier; if a fresh session is unavailable, return the handoff and mark independent spec verification pending.

## Boundaries

- Never edit implementation files, publish comments or PRs unless explicitly requested, revert commits, open follow-up work automatically, or declare production validated.
- Always distinguish three separate layers in the report:
  1. **Integration** — whether child tickets are integrated on the final base or evaluated on a candidate revision prior to merge.
  2. **Functional acceptance** — whether the parent spec's end-to-end journeys pass on the explicitly identified revision.
  3. **Post-acceptance observation** — always reported as separate (`not_validated` / `production_validated: false`); pre-production or fixture verification never proves production behavior.

## Standalone interface and procedure

1. **Identify the target revision explicitly.** Accept either an explicitly identified candidate revision (`candidate`) or the integrated base (`final_base`), recording the exact revision SHA/ref. Reject missing revision identifiers or evidence collected from a different revision as `INCONCLUSIVE` with an explicit unlock condition.
2. **Read parent spec criteria independently from ticket evidence.** Load every acceptance criterion directly from the parent spec (or its `prepare-issue` journey map) before consulting ticket PRs or author claims. Keep every parent criterion in the inventory even if all child tickets omitted it.
   In candidate mode independently check the impact reasons against the diff and both revisions.
   Run each dispatched journey in full and report exclusions, prior coverage and deferrals separately.
   Request wider coverage for uncertainty or shared contracts before issuing a pass.
   On final_base start from the entire parent inventory and flag every omitted or unexercised criterion.
3. **Execute integrated journeys in a clean session.** Run the full end-to-end journey through the consumer's real entry point against independent reference artifacts (never trusting isolated component green tests or author expectations alone).
   - For the A/B report scenario: select version `A` while `B` is latest, reopen the client in a fresh process, download through the real control and compare bytes/SHA-256 against independent reference `A`, then switch to `B`, reopen, download and compare against independent reference `B`.
   - Detect both fixed-`B` delivery and fixed-`A` delivery even when isolated component checks pass, and detect omitted parent criteria.
   - Missing or non-distinct independent references return `INCONCLUSIVE` with an explicit unlock condition.
   - When the parent requires the same journey in multiple domains, run it through the public entry point in each required domain.
     Choose inputs whose expected decisions distinguish the domains using independent rules or fixtures.
     For example, with approval limits of 10 and 20, an amount of 15 must trigger review in the first domain and approval in the second.
     Include an unchanged control such as 5, which both approve.
     Where publication and rollback are in scope, exercise both in each domain and check the active version and the next decision after each change.
     Record expected and observed results per domain, including the control.
     A fixed route that contradicts a domain's expected result is a `FAIL`.
     If the available cases cannot distinguish routing, return `INCONCLUSIVE` and identify the missing reference or input.
   - When a journey resumes from linked records, start with a valid pair and vary the identity on either side, then omit it on both sides.
     Replay conflicting duplicates in both orders and include a compatible legacy control.
     Check the resulting action, its destination and any remaining retry budget before and after lifting a blocker.
4. **Apply visual coverage when applicable.** When UI or visual criteria apply, require both:
   - The approved frame inventory validated against captured files via `.agents/skills/deliver-spec/scripts/check_frames.py`, and
   - Independent visual inspection of the rendered frames or live browser beyond `check_frames.py` (checking layout, interactive states, visual defects, and console errors) on the same evaluated revision.
   Passing `check_frames.py` alone without visual inspection is `INCONCLUSIVE`.
5. **Map every parent criterion.** Record for each criterion:
   - `key`, `journey`, `revision` (`candidate` or `final_base` + exact SHA), `data` (inputs/references), `expected`, `observed`, `verdict`, and `gaps`.

## Reproducible offline check

For the offline integrated A/B reports scenario (with green isolated component tests, fixed-A/fixed-B wiring failures, omitted criteria detection, revision mismatch, and visual coverage checks), run the [bundled verifier](scripts/verify_spec_journeys.py):

```sh
python3 <skill-directory>/scripts/verify_spec_journeys.py \
  --spec-map tests/fixtures/prepare-issue/spec-complete.json \
  --fixture tests/fixtures/verify-spec/ab_integrated_fixture.py \
  --reference-dir tests/fixtures/verify-pr/references \
  --revision-kind final_base \
  --evaluated-revision <sha> \
  --variant correct
```

For a scoped candidate supply `--candidate-plan plan.json --base-head <current-base-sha>` with the planner's JSON dispatch, the exact PR head as `--evaluated-revision` and an independent parent map containing `journey_id` on every criterion.
Use factual impact reasons only and omit author conclusions from the handoff.
The A/B fixture always runs its integrated sequence and reports criteria for whole dispatched journeys.
Standalone verification without a plan and all final_base runs check every parent criterion.

When running from a clean installation outside the `dotfiles` checkout, pass explicit `--spec-map`, `--fixture`, and `--reference-dir` paths so the verifier never falls back to the source checkout. Frame inventory validation also works standalone when `verify-spec` is installed without `deliver-spec`.

## Verdicts

Return the revision, three-layer summary (integration, functional acceptance, post-acceptance observation), per-criterion mapping, gaps, and one verdict:

- **PASS** — all parent spec criteria passed integrated verification on the evaluated revision with no blocking gaps.
- **PASS+NOTES** — acceptance holds and non-blocking observations are recorded without blocking the verdict.
- **FAIL** — reproducible failure on an integrated journey (such as fixed-A or fixed-B delivery despite green isolated component tests, an omitted parent criterion, or a visual defect found in visual inspection), with minimal reproduction steps.
- **INCONCLUSIVE** — an essential gap prevents deciding acceptance (missing evaluated revision, evidence from a different revision, missing or non-distinct independent references, missing approved visual inventory, or missing visual inspection beyond `check_frames.py`), with an explicit unlock condition stating what will settle it.

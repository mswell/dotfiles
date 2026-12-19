# Reusable offline verification scenarios (`verify-pr`)

Reproducible offline A/B report fixture (`tests/fixtures/verify-pr/ab_reports_fixture.py`) with independent references (`tests/fixtures/verify-pr/references/report-a.txt` and `report-b.txt`, identical filename `report.txt`, URL `/downloads/report.txt`, size 32 bytes, and status `200`, but distinct byte contents and SHA-256 digests).

Run via the documented local verifier:

```sh
python3 .agents/skills/verify-pr/scripts/verify_ab_reports.py --before-variant swapped --after-variant correct
```

Scenarios covered:

- **Correct variant (`PASS`)**: selects `A` while `B` is latest, reopens client, downloads via the real control and matches independent reference `A`, then switches to `B`, reopens and matches independent reference `B`.
- **Swapped variant (`FAIL`)**: persists selection `A` and returns status `200`, filename `report.txt`, and identical size `32`, but delivers `B`'s bytes when `A` was requested; fails on independent byte/SHA-256 comparison.
- **Unavailable or identical reference (`INCONCLUSIVE`)**: missing or non-distinct independent reference files cannot establish identity and return `INCONCLUSIVE` with an explicit unlock condition.
- **Non-blocking observation (`PASS+NOTES`)**: preserves `PASS+NOTES` when acceptance holds and a non-blocking observation (such as a pre-existing warning or non-blocking base advance) is recorded.
- **Advanced base vs merge-base**: distinguishes patch effect on `merge_base` from integration risk when `base_tip != merge_base`, supporting isolated candidate integration (`candidate_verified`, `candidate_failed`, `candidate_unavailable`).
- **Changed revision**: moving `current_pr_head != pr_head` invalidates the verdict (`verdict_valid: false`, `stale: true`, `INCONCLUSIVE`).

Status:
- Observed: automated offline checks executed by `tests/test_verify_pr.py` and direct CLI runs of `verify_ab_reports.py`.
- Simulated: synthetic offline A/B consumer (`ab_reports_fixture.py`) and git revision metadata arguments.
- Pending: end-to-end orchestration with `deliver-spec` and `verify-spec` belongs to follow-up tickets (#93, #95, #96, #99).

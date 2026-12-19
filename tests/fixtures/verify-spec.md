# Reusable offline integrated verification scenarios (`verify-spec`)

Reproducible offline integrated A/B report fixture (`tests/fixtures/verify-spec/ab_integrated_fixture.py`) reusing the independent references from `verify-pr` (`tests/fixtures/verify-pr/references/report-a.txt` and `report-b.txt`, identical filename `report.txt`, URL `/downloads/report.txt`, size 32 bytes, status `200`, distinct SHA-256 digests) and the parent spec journey map from `prepare-issue` (`tests/fixtures/prepare-issue/spec-complete.json`).

Run via the standalone verifier script:

```sh
python3 .agents/skills/verify-spec/scripts/verify_spec_journeys.py \
  --spec-map tests/fixtures/prepare-issue/spec-complete.json \
  --revision-kind final_base \
  --evaluated-revision abc1234 \
  --variant correct
```

Scenarios covered:

- **Correct integrated variant (`PASS`)**: both isolated components (`SelectionStore`, `ReportDownloader`) pass and the full clean-session A/B journey matches independent references `A` and `B` on the explicitly identified revision. Distinguishes integration status, functional acceptance, and post-acceptance observation (`production_validated: false`).
- **Fixed-B integration failure (`FAIL`)**: isolated component checks pass (`isolated_components_ok: true`), selection `A` persists across reopen, and download returns HTTP `200` with matching filename and size, but integrated wiring delivers `B`'s bytes for `A`.
- **Fixed-A integration failure (`FAIL`)**: isolated component checks pass (`isolated_components_ok: true`), but after switching to `B`, integrated wiring still delivers `A`'s bytes.
- **Omitted parent criterion (`FAIL`)**: `tests/fixtures/verify-spec/spec-with-omitted-criterion.json` adds a parent criterion omitted by all child tickets (`audit-log-records-download`); the verifier reports it explicitly in `omitted_criteria` and fails acceptance.
- **Missing or non-distinct independent reference (`INCONCLUSIVE`)**: returns `INCONCLUSIVE` with an explicit unlock condition.
- **Evidence from another revision (`INCONCLUSIVE`)**: `--evidence-revision != --evaluated-revision` invalidates the verdict (`verdict_valid: false`) and returns an explicit unlock condition.
- **Visual coverage (`INCONCLUSIVE` / `PASS` / `FAIL`)**: validates `tests/fixtures/verify-spec/visual/frames.json` and `evidence.json` with `check_frames.py` and requires independent visual inspection (`inspection-pass.json` / `inspection-fail.json`) beyond `check_frames.py`.
- **Non-blocking observation (`PASS+NOTES`)**: records non-blocking notes without blocking acceptance.

Status:
- Observed: automated offline tests in `tests/test_verify_spec.py` and direct standalone CLI runs of `verify_spec_journeys.py`.
- Simulated: synthetic offline A/B consumer (`ab_integrated_fixture.py`), visual capture placeholder (`capture-ab.txt`), and git revision strings.
- Pending: integration of `verify-spec` into `deliver-spec` orchestration (#96) and end-to-end clean install rehearsal (#99).

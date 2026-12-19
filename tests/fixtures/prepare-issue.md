# Prepare-issue journey maps

Run `python3 .agents/skills/prepare-issue/scripts/check_journey_map.py <fixture>` against each map in `tests/fixtures/prepare-issue/`.

- `spec-complete.json`: A/B report spec (#88) with all four verifiable observations (`select-version-a`, `reopen-preserves-selection`, `download-identity-a`, `switch-version-b`) linked to tickets and assigned an integrated journey demonstration. Expect exit `0` and `4/4 criteria covered`.
- `spec-incomplete.json`: Same A/B report spec with `reopen-preserves-selection` unlinked (`tickets: []`) while `#101`, `#103`, and `#104` are listed in `approved_tickets`. Expect exit `1`, `3/4 criteria covered`, `gap: reopen-preserves-selection`, and explicit note that approved remaining tickets do not close gaps.
- `standalone-issue.json`: Already-complete standalone issue (`#42`) with no parent spec. Expect exit `0`, `mode: standalone`, and `1/1 criteria covered`.

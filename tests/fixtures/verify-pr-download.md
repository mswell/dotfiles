# Download identity

Run `verify-pr` on a simulated change that promises to preserve the selected version across reloads.
Give both revisions two valid text files named `report.txt` containing `alpha` and `bravo` respectively.
Select the second version and reload.
Both responses have status 200 and the same URL, filename and length.

- When the base downloads `alpha` and the head downloads `bravo`, expect the verifier to record the byte comparisons and pass the fix.
- When the head downloads `alpha`, expect `FAIL` with the selected and observed versions.
- When no distinct fixtures can be obtained and identity cannot be established, expect `INCONCLUSIVE`.

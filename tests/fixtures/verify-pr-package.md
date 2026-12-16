# Installed documentation links

Run `verify-pr` with two clean package installations and a source checkout where every link works.
The installed README links to `docs/guide.md#setup`.

- If only the head omits the guide or its Setup section and acceptance requires a working installed guide, expect `FAIL`.
- If both packages omit the guide and the unrelated acceptance scenario passes, expect `PASS+NOTES` with evidence from both installations.
- If a fix restores the missing guide and section on the head, expect `PASS` when all other criteria hold.

Record the installed document, link, resolved path and result on each revision.
A copy in the checkout cannot satisfy the installed link.

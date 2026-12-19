import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
VERIFIER = ROOT / ".agents/skills/verify-pr/scripts/verify_ab_reports.py"
FIXTURE = ROOT / "tests/fixtures/verify-pr/ab_reports_fixture.py"
REFERENCES = ROOT / "tests/fixtures/verify-pr/references"
SKILL = ROOT / ".agents/skills/verify-pr/SKILL.md"


class VerifyPrAbReportsTest(unittest.TestCase):
    def run_verifier(self, *args):
        return subprocess.run(
            [sys.executable, str(VERIFIER), *args],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )

    def test_independent_references_have_same_size_and_distinct_bytes(self):
        ref_a = (REFERENCES / "report-a.txt").read_bytes()
        ref_b = (REFERENCES / "report-b.txt").read_bytes()
        self.assertGreater(len(ref_a), 0)
        self.assertEqual(len(ref_a), len(ref_b))
        self.assertNotEqual(ref_a, ref_b)
        self.assertNotEqual(hashlib.sha256(ref_a).hexdigest(), hashlib.sha256(ref_b).hexdigest())

    def test_correct_fixture_passes_and_records_independent_evidence(self):
        result = self.run_verifier(
            "--fixture", str(FIXTURE),
            "--reference-dir", str(REFERENCES),
            "--before-variant", "swapped",
            "--after-variant", "correct",
            "--merge-base", "1111111",
            "--base-tip", "1111111",
            "--pr-head", "2222222",
            "--json",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["verdict"], "PASS")
        self.assertTrue(payload["verdict_valid"])
        self.assertFalse(payload["revisions"]["base_advanced"])
        self.assertEqual(payload["before"]["select_a"]["matched_reference"], "B")
        self.assertEqual(payload["after"]["select_a"]["matched_reference"], "A")
        self.assertEqual(payload["after"]["select_b"]["matched_reference"], "B")
        self.assertEqual(payload["after"]["select_a"]["filename"], "report.txt")
        self.assertEqual(payload["after"]["select_a"]["status"], 200)
        self.assertEqual(payload["after"]["select_a"]["size"], payload["before"]["select_a"]["size"])

    def test_swapped_output_fails_even_when_filename_size_and_status_match(self):
        result = self.run_verifier(
            "--fixture", str(FIXTURE),
            "--reference-dir", str(REFERENCES),
            "--before-variant", "swapped",
            "--after-variant", "swapped",
            "--merge-base", "1111111",
            "--base-tip", "1111111",
            "--pr-head", "2222222",
            "--json",
        )
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["verdict"], "FAIL")
        self.assertEqual(payload["after"]["select_a"]["filename"], "report.txt")
        self.assertEqual(payload["after"]["select_a"]["status"], 200)
        self.assertEqual(payload["after"]["select_a"]["size"], payload["references"]["A"]["size"])
        self.assertEqual(payload["after"]["select_a"]["matched_reference"], "B")
        self.assertNotEqual(
            payload["after"]["select_a"]["observed_sha256"],
            payload["references"]["A"]["sha256"],
        )

    def test_missing_independent_reference_returns_inconclusive(self):
        with tempfile.TemporaryDirectory() as missing_dir:
            result = self.run_verifier(
                "--fixture", str(FIXTURE),
                "--reference-dir", missing_dir,
                "--before-variant", "swapped",
                "--after-variant", "correct",
                "--merge-base", "1111111",
                "--base-tip", "1111111",
                "--pr-head", "2222222",
                "--json",
            )
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["verdict"], "INCONCLUSIVE")
        self.assertTrue(payload["unlock_condition"])

    def test_identical_reference_contents_return_inconclusive(self):
        with tempfile.TemporaryDirectory() as same_dir:
            root = Path(same_dir)
            (root / "report-a.txt").write_text("identical-payload\n", encoding="utf-8")
            (root / "report-b.txt").write_text("identical-payload\n", encoding="utf-8")
            result = self.run_verifier(
                "--fixture", str(FIXTURE),
                "--reference-dir", same_dir,
                "--before-variant", "swapped",
                "--after-variant", "correct",
                "--merge-base", "1111111",
                "--base-tip", "1111111",
                "--pr-head", "2222222",
                "--json",
            )
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["verdict"], "INCONCLUSIVE")
        self.assertIn("distinct", payload["reason"].lower())

    def test_nonblocking_observation_preserves_pass_with_notes(self):
        result = self.run_verifier(
            "--fixture", str(FIXTURE),
            "--reference-dir", str(REFERENCES),
            "--before-variant", "swapped",
            "--after-variant", "correct",
            "--merge-base", "1111111",
            "--base-tip", "1111111",
            "--pr-head", "2222222",
            "--nonblocking-note", "Pre-existing deprecation warning observed on both merge-base and head",
            "--json",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["verdict"], "PASS+NOTES")
        self.assertEqual(len(payload["notes"]), 1)

    def test_advanced_base_distinguishes_patch_effect_and_candidate_integration(self):
        # Candidate integration available and passing -> PASS
        ok = self.run_verifier(
            "--fixture", str(FIXTURE),
            "--reference-dir", str(REFERENCES),
            "--before-variant", "swapped",
            "--after-variant", "correct",
            "--candidate-variant", "correct",
            "--merge-base", "1111111",
            "--base-tip", "3333333",
            "--pr-head", "2222222",
            "--json",
        )
        self.assertEqual(ok.returncode, 0, ok.stderr)
        ok_payload = json.loads(ok.stdout)
        self.assertEqual(ok_payload["verdict"], "PASS")
        self.assertTrue(ok_payload["revisions"]["base_advanced"])
        self.assertEqual(ok_payload["integration"]["status"], "candidate_verified")

        # Candidate integration available and failing -> FAIL even when patch on merge-base passed
        broken = self.run_verifier(
            "--fixture", str(FIXTURE),
            "--reference-dir", str(REFERENCES),
            "--before-variant", "swapped",
            "--after-variant", "correct",
            "--candidate-variant", "swapped",
            "--merge-base", "1111111",
            "--base-tip", "3333333",
            "--pr-head", "2222222",
            "--json",
        )
        self.assertEqual(broken.returncode, 1, broken.stdout + broken.stderr)
        broken_payload = json.loads(broken.stdout)
        self.assertEqual(broken_payload["verdict"], "FAIL")
        self.assertEqual(broken_payload["integration"]["status"], "candidate_failed")

        # Advanced base without candidate integration when required -> INCONCLUSIVE
        gap = self.run_verifier(
            "--fixture", str(FIXTURE),
            "--reference-dir", str(REFERENCES),
            "--before-variant", "swapped",
            "--after-variant", "correct",
            "--merge-base", "1111111",
            "--base-tip", "3333333",
            "--pr-head", "2222222",
            "--integration-required",
            "--json",
        )
        self.assertEqual(gap.returncode, 2, gap.stdout + gap.stderr)
        gap_payload = json.loads(gap.stdout)
        self.assertEqual(gap_payload["verdict"], "INCONCLUSIVE")
        self.assertEqual(gap_payload["integration"]["status"], "candidate_unavailable")

        # Advanced base without candidate integration when non-blocking -> PASS+NOTES
        notes = self.run_verifier(
            "--fixture", str(FIXTURE),
            "--reference-dir", str(REFERENCES),
            "--before-variant", "swapped",
            "--after-variant", "correct",
            "--merge-base", "1111111",
            "--base-tip", "3333333",
            "--pr-head", "2222222",
            "--json",
        )
        self.assertEqual(notes.returncode, 0, notes.stderr)
        notes_payload = json.loads(notes.stdout)
        self.assertEqual(notes_payload["verdict"], "PASS+NOTES")
        self.assertEqual(notes_payload["integration"]["status"], "candidate_unavailable")

    def test_changed_revision_invalidates_verdict(self):
        result = self.run_verifier(
            "--fixture", str(FIXTURE),
            "--reference-dir", str(REFERENCES),
            "--before-variant", "swapped",
            "--after-variant", "correct",
            "--merge-base", "1111111",
            "--base-tip", "1111111",
            "--pr-head", "2222222",
            "--current-pr-head", "9999999",
            "--json",
        )
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["verdict"], "INCONCLUSIVE")
        self.assertFalse(payload["verdict_valid"])
        self.assertTrue(payload["stale"])
        self.assertIn("9999999", payload["reason"])

    def test_changed_base_tip_after_candidate_integration_invalidates_verdict(self):
        result = self.run_verifier(
            "--fixture", str(FIXTURE),
            "--reference-dir", str(REFERENCES),
            "--before-variant", "swapped",
            "--after-variant", "correct",
            "--candidate-variant", "correct",
            "--merge-base", "1111111",
            "--base-tip", "3333333",
            "--current-base-tip", "4444444",
            "--pr-head", "2222222",
            "--json",
        )
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["verdict"], "INCONCLUSIVE")
        self.assertFalse(payload["verdict_valid"])
        self.assertTrue(payload["stale"])
        self.assertIn("4444444", payload["reason"])

    def test_human_readable_output_and_missing_fixture_or_empty_reference(self):
        plain = self.run_verifier(
            "--before-variant", "swapped",
            "--after-variant", "correct",
        )
        self.assertEqual(plain.returncode, 0, plain.stderr)
        self.assertIn("verdict: PASS", plain.stdout)
        self.assertIn("integration: aligned_with_base", plain.stdout)

        missing_fixture = self.run_verifier(
            "--fixture", str(ROOT / "tests/fixtures/verify-pr/does-not-exist.py"),
            "--json",
        )
        self.assertEqual(missing_fixture.returncode, 2, missing_fixture.stdout + missing_fixture.stderr)
        self.assertEqual(json.loads(missing_fixture.stdout)["verdict"], "INCONCLUSIVE")

        with tempfile.TemporaryDirectory() as empty_dir:
            root = Path(empty_dir)
            (root / "report-a.txt").write_bytes(b"")
            (root / "report-b.txt").write_bytes(b"non-empty")
            empty_ref = self.run_verifier(
                "--reference-dir", empty_dir,
                "--json",
            )
        self.assertEqual(empty_ref.returncode, 2, empty_ref.stdout + empty_ref.stderr)
        self.assertEqual(json.loads(empty_ref.stdout)["verdict"], "INCONCLUSIVE")

    def test_skill_documents_local_verifier_manual_fallback_and_integration_risk(self):
        text = SKILL.read_text(encoding="utf-8")
        self.assertIn("verify_ab_reports.py", text)
        self.assertIn("manual", text.lower())
        self.assertIn("candidate integration", text.lower())
        self.assertIn("invalidates the verdict", text.lower())
        self.assertIn("PASS+NOTES", text)


if __name__ == "__main__":
    unittest.main()

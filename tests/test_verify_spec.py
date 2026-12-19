import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
VERIFIER = ROOT / ".agents/skills/verify-spec/scripts/verify_spec_journeys.py"
FIXTURE = ROOT / "tests/fixtures/verify-spec/ab_integrated_fixture.py"
SPEC_MAP = ROOT / "tests/fixtures/prepare-issue/spec-complete.json"
OMITTED_SPEC_MAP = ROOT / "tests/fixtures/verify-spec/spec-with-omitted-criterion.json"
REFERENCES = ROOT / "tests/fixtures/verify-pr/references"
VISUAL_DIR = ROOT / "tests/fixtures/verify-spec/visual"
SKILL = ROOT / ".agents/skills/verify-spec/SKILL.md"
TEAM_DOCS = ROOT / "docs/agents/team-skills.md"


class VerifySpecJourneysTest(unittest.TestCase):
    def run_verifier(self, *args):
        return subprocess.run(
            [sys.executable, str(VERIFIER), *args],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )

    def test_correct_variant_passes_on_final_base_and_maps_all_criteria(self):
        result = self.run_verifier(
            "--spec-map", str(SPEC_MAP),
            "--fixture", str(FIXTURE),
            "--reference-dir", str(REFERENCES),
            "--revision-kind", "final_base",
            "--evaluated-revision", "abc1234",
            "--variant", "correct",
            "--json",
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["verdict"], "PASS")
        self.assertTrue(payload["verdict_valid"])
        self.assertEqual(payload["revision"]["kind"], "final_base")
        self.assertEqual(payload["revision"]["evaluated_revision"], "abc1234")
        self.assertEqual(payload["layers"]["integration"]["status"], "integrated")
        self.assertEqual(payload["layers"]["functional_acceptance"]["verdict"], "PASS")
        self.assertTrue(payload["layers"]["functional_acceptance"]["isolated_components_ok"])
        self.assertTrue(payload["layers"]["functional_acceptance"]["integrated_journey_ok"])
        self.assertEqual(payload["layers"]["post_acceptance_observation"]["status"], "not_validated")
        self.assertFalse(payload["layers"]["post_acceptance_observation"]["production_validated"])
        self.assertEqual(payload["omitted_criteria"], [])
        self.assertEqual(len(payload["criteria"]), 4)
        for item in payload["criteria"]:
            for field in ("key", "journey", "revision", "data", "expected", "observed", "verdict", "gaps"):
                self.assertIn(field, item)
            self.assertEqual(item["revision"], "abc1234")
            self.assertEqual(item["verdict"], "PASS")
            self.assertEqual(item["gaps"], [])

    def test_fixed_b_fails_integrated_journey_even_when_isolated_components_pass(self):
        result = self.run_verifier(
            "--spec-map", str(SPEC_MAP),
            "--fixture", str(FIXTURE),
            "--reference-dir", str(REFERENCES),
            "--revision-kind", "candidate",
            "--evaluated-revision", "def5678",
            "--variant", "fixed-b",
            "--json",
        )
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["verdict"], "FAIL")
        self.assertEqual(payload["revision"]["kind"], "candidate")
        self.assertEqual(payload["layers"]["integration"]["status"], "candidate_unmerged")
        self.assertTrue(payload["layers"]["functional_acceptance"]["isolated_components_ok"])
        self.assertFalse(payload["layers"]["functional_acceptance"]["integrated_journey_ok"])
        by_key = {item["key"]: item for item in payload["criteria"]}
        self.assertEqual(by_key["select-version-a"]["verdict"], "PASS")
        self.assertEqual(by_key["reopen-preserves-selection"]["verdict"], "PASS")
        self.assertEqual(by_key["download-identity-a"]["verdict"], "FAIL")
        self.assertEqual(by_key["switch-version-b"]["verdict"], "PASS")

    def test_fixed_a_fails_integrated_journey_even_when_isolated_components_pass(self):
        result = self.run_verifier(
            "--spec-map", str(SPEC_MAP),
            "--fixture", str(FIXTURE),
            "--reference-dir", str(REFERENCES),
            "--revision-kind", "final_base",
            "--evaluated-revision", "def5678",
            "--variant", "fixed-a",
            "--json",
        )
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["verdict"], "FAIL")
        self.assertTrue(payload["layers"]["functional_acceptance"]["isolated_components_ok"])
        self.assertFalse(payload["layers"]["functional_acceptance"]["integrated_journey_ok"])
        by_key = {item["key"]: item for item in payload["criteria"]}
        self.assertEqual(by_key["download-identity-a"]["verdict"], "PASS")
        self.assertEqual(by_key["switch-version-b"]["verdict"], "FAIL")

    def test_omitted_parent_criterion_is_detected_and_fails(self):
        result = self.run_verifier(
            "--spec-map", str(OMITTED_SPEC_MAP),
            "--fixture", str(FIXTURE),
            "--reference-dir", str(REFERENCES),
            "--revision-kind", "final_base",
            "--evaluated-revision", "abc1234",
            "--variant", "correct",
            "--json",
        )
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["verdict"], "FAIL")
        self.assertIn("audit-log-records-download", payload["omitted_criteria"])
        by_key = {item["key"]: item for item in payload["criteria"]}
        self.assertEqual(by_key["audit-log-records-download"]["verdict"], "FAIL")
        self.assertTrue(by_key["audit-log-records-download"]["gaps"])

    def test_missing_reference_returns_inconclusive_with_unlock_condition(self):
        with tempfile.TemporaryDirectory() as missing_dir:
            result = self.run_verifier(
                "--spec-map", str(SPEC_MAP),
                "--fixture", str(FIXTURE),
                "--reference-dir", missing_dir,
                "--revision-kind", "final_base",
                "--evaluated-revision", "abc1234",
                "--variant", "correct",
                "--json",
            )
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["verdict"], "INCONCLUSIVE")
        self.assertTrue(payload["unlock_condition"])

    def test_evidence_from_different_revision_returns_inconclusive(self):
        result = self.run_verifier(
            "--spec-map", str(SPEC_MAP),
            "--fixture", str(FIXTURE),
            "--reference-dir", str(REFERENCES),
            "--revision-kind", "final_base",
            "--evaluated-revision", "abc1234",
            "--evidence-revision", "9999999",
            "--variant", "correct",
            "--json",
        )
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["verdict"], "INCONCLUSIVE")
        self.assertFalse(payload["verdict_valid"])
        self.assertFalse(payload["revision"]["matches"])
        self.assertIn("abc1234", payload["unlock_condition"])
        self.assertIn("9999999", payload["reason"])

    def test_missing_evaluated_revision_returns_inconclusive(self):
        result = self.run_verifier(
            "--spec-map", str(SPEC_MAP),
            "--fixture", str(FIXTURE),
            "--reference-dir", str(REFERENCES),
            "--revision-kind", "final_base",
            "--evaluated-revision", "",
            "--variant", "correct",
            "--json",
        )
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["verdict"], "INCONCLUSIVE")
        self.assertTrue(payload["unlock_condition"])

    def test_nonblocking_note_returns_pass_with_notes(self):
        result = self.run_verifier(
            "--spec-map", str(SPEC_MAP),
            "--fixture", str(FIXTURE),
            "--reference-dir", str(REFERENCES),
            "--revision-kind", "final_base",
            "--evaluated-revision", "abc1234",
            "--variant", "correct",
            "--nonblocking-note", "Post-deploy telemetry observation remains pending.",
            "--json",
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["verdict"], "PASS+NOTES")
        self.assertEqual(len(payload["notes"]), 1)

    def test_visual_coverage_requires_approved_inventory_and_visual_inspection_beyond_check_frames(self):
        # 1. check_frames passes, but visual inspection was omitted -> INCONCLUSIVE
        no_inspect = self.run_verifier(
            "--spec-map", str(SPEC_MAP),
            "--fixture", str(FIXTURE),
            "--reference-dir", str(REFERENCES),
            "--revision-kind", "final_base",
            "--evaluated-revision", "abc1234",
            "--variant", "correct",
            "--visual-inventory", str(VISUAL_DIR / "frames.json"),
            "--visual-evidence", str(VISUAL_DIR / "evidence.json"),
            "--json",
        )
        self.assertEqual(no_inspect.returncode, 2, no_inspect.stdout + no_inspect.stderr)
        no_inspect_payload = json.loads(no_inspect.stdout)
        self.assertEqual(no_inspect_payload["verdict"], "INCONCLUSIVE")
        self.assertTrue(no_inspect_payload["visual_coverage"]["check_frames_ok"])
        self.assertFalse(no_inspect_payload["visual_coverage"]["visual_inspection_ok"])
        self.assertIn("visual inspection", no_inspect_payload["unlock_condition"].lower())

        # 2. check_frames passes AND visual inspection passes on matching revision -> PASS
        visual_ok = self.run_verifier(
            "--spec-map", str(SPEC_MAP),
            "--fixture", str(FIXTURE),
            "--reference-dir", str(REFERENCES),
            "--revision-kind", "final_base",
            "--evaluated-revision", "abc1234",
            "--variant", "correct",
            "--visual-inventory", str(VISUAL_DIR / "frames.json"),
            "--visual-evidence", str(VISUAL_DIR / "evidence.json"),
            "--visual-inspection", str(VISUAL_DIR / "inspection-pass.json"),
            "--json",
        )
        self.assertEqual(visual_ok.returncode, 0, visual_ok.stdout + visual_ok.stderr)
        visual_ok_payload = json.loads(visual_ok.stdout)
        self.assertEqual(visual_ok_payload["verdict"], "PASS")
        self.assertEqual(visual_ok_payload["visual_coverage"]["status"], "passed")
        self.assertTrue(visual_ok_payload["visual_coverage"]["check_frames_ok"])
        self.assertTrue(visual_ok_payload["visual_coverage"]["visual_inspection_ok"])

        # 3. check_frames passes, but visual inspection finds a layout defect -> FAIL
        visual_fail = self.run_verifier(
            "--spec-map", str(SPEC_MAP),
            "--fixture", str(FIXTURE),
            "--reference-dir", str(REFERENCES),
            "--revision-kind", "final_base",
            "--evaluated-revision", "abc1234",
            "--variant", "correct",
            "--visual-inventory", str(VISUAL_DIR / "frames.json"),
            "--visual-evidence", str(VISUAL_DIR / "evidence.json"),
            "--visual-inspection", str(VISUAL_DIR / "inspection-fail.json"),
            "--json",
        )
        self.assertEqual(visual_fail.returncode, 1, visual_fail.stdout + visual_fail.stderr)
        visual_fail_payload = json.loads(visual_fail.stdout)
        self.assertEqual(visual_fail_payload["verdict"], "FAIL")
        self.assertEqual(visual_fail_payload["visual_coverage"]["status"], "failed")

        # 4. visual inspection recorded on a different revision -> INCONCLUSIVE
        visual_stale = self.run_verifier(
            "--spec-map", str(SPEC_MAP),
            "--fixture", str(FIXTURE),
            "--reference-dir", str(REFERENCES),
            "--revision-kind", "final_base",
            "--evaluated-revision", "ffff000",
            "--variant", "correct",
            "--visual-inventory", str(VISUAL_DIR / "frames.json"),
            "--visual-evidence", str(VISUAL_DIR / "evidence.json"),
            "--visual-inspection", str(VISUAL_DIR / "inspection-pass.json"),
            "--json",
        )
        self.assertEqual(visual_stale.returncode, 2, visual_stale.stdout + visual_stale.stderr)
        visual_stale_payload = json.loads(visual_stale.stdout)
        self.assertEqual(visual_stale_payload["verdict"], "INCONCLUSIVE")
        self.assertIn("ffff000", visual_stale_payload["unlock_condition"])

    def test_identical_references_and_human_readable_output(self):
        with tempfile.TemporaryDirectory() as same_dir:
            root = Path(same_dir)
            (root / "report-a.txt").write_text("identical-payload\n", encoding="utf-8")
            (root / "report-b.txt").write_text("identical-payload\n", encoding="utf-8")
            same = self.run_verifier(
                "--spec-map", str(SPEC_MAP),
                "--fixture", str(FIXTURE),
                "--reference-dir", same_dir,
                "--revision-kind", "candidate",
                "--evaluated-revision", "abc1234",
                "--variant", "correct",
                "--json",
            )
        self.assertEqual(same.returncode, 2, same.stdout + same.stderr)
        self.assertEqual(json.loads(same.stdout)["verdict"], "INCONCLUSIVE")

        plain = self.run_verifier(
            "--spec-map", str(SPEC_MAP),
            "--fixture", str(FIXTURE),
            "--reference-dir", str(REFERENCES),
            "--revision-kind", "final_base",
            "--evaluated-revision", "abc1234",
            "--variant", "correct",
        )
        self.assertEqual(plain.returncode, 0, plain.stdout + plain.stderr)
        self.assertIn("verdict: PASS", plain.stdout)
        self.assertIn("integration: integrated", plain.stdout)
        self.assertIn("production_validated=False", plain.stdout)

    def test_skill_and_docs_document_standalone_interface_and_boundaries(self):
        skill_text = SKILL.read_text(encoding="utf-8")
        self.assertIn("verify_spec_journeys.py", skill_text)
        self.assertIn("PASS+NOTES", skill_text)
        self.assertIn("INCONCLUSIVE", skill_text)
        self.assertIn("check_frames.py", skill_text)
        self.assertIn("production", skill_text.lower())

        docs_text = TEAM_DOCS.read_text(encoding="utf-8")
        self.assertIn("verify-spec", docs_text)
        self.assertIn("verify_spec_journeys.py", docs_text)


if __name__ == "__main__":
    unittest.main()

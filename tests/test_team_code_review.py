import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
CHECK = ROOT / ".agents/skills/team-code-review/scripts/check_review_findings.py"
FIXTURES = ROOT / "tests/fixtures/team-code-review"


class TeamCodeReviewFindingsTest(unittest.TestCase):
    def run_check(self, path):
        return subprocess.run(
            [sys.executable, str(CHECK), str(path)],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )

    def write_review(self, data):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        target = Path(temp.name) / "review.json"
        target.write_text(json.dumps(data), encoding="utf-8")
        return target

    def test_late_response_overwriting_b_is_flagged_as_confirmed_defect(self):
        result = self.run_check(FIXTURES / "async-late-response-overwrites-b.json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("scope: origin/master..HEAD (worktree=included)", result.stdout)
        self.assertIn("async_paths: 1 (defects=1, protected=0)", result.stdout)
        self.assertIn("confirmed_defect=1", result.stdout)
        self.assertIn("coverage_gap=1", result.stdout)

    def test_protected_async_variant_passes_without_false_positive(self):
        result = self.run_check(FIXTURES / "async-protected-variant.json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("async_paths: 1 (defects=0, protected=1)", result.stdout)
        self.assertIn("confirmed_defect=0", result.stdout)

    def test_protected_async_variant_rejects_false_positive_defect(self):
        data = json.loads((FIXTURES / "async-protected-variant.json").read_text(encoding="utf-8"))
        data["findings"].append(
            {
                "id": "f-false-positive",
                "classification": "confirmed_defect",
                "async_path_id": "ab-report-load",
                "summary": "Claimed race despite AbortController and requestId guard",
                "location": "src/reports/viewer.ts:84",
                "condition": "Late response arrives after B",
                "effect": "Overwrites B",
                "base_comparison": "New async code",
            }
        )
        path = self.write_review(data)
        result = self.run_check(path)
        self.assertEqual(result.returncode, 1)
        self.assertIn("false positive", result.stderr)

    def test_async_path_missing_required_operations_or_defect_fields_is_rejected(self):
        data = json.loads((FIXTURES / "async-late-response-overwrites-b.json").read_text(encoding="utf-8"))
        data["async_paths"][0]["operations_checked"] = ["out_of_order"]
        del data["findings"][0]["base_comparison"]
        del data["findings"][0]["condition"]
        path = self.write_review(data)
        result = self.run_check(path)
        self.assertEqual(result.returncode, 1)
        self.assertIn("cancellation", result.stderr)
        self.assertIn("repetition", result.stderr)
        self.assertIn("base_comparison", result.stderr)
        self.assertIn("condition", result.stderr)

    def test_unprotected_async_overwrite_without_confirmed_defect_is_rejected(self):
        data = json.loads((FIXTURES / "async-late-response-overwrites-b.json").read_text(encoding="utf-8"))
        data["findings"] = [f for f in data["findings"] if f["classification"] != "confirmed_defect"]
        path = self.write_review(data)
        result = self.run_check(path)
        self.assertEqual(result.returncode, 1)
        self.assertIn("ab-report-load", result.stderr)
        self.assertIn("confirmed_defect", result.stderr)

    def test_threshold_relaxed_without_decision_requires_confirmed_defect(self):
        result = self.run_check(FIXTURES / "threshold-relaxed-unapproved.json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("threshold_changes: 1 (approved=0, unapproved=1)", result.stdout)
        self.assertIn("confirmed_defect=1", result.stdout)

    def test_threshold_relaxed_without_decision_rejects_approved_classification(self):
        data = json.loads((FIXTURES / "threshold-relaxed-unapproved.json").read_text(encoding="utf-8"))
        data["findings"][0]["classification"] = "approved_change"
        path = self.write_review(data)
        result = self.run_check(path)
        self.assertEqual(result.returncode, 1)
        self.assertIn("tc-latency-budget", result.stderr)
        self.assertIn("confirmed_defect", result.stderr)

    def test_threshold_relaxed_with_approved_decision_passes_as_approved_change(self):
        result = self.run_check(FIXTURES / "threshold-relaxed-approved.json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("threshold_changes: 1 (approved=1, unapproved=0)", result.stdout)
        self.assertIn("approved_change=1", result.stdout)
        self.assertIn("hypothesis=1", result.stdout)
        self.assertIn("confirmed_defect=0", result.stdout)

    def test_threshold_relaxed_with_approved_decision_rejects_false_positive_defect(self):
        data = json.loads((FIXTURES / "threshold-relaxed-approved.json").read_text(encoding="utf-8"))
        data["findings"][0]["classification"] = "confirmed_defect"
        data["findings"][0]["condition"] = "Raised from 100 to 900 ms"
        data["findings"][0]["effect"] = "Allows slower switch"
        data["findings"][0]["base_comparison"] = "Base was 100 ms"
        path = self.write_review(data)
        result = self.run_check(path)
        self.assertEqual(result.returncode, 1)
        self.assertIn("false positive", result.stderr)

    def test_review_boundaries_and_worktree_scope_are_enforced(self):
        data = json.loads((FIXTURES / "async-protected-variant.json").read_text(encoding="utf-8"))
        data["scope"]["worktree_included"] = False
        data["boundaries"]["edited_patch"] = True
        data["boundaries"]["published_comments"] = True
        data["boundaries"]["substituted_verify_pr"] = True
        path = self.write_review(data)
        result = self.run_check(path)
        self.assertEqual(result.returncode, 1)
        self.assertIn("worktree_included", result.stderr)
        self.assertIn("edited_patch", result.stderr)
        self.assertIn("published_comments", result.stderr)
        self.assertIn("substituted_verify_pr", result.stderr)

    def test_dangling_async_or_threshold_references_are_rejected(self):
        data = json.loads((FIXTURES / "async-protected-variant.json").read_text(encoding="utf-8"))
        data["findings"].append(
            {
                "id": "h-dangling",
                "classification": "hypothesis",
                "async_path_id": "missing-async-id",
                "threshold_change_id": "missing-threshold-id",
                "summary": "References nonexistent async and threshold entries",
                "location": "src/reports/viewer.ts:10",
                "condition": "Any",
                "effect": "Any",
                "base_comparison": "Same as base",
            }
        )
        path = self.write_review(data)
        result = self.run_check(path)
        self.assertEqual(result.returncode, 1)
        self.assertIn("missing-async-id", result.stderr)
        self.assertIn("missing-threshold-id", result.stderr)

    def test_contradictory_protected_and_overwrite_async_path_is_rejected(self):
        data = json.loads((FIXTURES / "async-late-response-overwrites-b.json").read_text(encoding="utf-8"))
        data["async_paths"][0]["protected"] = True
        path = self.write_review(data)
        result = self.run_check(path)
        self.assertEqual(result.returncode, 1)
        self.assertIn("contradictory", result.stderr)

    def test_protected_async_path_without_guard_is_rejected(self):
        data = json.loads((FIXTURES / "async-protected-variant.json").read_text(encoding="utf-8"))
        data["async_paths"][0]["guard"] = "   "
        path = self.write_review(data)
        result = self.run_check(path)
        self.assertEqual(result.returncode, 1)
        self.assertIn("guard", result.stderr)

    def test_fixture_and_test_relaxation_kinds_are_validated(self):
        for kind in ("fixture", "test"):
            with self.subTest(kind=kind):
                data = json.loads((FIXTURES / "threshold-relaxed-unapproved.json").read_text(encoding="utf-8"))
                data["threshold_changes"][0]["kind"] = kind
                path = self.write_review(data)
                result = self.run_check(path)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("threshold_changes: 1 (approved=0, unapproved=1)", result.stdout)


if __name__ == "__main__":
    unittest.main()

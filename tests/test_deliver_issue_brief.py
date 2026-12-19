import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
CHECK = ROOT / ".agents/skills/deliver-issue/scripts/check_repro_brief.py"
FIXTURES = ROOT / "tests/fixtures/deliver-issue"


class DeliverIssueReproBriefTest(unittest.TestCase):
    def run_check(self, path):
        return subprocess.run(
            [sys.executable, str(CHECK), str(path)],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )

    def write_brief(self, data):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        target = Path(temp.name) / "brief.json"
        target.write_text(json.dumps(data), encoding="utf-8")
        return target

    def test_ab_selection_vs_download_bug_passes_with_local_comparison(self):
        result = self.run_check(FIXTURES / "bug-ab-selection-vs-download.json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("mode: spec", result.stdout)
        self.assertIn("kind: bug", result.stdout)
        self.assertIn("alternatives compared: 2", result.stdout)
        self.assertIn("analysis: local", result.stdout)

    def test_trivial_bug_skips_alternative_comparison_and_records_history_gap(self):
        result = self.run_check(FIXTURES / "bug-trivial-direct.json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("alternatives compared: skipped", result.stdout)
        self.assertIn("history: gap declared", result.stdout)

    def test_bug_missing_repro_evidence_or_preserved_behavior_is_rejected(self):
        data = json.loads((FIXTURES / "bug-trivial-direct.json").read_text(encoding="utf-8"))
        del data["reproduction"]
        del data["evidence"]
        del data["preserved_behavior"]
        path = self.write_brief(data)
        result = self.run_check(path)
        self.assertEqual(result.returncode, 1)
        self.assertIn("reproduction", result.stderr)
        self.assertIn("evidence", result.stderr)
        self.assertIn("preserved_behavior", result.stderr)

    def test_bug_without_historical_constraint_or_gap_is_rejected(self):
        data = json.loads((FIXTURES / "bug-trivial-direct.json").read_text(encoding="utf-8"))
        del data["history_unknown"]
        del data["history_gap"]
        path = self.write_brief(data)
        result = self.run_check(path)
        self.assertEqual(result.returncode, 1)
        self.assertIn("historical_constraint", result.stderr)

    def test_bug_alternative_missing_comparison_fields_is_rejected(self):
        data = json.loads((FIXTURES / "bug-ab-selection-vs-download.json").read_text(encoding="utf-8"))
        del data["alternatives"][1]["smallest_experiment"]
        del data["alternatives"][1]["reversibility"]
        path = self.write_brief(data)
        result = self.run_check(path)
        self.assertEqual(result.returncode, 1)
        self.assertIn("smallest_experiment", result.stderr)
        self.assertIn("reversibility", result.stderr)

    def test_spec_mode_open_pr_dependency_returns_to_parent_without_stack(self):
        result = self.run_check(FIXTURES / "dep-open-pr-spec.json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("open_pr_dependency: return_to_parent (#101)", result.stdout)
        self.assertIn("missing_contract:", result.stdout)

    def test_spec_mode_rejects_base_change_or_stack_for_open_pr_dependency(self):
        data = json.loads((FIXTURES / "dep-open-pr-spec.json").read_text(encoding="utf-8"))
        data["open_pr_dependency"]["action"] = "propose_stack"
        data["open_pr_dependency"]["base_changed"] = True
        data["open_pr_dependency"]["stack_created"] = True
        path = self.write_brief(data)
        result = self.run_check(path)
        self.assertEqual(result.returncode, 1)
        self.assertIn("return_to_parent", result.stderr)
        self.assertIn("base_changed", result.stderr)
        self.assertIn("stack_created", result.stderr)

    def test_standalone_open_pr_dependency_proposes_stack_and_waits_approval(self):
        result = self.run_check(FIXTURES / "dep-open-pr-standalone.json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("open_pr_dependency: propose_stack (#101)", result.stdout)

    def test_standalone_rejects_stacking_without_explicit_approval(self):
        data = json.loads((FIXTURES / "dep-open-pr-standalone.json").read_text(encoding="utf-8"))
        data["open_pr_dependency"]["base_changed"] = True
        data["open_pr_dependency"]["stack_created"] = True
        data["open_pr_dependency"]["explicit_approval"] = False
        path = self.write_brief(data)
        result = self.run_check(path)
        self.assertEqual(result.returncode, 1)
        self.assertIn("explicit_approval", result.stderr)

    def test_standalone_allows_stacking_with_explicit_approval(self):
        data = json.loads((FIXTURES / "dep-open-pr-standalone.json").read_text(encoding="utf-8"))
        data["open_pr_dependency"]["base_changed"] = True
        data["open_pr_dependency"]["stack_created"] = True
        data["open_pr_dependency"]["explicit_approval"] = True
        path = self.write_brief(data)
        result = self.run_check(path)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()

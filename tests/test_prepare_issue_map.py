import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
CHECK = ROOT / ".agents/skills/prepare-issue/scripts/check_journey_map.py"
FIXTURES = ROOT / "tests/fixtures/prepare-issue"


class PrepareIssueJourneyMapTest(unittest.TestCase):
    def run_check(self, path):
        return subprocess.run(
            [sys.executable, str(CHECK), str(path)],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )

    def write_map(self, data):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        target = Path(temp.name) / "map.json"
        target.write_text(json.dumps(data), encoding="utf-8")
        return target

    def test_complete_ab_spec_fixture_covers_all_observations(self):
        result = self.run_check(FIXTURES / "spec-complete.json")
        self.assertEqual(result.returncode, 0, result.stderr)
        output = result.stdout
        self.assertIn("4/4 criteria covered", output)
        for key in (
            "select-version-a",
            "reopen-preserves-selection",
            "download-identity-a",
            "switch-version-b",
        ):
            self.assertIn(key, output)

    def test_incomplete_ab_spec_fixture_reports_gap_even_with_approved_tickets(self):
        result = self.run_check(FIXTURES / "spec-incomplete.json")
        self.assertEqual(result.returncode, 1)
        self.assertIn("3/4 criteria covered", result.stdout + result.stderr)
        self.assertIn("gap: reopen-preserves-selection", result.stdout + result.stderr)
        self.assertIn("approved remaining tickets do not close gaps", result.stdout + result.stderr)

    def test_standalone_issue_fixture_passes_without_spec(self):
        result = self.run_check(FIXTURES / "standalone-issue.json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("mode: standalone", result.stdout)
        self.assertIn("1/1 criteria covered", result.stdout)

    def test_duplicate_criterion_key_is_rejected(self):
        data = json.loads((FIXTURES / "spec-complete.json").read_text(encoding="utf-8"))
        data["criteria"].append(dict(data["criteria"][0]))
        path = self.write_map(data)
        result = self.run_check(path)
        self.assertEqual(result.returncode, 1)
        self.assertIn("duplicate key: select-version-a", result.stderr)
        self.assertIn("4/5 criteria covered", result.stdout)
        self.assertEqual(result.stdout.count("covered: select-version-a"), 1)

    def test_duplicate_ticket_link_in_criterion_is_rejected(self):
        data = json.loads((FIXTURES / "spec-complete.json").read_text(encoding="utf-8"))
        data["criteria"][0]["tickets"] = ["#101", "#101"]
        path = self.write_map(data)
        result = self.run_check(path)
        self.assertEqual(result.returncode, 1)
        self.assertIn("duplicate ticket: select-version-a/#101", result.stderr)
        self.assertIn("3/4 criteria covered", result.stdout)
        self.assertNotIn("covered: select-version-a", result.stdout)

    def test_missing_required_criterion_fields_are_rejected(self):
        data = json.loads((FIXTURES / "standalone-issue.json").read_text(encoding="utf-8"))
        del data["criteria"][0]["preserved_properties"]
        del data["criteria"][0]["test_interface"]
        path = self.write_map(data)
        result = self.run_check(path)
        self.assertEqual(result.returncode, 1)
        self.assertIn("missing field", result.stderr)
        self.assertIn("preserved_properties", result.stderr)
        self.assertIn("test_interface", result.stderr)
        self.assertIn("0/1 criteria covered", result.stdout)
        self.assertNotIn("covered: standalone-export-csv", result.stdout)

    def test_spec_mode_requires_journey_demo_and_spec_ref(self):
        data = json.loads((FIXTURES / "spec-complete.json").read_text(encoding="utf-8"))
        del data["spec"]
        data["criteria"][0]["journey_demo"] = ""
        path = self.write_map(data)
        result = self.run_check(path)
        self.assertEqual(result.returncode, 1)
        self.assertIn("missing field: spec", result.stderr)
        self.assertIn("journey_demo", result.stderr)

    def test_ambiguous_decision_surfaces_consequence_risk_maintenance_question(self):
        data = json.loads((FIXTURES / "spec-complete.json").read_text(encoding="utf-8"))
        data["questions"] = [
            {
                "decision": "Maximum acceptable download latency for report A",
                "consequence": "Slow downloads could delay report review or force extra retries.",
                "risk": "Inventing a threshold may reject valid environments or miss real regressions.",
                "maintenance": "Threshold must be maintained in fixtures and updated if storage changes.",
            }
        ]
        path = self.write_map(data)
        result = self.run_check(path)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("pending questions: 1", result.stdout)
        self.assertIn("consequence:", result.stdout)
        self.assertIn("risk:", result.stdout)
        self.assertIn("maintenance:", result.stdout)

    def test_question_missing_tradeoff_fields_is_rejected(self):
        data = json.loads((FIXTURES / "spec-complete.json").read_text(encoding="utf-8"))
        data["questions"] = [
            {
                "decision": "Maximum acceptable download latency for report A",
                "consequence": "Slow downloads could delay review.",
            }
        ]
        path = self.write_map(data)
        result = self.run_check(path)
        self.assertEqual(result.returncode, 1)
        self.assertIn("invalid question 1", result.stderr)
        self.assertIn("risk", result.stderr)
        self.assertIn("maintenance", result.stderr)

    def test_empty_criteria_cannot_pass(self):
        path = self.write_map({"mode": "standalone", "issue": "#42", "criteria": []})
        result = self.run_check(path)
        self.assertEqual(result.returncode, 1)
        self.assertIn("empty", result.stderr)


if __name__ == "__main__":
    unittest.main()

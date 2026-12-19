import copy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
ROUTER = ROOT / ".agents/skills/deliver-spec/scripts/route_learnings.py"
FIXTURES = ROOT / "tests/fixtures/deliver-spec/learning"
SKILL_MD = ROOT / ".agents/skills/deliver-spec/SKILL.md"
DOCS_MD = ROOT / "docs/agents/team-skills.md"

VALID_MECHANISMS = (
    "api",
    "type",
    "lint",
    "test",
    "verifier",
    "written_rule",
    "human_decision",
)
VALID_DESTINATIONS = (
    "project_rule",
    "reusable_skill",
    "structural_proposal",
    "human_decision",
)


def snapshot_tree(root_dir):
    snapshot = {}
    for path in sorted(root_dir.rglob("*")):
        rel = path.relative_to(root_dir).as_posix()
        if path.is_dir():
            snapshot[rel] = ("dir", None)
        else:
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            snapshot[rel] = ("file", digest)
    return snapshot


class DeliverSpecLearningRoutingTest(unittest.TestCase):
    def run_router(self, path, as_json=True, cwd=None):
        cmd = [sys.executable, str(ROUTER), str(path)]
        if as_json:
            cmd.append("--json")
        return subprocess.run(
            cmd,
            cwd=cwd or ROOT,
            capture_output=True,
            text=True,
        )

    def write_case(self, data, directory=None):
        if directory is None:
            temp = tempfile.TemporaryDirectory()
            self.addCleanup(temp.cleanup)
            target = Path(temp.name) / "learning_input.json"
        else:
            target = Path(directory) / "learning_input.json"
        target.write_text(json.dumps(data), encoding="utf-8")
        return target

    def load_fixture(self, name):
        return json.loads((FIXTURES / name).read_text(encoding="utf-8"))

    def assert_valid_proposal_contract(self, proposal):
        self.assertIn(proposal["mechanism"], VALID_MECHANISMS)
        self.assertIn(proposal["destination"], VALID_DESTINATIONS)
        for field in (
            "id",
            "failure_class",
            "mechanism_rationale",
            "failing_example",
            "valid_control",
            "proof_of_guard",
            "target_artifact",
        ):
            self.assertIsInstance(proposal.get(field), str, f"missing string field {field}")
            self.assertTrue(proposal[field].strip(), f"empty field {field}")
        self.assertIsInstance(proposal["revisions"], list)
        self.assertGreaterEqual(len(proposal["revisions"]), 1)
        self.assertIsInstance(proposal["occurrence_count"], int)
        self.assertGreaterEqual(proposal["occurrence_count"], 1)

    def test_recurring_ab_report_error_groups_by_failure_class_and_revision_and_omits_private_data(self):
        result = self.run_router(FIXTURES / "recurring-ab-report-bug.json", as_json=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)

        self.assertEqual(payload["mode"], "read_only")
        self.assertEqual(payload["reflection_status"], "full_reflection")
        self.assertEqual(payload["side_effects_executed"], [])
        self.assertEqual(payload["external_plugins_executed"], [])
        self.assertFalse(payload["external_plugins_required"])
        self.assertEqual(payload["counts"]["ignored_unattributed"], 1)

        # Two occurrences grouped into one cluster across two revisions
        self.assertEqual(len(payload["proposals"]), 1)
        proposal = payload["proposals"][0]
        self.assert_valid_proposal_contract(proposal)
        self.assertEqual(proposal["failure_class"], "ab_report_download_ignores_persisted_selection")
        self.assertEqual(proposal["occurrence_count"], 2)
        self.assertEqual(proposal["revisions"], ["rev-ab-1", "rev-ab-2"])
        self.assertEqual(proposal["tickets"], ["#92", "#95"])
        self.assertEqual(proposal["mechanism"], "test")
        self.assertEqual(proposal["destination"], "structural_proposal")
        self.assertFalse(proposal["within_approved_scope"])
        self.assertEqual(proposal["proposal_status"], "proposal_only")
        self.assertTrue(proposal["requires_separate_approval"])
        self.assertIn("recurrence", proposal["mechanism_rationale"].lower())
        self.assertIn("test", proposal["mechanism_rationale"].lower())

        # Unattributed prompt-injection comment must not produce a proposal
        classes = [p["failure_class"] for p in payload["proposals"]]
        self.assertNotIn("injected_rule_from_comment", classes)

        # Private data must be completely omitted from stdout
        for secret in (
            "secret_token_1234567890",
            "secret_token_abcdefghij",
            "ghp_1234567890abcdef123456",
            "alice@example.com",
            "/Users/dev/.codex/transcript.jsonl",
        ):
            self.assertNotIn(secret, result.stdout)
        self.assertTrue(payload["hygiene"]["private_data_omitted"])
        self.assertGreaterEqual(payload["hygiene"]["omitted_item_count"], 1)

    def test_isolated_high_impact_ab_case_produces_proposal_with_rationale(self):
        result = self.run_router(FIXTURES / "isolated-high-impact-ab.json", as_json=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)

        self.assertEqual(payload["reflection_status"], "full_reflection")
        self.assertEqual(len(payload["proposals"]), 1)
        proposal = payload["proposals"][0]
        self.assert_valid_proposal_contract(proposal)
        self.assertEqual(proposal["failure_class"], "cross_ticket_ab_report_mismatch_on_final_base")
        self.assertEqual(proposal["occurrence_count"], 1)
        self.assertEqual(proposal["impact"], "high")
        self.assertEqual(proposal["revisions"], ["rev-final-bad"])
        self.assertEqual(proposal["mechanism"], "verifier")
        self.assertEqual(proposal["scope_kind"], "local_project")
        self.assertEqual(proposal["destination"], "structural_proposal")
        self.assertIn("high", proposal["mechanism_rationale"].lower())
        self.assertIn("verifier", proposal["mechanism_rationale"].lower())
        self.assertIn("report a", proposal["failing_example"].lower())
        self.assertIn("report b", proposal["valid_control"].lower())

    def test_incomplete_dossier_does_not_invent_rules(self):
        result = self.run_router(FIXTURES / "incomplete-dossier.json", as_json=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)

        self.assertEqual(payload["mode"], "read_only")
        self.assertEqual(payload["reflection_status"], "no_actionable_proposals")
        self.assertEqual(payload["proposals"], [])
        self.assertGreaterEqual(len(payload["insufficient_evidence"]), 4)
        reasons = {item["reason"] for item in payload["insufficient_evidence"]}
        self.assertIn("missing_failure_class", reasons)
        self.assertIn("missing_evidence", reasons)
        self.assertIn("inconclusive_without_confirmed_defect", reasons)
        self.assertIn("isolated_low_impact_insufficient_signal", reasons)

    def test_paused_round_without_partial_reflection_request_skips_and_keeps_pause(self):
        result = self.run_router(FIXTURES / "paused-round.json", as_json=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)

        self.assertEqual(payload["mode"], "read_only")
        self.assertEqual(payload["reflection_status"], "skipped_paused_round")
        self.assertTrue(payload["pause_remains_in_effect"])
        self.assertFalse(payload["authorization"]["partial_reflection_requested"])
        self.assertFalse(payload["authorization"]["apply_proposals_authorized"])
        self.assertEqual(payload["proposals"], [])
        self.assertEqual(payload["side_effects_executed"], [])

    def test_paused_round_with_partial_reflection_requested_reflects_without_lifting_pause_or_authorizing_apply(self):
        data = self.load_fixture("paused-round.json")
        data["invocation"]["partial_reflection_requested"] = True
        data["invocation"]["apply_proposals_authorized"] = False
        path = self.write_case(data)

        result = self.run_router(path, as_json=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)

        self.assertEqual(payload["reflection_status"], "partial_reflection")
        self.assertTrue(payload["partial_run"])
        self.assertTrue(payload["pause_remains_in_effect"])
        self.assertTrue(payload["authorization"]["partial_reflection_requested"])
        self.assertFalse(payload["authorization"]["apply_proposals_authorized"])
        self.assertEqual(payload["application_gate"], "approval_required")
        self.assertEqual(len(payload["proposals"]), 2)
        for proposal in payload["proposals"]:
            self.assert_valid_proposal_contract(proposal)
            self.assertNotEqual(proposal["proposal_status"], "eligible_for_apply")

    def test_all_seven_mechanisms_and_scope_separation_keep_structural_changes_as_proposals(self):
        result = self.run_router(FIXTURES / "all-mechanisms-and-scopes.json", as_json=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)

        self.assertEqual(payload["application_gate"], "authorized_for_in_scope_proposals_only")
        self.assertEqual(payload["side_effects_executed"], [])

        by_class = {p["failure_class"]: p for p in payload["proposals"]}
        observed_mechanisms = {p["mechanism"] for p in payload["proposals"]}
        self.assertEqual(observed_mechanisms, set(VALID_MECHANISMS))

        for proposal in payload["proposals"]:
            self.assert_valid_proposal_contract(proposal)

        # Structural mechanisms remain proposal_only even when apply_proposals_authorized is true
        for fc, expected_mech in (
            ("implicit_latest_report_default_in_download_api", "api"),
            ("untyped_report_version_identifier", "type"),
            ("unquoted_shell_body_in_gh_cli", "lint"),
            ("ab_report_reload_regression", "test"),
            ("cross_ticket_integration_drift", "verifier"),
        ):
            p = by_class[fc]
            self.assertEqual(p["mechanism"], expected_mech)
            self.assertEqual(p["destination"], "structural_proposal")
            self.assertFalse(p["within_approved_scope"])
            self.assertEqual(p["proposal_status"], "proposal_only")
            self.assertTrue(p["requires_separate_approval"])

        # Local project rule vs reusable skill rule separation
        local_rule = by_class["missing_local_test_entrypoint_convention"]
        self.assertEqual(local_rule["mechanism"], "written_rule")
        self.assertEqual(local_rule["destination"], "project_rule")
        self.assertEqual(local_rule["scope_kind"], "local_project")
        self.assertTrue(local_rule["within_approved_scope"])
        self.assertEqual(local_rule["proposal_status"], "eligible_for_apply")

        skill_rule = by_class["missing_reusable_handoff_checklist_step"]
        self.assertEqual(skill_rule["mechanism"], "written_rule")
        self.assertEqual(skill_rule["destination"], "reusable_skill")
        self.assertEqual(skill_rule["scope_kind"], "reusable_skill")
        self.assertTrue(skill_rule["within_approved_scope"])
        self.assertEqual(skill_rule["proposal_status"], "eligible_for_apply")

        # Human decision always remains proposal_only
        human = by_class["ambiguous_retention_policy_for_superseded_reports"]
        self.assertEqual(human["mechanism"], "human_decision")
        self.assertEqual(human["destination"], "human_decision")
        self.assertFalse(human["within_approved_scope"])
        self.assertEqual(human["proposal_status"], "proposal_only")
        self.assertTrue(human["requires_separate_approval"])

    def test_proposals_are_identical_with_or_without_external_plugins_installed(self):
        base_data = self.load_fixture("recurring-ab-report-bug.json")
        without_plugins = copy.deepcopy(base_data)
        without_plugins["environment"] = {"installed_plugins": []}

        with_plugins = copy.deepcopy(base_data)
        with_plugins["environment"] = {
            "installed_plugins": ["pstack", "correct", "reflect", "brainmaxxing"]
        }

        res_without = self.run_router(self.write_case(without_plugins), as_json=True)
        res_with = self.run_router(self.write_case(with_plugins), as_json=True)
        self.assertEqual(res_without.returncode, 0, res_without.stderr)
        self.assertEqual(res_with.returncode, 0, res_with.stderr)

        payload_without = json.loads(res_without.stdout)
        payload_with = json.loads(res_with.stdout)

        self.assertEqual(payload_without["proposals"], payload_with["proposals"])
        self.assertEqual(payload_without["insufficient_evidence"], payload_with["insufficient_evidence"])
        self.assertEqual(payload_without["reflection_status"], payload_with["reflection_status"])
        self.assertEqual(payload_without["application_gate"], payload_with["application_gate"])
        self.assertEqual(payload_with["external_plugins_executed"], [])
        self.assertFalse(payload_with["external_plugins_required"])

    def test_zero_writes_in_analysis_mode_including_brain_agents_and_git(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        workspace = Path(temp.name)
        (workspace / "brain").mkdir()
        (workspace / "brain" / "notes.md").write_text("# Existing vault\n", encoding="utf-8")
        (workspace / "AGENTS.md").write_text("# Existing rules\n", encoding="utf-8")
        (workspace / ".agents" / "skills" / "deliver-spec").mkdir(parents=True)
        (workspace / ".agents" / "skills" / "deliver-spec" / "SKILL.md").write_text("# Skill\n", encoding="utf-8")

        data = self.load_fixture("all-mechanisms-and-scopes.json")
        data["invocation"]["apply_proposals_authorized"] = True
        input_path = self.write_case(data, directory=workspace)

        before = snapshot_tree(workspace)
        result = self.run_router(input_path, as_json=True, cwd=workspace)
        after = snapshot_tree(workspace)

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(before, after, "route_learnings.py must never create, edit, or delete files")
        payload = json.loads(result.stdout)
        self.assertEqual(payload["side_effects_executed"], [])
        self.assertIn("edit_brain", payload["prohibited_actions"])
        self.assertIn("run_correct_plugin", payload["prohibited_actions"])
        self.assertIn("modify_code", payload["prohibited_actions"])
        self.assertIn("create_commit", payload["prohibited_actions"])
        self.assertIn("open_pr", payload["prohibited_actions"])

    def test_human_readable_summary_mode_succeeds(self):
        result = self.run_router(FIXTURES / "recurring-ab-report-bug.json", as_json=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("mode: read_only", result.stdout)
        self.assertIn("ab_report_download_ignores_persisted_selection", result.stdout)
        self.assertIn("mechanism=test", result.stdout)

    def test_duplicate_dossier_checkpoint_does_not_inflate_recurrence(self):
        data = {
            "spec": "#88",
            "run_state": "completed",
            "orchestration_identities": ["deliver-spec-bot"],
            "entries": [
                {
                    "id": "dup-1",
                    "author": "deliver-spec-bot",
                    "spec": "#88",
                    "ticket": "#93",
                    "revision": "rev-1",
                    "stage": "delivery_review",
                    "verdict": "PASS+NOTES",
                    "failure_class": "minor_style_note",
                    "impact": "low",
                    "evidence": "Repeated checkpoint of the same single nit",
                },
                {
                    "id": "dup-2",
                    "author": "deliver-spec-bot",
                    "spec": "#88",
                    "ticket": "#93",
                    "revision": "rev-1",
                    "stage": "delivery_review",
                    "verdict": "PASS+NOTES",
                    "failure_class": "minor_style_note",
                    "impact": "low",
                    "evidence": "Repeated checkpoint of the same single nit",
                },
            ],
        }
        result = self.run_router(self.write_case(data), as_json=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["counts"]["deduplicated"], 1)
        self.assertEqual(payload["proposals"], [])
        self.assertEqual(payload["insufficient_evidence"][0]["reason"], "isolated_low_impact_insufficient_signal")

    def test_private_only_evidence_is_omitted_and_does_not_invent_rule(self):
        data = {
            "spec": "#88",
            "run_state": "completed",
            "orchestration_identities": ["deliver-spec-bot"],
            "entries": [
                {
                    "id": "priv-only",
                    "author": "deliver-spec-bot",
                    "spec": "#88",
                    "ticket": "#93",
                    "revision": "rev-priv",
                    "stage": "verification",
                    "verdict": "FAIL",
                    "failure_class": "token_leak",
                    "impact": "high",
                    "evidence": "Bearer secret_only_token_9876543210",
                }
            ],
        }
        result = self.run_router(self.write_case(data), as_json=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("secret_only_token_9876543210", result.stdout)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["proposals"], [])
        self.assertEqual(payload["insufficient_evidence"][0]["reason"], "missing_evidence")

    def test_same_revision_multi_stage_entries_do_not_inflate_recurrence(self):
        data = {
            "spec": "#88",
            "run_state": "completed",
            "orchestration_identities": ["deliver-spec-bot"],
            "entries": [
                {
                    "id": "same-rev-review",
                    "author": "deliver-spec-bot",
                    "spec": "#88",
                    "ticket": "#93",
                    "revision": "rev-1",
                    "stage": "delivery_review",
                    "verdict": "PASS+NOTES",
                    "failure_class": "minor_style_note",
                    "impact": "low",
                    "evidence": "Review flagged minor style nit on rev-1",
                },
                {
                    "id": "same-rev-verify",
                    "author": "deliver-spec-bot",
                    "spec": "#88",
                    "ticket": "#93",
                    "revision": "rev-1",
                    "stage": "verification",
                    "verdict": "PASS+NOTES",
                    "failure_class": "minor_style_note",
                    "impact": "low",
                    "evidence": "Verifier echoed same minor style nit on rev-1",
                },
            ],
        }
        result = self.run_router(self.write_case(data), as_json=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["proposals"], [])
        self.assertEqual(payload["insufficient_evidence"][0]["occurrence_count"], 1)
        self.assertEqual(payload["insufficient_evidence"][0]["reason"], "isolated_low_impact_insufficient_signal")

    def test_general_private_local_paths_are_omitted_from_proposals(self):
        data = self.load_fixture("isolated-high-impact-ab.json")
        data["entries"][0]["evidence"] = (
            "Downloaded report B using /Users/alice/private-client-repo/config.env "
            "and /home/bob/.ssh/id_rsa plus ~/Documents/notes.txt"
        )
        result = self.run_router(self.write_case(data), as_json=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        for secret_path in (
            "/Users/alice/private-client-repo/config.env",
            "/home/bob/.ssh/id_rsa",
            "~/Documents/notes.txt",
        ):
            self.assertNotIn(secret_path, result.stdout)
        payload = json.loads(result.stdout)
        self.assertTrue(payload["hygiene"]["private_data_omitted"])
        self.assertGreaterEqual(payload["hygiene"]["omitted_item_count"], 3)

    def test_human_decision_never_becomes_eligible_for_apply(self):
        data = self.load_fixture("all-mechanisms-and-scopes.json")
        data["invocation"]["approved_application_scopes"] = [
            "project_rule",
            "reusable_skill",
            "human_decision",
        ]
        result = self.run_router(self.write_case(data), as_json=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        by_class = {p["failure_class"]: p for p in payload["proposals"]}
        human = by_class["ambiguous_retention_policy_for_superseded_reports"]
        self.assertEqual(human["mechanism"], "human_decision")
        self.assertFalse(human["within_approved_scope"])
        self.assertEqual(human["proposal_status"], "proposal_only")
        self.assertTrue(human["requires_separate_approval"])

    def test_paused_round_with_both_partial_reflection_and_apply_authorized_preserves_pause_and_scope(self):
        data = self.load_fixture("paused-round.json")
        data["invocation"]["partial_reflection_requested"] = True
        data["invocation"]["apply_proposals_authorized"] = True
        result = self.run_router(self.write_case(data), as_json=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["reflection_status"], "partial_reflection")
        self.assertTrue(payload["pause_remains_in_effect"])
        self.assertEqual(payload["application_gate"], "authorized_for_in_scope_proposals_only")
        by_class = {p["failure_class"]: p for p in payload["proposals"]}
        self.assertEqual(by_class["missing_scope_boundary_in_handoff"]["proposal_status"], "eligible_for_apply")
        self.assertEqual(by_class["ab_report_download_ignores_persisted_selection"]["proposal_status"], "proposal_only")

    def test_fallback_mechanism_selection_and_requires_human_policy(self):
        data = {
            "spec": "#88",
            "run_state": "completed",
            "orchestration_identities": ["deliver-spec-bot"],
            "entries": [
                {
                    "id": "fb-spec",
                    "author": "deliver-spec-bot",
                    "spec": "#88",
                    "ticket": "#96",
                    "revision": "r1",
                    "stage": "spec_verification",
                    "verdict": "FAIL",
                    "failure_class": "fc_spec_verify",
                    "impact": "high",
                    "evidence": "Integrated final_base failed",
                },
                {
                    "id": "fb-ver",
                    "author": "deliver-spec-bot",
                    "spec": "#88",
                    "ticket": "#92",
                    "revision": "r2",
                    "stage": "verification",
                    "verdict": "FAIL",
                    "failure_class": "fc_verify",
                    "impact": "high",
                    "evidence": "Per-PR verification failed",
                },
                {
                    "id": "fb-pause",
                    "author": "deliver-spec-bot",
                    "spec": "#88",
                    "ticket": "#96",
                    "revision": "r3",
                    "stage": "pause",
                    "verdict": "FAIL",
                    "failure_class": "fc_pause",
                    "impact": "high",
                    "evidence": "Paused on unresolved product policy",
                },
                {
                    "id": "fb-rule",
                    "author": "deliver-spec-bot",
                    "spec": "#88",
                    "ticket": "#93",
                    "revision": "r4",
                    "stage": "delivery_review",
                    "verdict": "PASS+NOTES",
                    "failure_class": "fc_rule",
                    "impact": "high",
                    "evidence": "Review flagged missing convention",
                },
                {
                    "id": "fb-policy",
                    "author": "deliver-spec-bot",
                    "spec": "#88",
                    "ticket": "#96",
                    "revision": "r5",
                    "stage": "verification",
                    "verdict": "FAIL",
                    "failure_class": "fc_policy",
                    "impact": "high",
                    "preventable_by": ["test"],
                    "requires_human_policy": True,
                    "evidence": "Ambiguous product policy blocks automated test definition",
                },
            ],
        }
        result = self.run_router(self.write_case(data), as_json=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        by_class = {p["failure_class"]: p["mechanism"] for p in payload["proposals"]}
        self.assertEqual(by_class["fc_spec_verify"], "verifier")
        self.assertEqual(by_class["fc_verify"], "test")
        self.assertEqual(by_class["fc_pause"], "human_decision")
        self.assertEqual(by_class["fc_rule"], "written_rule")
        self.assertEqual(by_class["fc_policy"], "human_decision")

    def test_invalid_inputs_return_nonzero_with_errors(self):
        invalid_cases = [
            {"run_state": "completed", "entries": []},
            {"spec": "#88", "run_state": "running", "entries": []},
            {
                "spec": "#88",
                "run_state": "completed",
                "invocation": {"partial_reflection_requested": "yes"},
                "entries": [],
            },
        ]
        for case in invalid_cases:
            result = self.run_router(self.write_case(case), as_json=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertTrue(result.stderr.strip())

    def test_skill_and_docs_document_executable_learning_routing(self):
        skill_text = SKILL_MD.read_text(encoding="utf-8")
        docs_text = DOCS_MD.read_text(encoding="utf-8")

        self.assertIn("route_learnings.py", skill_text)
        for token in ("api", "type", "lint", "test", "verifier", "written_rule", "human_decision"):
            self.assertIn(token, skill_text)
        self.assertIn("route_learnings.py", docs_text)


if __name__ == "__main__":
    unittest.main()

import copy
import json
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
PLANNER = ROOT / ".agents/skills/deliver-spec/scripts/plan_next_action.py"
VERIFY_SPEC = ROOT / ".agents/skills/verify-spec/scripts/verify_spec_journeys.py"
SPEC_MAP = ROOT / "tests/fixtures/prepare-issue/spec-complete.json"
FIXTURES = ROOT / "tests/fixtures/deliver-spec/transversal"


class DeliverSpecTransversalAcceptanceTest(unittest.TestCase):
    def run_planner(self, path, as_json=True):
        cmd = [sys.executable, str(PLANNER), str(path)]
        if as_json:
            cmd.append("--json")
        return subprocess.run(
            cmd,
            cwd=ROOT,
            capture_output=True,
            text=True,
        )

    def write_snapshot(self, data):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        target = Path(temp.name) / "snapshot.json"
        target.write_text(json.dumps(data), encoding="utf-8")
        return target

    def load_fixture(self, name):
        return json.loads((FIXTURES / name).read_text(encoding="utf-8"))

    def candidate_snapshot(self, verdict):
        snap = self.load_fixture("candidate-ab-journey.json")
        ticket = snap["tickets"][1]
        journey = snap["transversal_acceptance"]["journeys"][0]
        ticket["comments"].append({
            "id": "candidate-result",
            "author": snap["orchestrator_identity"],
            "spec": snap["spec"],
            "ticket": ticket["id"],
            "pr": ticket["linked_prs"][0]["id"],
            "kind": "spec_verification",
            "revision_kind": "candidate",
            "evaluated_revision": ticket["linked_prs"][0]["head"],
            "base_head": snap["local_state"]["base_head"],
            "journeys": [journey["id"]],
            "criteria_verified": journey["criteria"],
            "verdict": verdict,
            "verifier_isolated": True,
        })
        return snap

    def local_candidate(self):
        snap = self.load_fixture("candidate-ab-journey.json")
        snap["tickets"][1]["candidate_impact"] = {
            "kind": "local", "reason": "Change report selector",
            "independent": {"audit": "Audit reader uses separate storage"},
        }
        journeys = snap["transversal_acceptance"]["journeys"]
        journeys[0]["criteria"] = [row["key"] for row in json.loads(SPEC_MAP.read_text())["criteria"]]
        journeys.append({"id": "audit", "criteria": ["audit-log-records-download"],
                         "completing_ticket": "#89"})
        return snap

    def test_candidate_criteria_must_be_linked_to_their_journey(self):
        snap = self.local_candidate()
        ticket = snap["tickets"][1]
        ticket["candidate_impact"]["kind"] = "shared"
        report = self.candidate_snapshot("PASS")["tickets"][1]["comments"][-1]
        required = snap["transversal_acceptance"]["journeys"][0]["criteria"]
        report["criteria_verified"] = required[:1]
        ticket["comments"].append(report)

        def plan():
            return json.loads(self.run_planner(self.write_snapshot(snap)).stdout)

        with self.subTest("partial"):
            partial = plan()
            self.assertEqual(partial["action"], "verify_spec_candidate")
            self.assertEqual(set(partial["journeys"]), {"J-AB-REPORT", "audit"})
            self.assertEqual(partial["candidate_scope"]["J-AB-REPORT"]["status"], "included")

        audit = dict(report, id="audit-pass", journeys=["audit"],
                     criteria_verified=["audit-log-records-download"] + required[1:])
        ticket["comments"].append(audit)
        with self.subTest("misattributed"):
            self.assertEqual(plan()["reason"], "candidate_spec_criteria_incomplete")
        report["criteria_verified"] = required
        audit["criteria_verified"] = ["audit-log-records-download"]
        self.assertEqual(plan()["action"], "merge_pr")
        ticket["comments"].remove(audit)
        complete = plan()
        self.assertEqual(complete["journeys"], ["audit"])
        self.assertEqual(complete["candidate_scope"]["J-AB-REPORT"]["status"], "covered")

    def test_reclassification_cannot_hide_current_candidate_failure(self):
        snap = self.local_candidate()
        ticket = snap["tickets"][1]
        passed = self.candidate_snapshot("PASS")["tickets"][1]["comments"][-1]
        passed["criteria_verified"] = snap["transversal_acceptance"]["journeys"][0]["criteria"]
        failure = dict(passed, id="audit-failure", journeys=["audit"], verdict="FAIL",
                       criteria_verified=["audit-log-records-download"], attributable_to_open_pr=True)
        ticket["comments"].extend([passed, failure])
        for exercisable in (True, False):
            for journey in snap["transversal_acceptance"]["journeys"]:
                journey["candidate_exercisable"] = exercisable
            result = json.loads(self.run_planner(self.write_snapshot(snap)).stdout)
            self.assertEqual(result["action"], "correct_pr")
        failure["base_head"] = "obsolete"
        self.assertEqual(json.loads(self.run_planner(self.write_snapshot(snap)).stdout)["action"], "merge_pr")

    def test_candidate_impact_and_deferral(self):
        snap = self.local_candidate()
        def plan():
            return json.loads(self.run_planner(self.write_snapshot(snap)).stdout)

        local = plan()
        self.assertEqual(local["journeys"], ["J-AB-REPORT"])
        self.assertIn("selector", local["candidate_scope"]["J-AB-REPORT"]["reason"])
        self.assertIn("storage", local["candidate_scope"]["audit"]["reason"])
        for kind in ("shared", "unknown", None):
            snap["tickets"][1]["candidate_impact"]["kind"] = kind
            self.assertCountEqual(plan()["journeys"], ["J-AB-REPORT", "audit"])
        for journey in snap["transversal_acceptance"]["journeys"]:
            journey["candidate_exercisable"] = False
        deferred = plan()
        self.assertEqual(deferred["action"], "merge_pr")
        self.assertEqual(deferred["acceptance_status"], "pending")
        self.assertEqual(deferred["candidate_scope"]["audit"]["status"], "deferred")

    # --- AC1: Pre-integration candidate PR transversal verification ---

    def test_ac1_dispatches_candidate_verify_spec_for_completing_pr(self):
        result = self.run_planner(FIXTURES / "candidate-ab-journey.json", as_json=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        out = json.loads(result.stdout)
        self.assertEqual(out["action"], "verify_spec_candidate")
        self.assertEqual(out["ticket"], "#94")
        self.assertEqual(out["pr"], "#105")
        self.assertEqual(out["head"], "b1")
        self.assertEqual(out["journeys"], ["J-AB-REPORT"])
        self.assertEqual(out["attempts_used"], 0)
        self.assertEqual(out["reflection_action"], "none")

    def test_ac1_candidate_fail_attributable_uses_existing_two_attempt_budget(self):
        snap = self.load_fixture("candidate-ab-journey.json")
        snap["tickets"][1]["comments"].append(
            {
                "id": "c-cand-fail-1",
                "author": "deliver-spec-bot",
                "spec": "#88",
                "ticket": "#94",
                "pr": "#105",
                "kind": "spec_verification",
                "revision_kind": "candidate",
                "evaluated_revision": "b1",
                "base_head": "base1",
                "journeys": ["J-AB-REPORT"],
                "criteria_verified": ["AC-AB-SELECT-A", "AC-AB-DOWNLOAD-A", "AC-AB-SWITCH-B"],
                "omitted_criteria": [],
                "verdict": "FAIL",
                "verifier_isolated": True,
                "attributable_to_open_pr": True,
                "reproduction": "Select A, reload, download -> delivered B on #105@b1",
                "evidence": "Candidate A/B journey failed on #105@b1",
            }
        )
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "correct_pr")
        self.assertEqual(out["reason"], "candidate_spec_verification_failed")
        self.assertEqual(out["ticket"], "#94")
        self.assertEqual(out["pr"], "#105")
        self.assertEqual(out["head"], "b1")
        self.assertEqual(out["attempts_used"], 0)
        self.assertEqual(out["next_attempt"], 1)

        # When 2 attempts are already exhausted, candidate FAIL pauses instead of a 3rd attempt.
        snap["tickets"][1]["comments"].extend(
            [
                {
                    "id": "c-res-1",
                    "author": "deliver-spec-bot",
                    "spec": "#88",
                    "ticket": "#94",
                    "pr": "#105",
                    "kind": "correction_reservation",
                    "attempt": 1,
                    "input_head": "b0",
                },
                {
                    "id": "c-out-1",
                    "author": "deliver-spec-bot",
                    "spec": "#88",
                    "ticket": "#94",
                    "pr": "#105",
                    "kind": "correction_outcome",
                    "attempt": 1,
                    "disposition": "success",
                    "resulting_head": "b0b",
                },
                {
                    "id": "c-res-2",
                    "author": "deliver-spec-bot",
                    "spec": "#88",
                    "ticket": "#94",
                    "pr": "#105",
                    "kind": "correction_reservation",
                    "attempt": 2,
                    "input_head": "b0b",
                },
                {
                    "id": "c-out-2",
                    "author": "deliver-spec-bot",
                    "spec": "#88",
                    "ticket": "#94",
                    "pr": "#105",
                    "kind": "correction_outcome",
                    "attempt": 2,
                    "disposition": "success",
                    "resulting_head": "b1",
                },
            ]
        )
        res2 = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res2.returncode, 0, res2.stderr)
        out2 = json.loads(res2.stdout)
        self.assertEqual(out2["action"], "pause")
        self.assertEqual(out2["reason"], "correction_attempts_exhausted")
        self.assertEqual(out2["pause_target"], "pr")
        self.assertEqual(out2["attempts_used"], 2)
        self.assertIsNone(out2["next_attempt"])

    def test_ac1_candidate_inconclusive_pauses_without_spending_attempt(self):
        snap = self.load_fixture("candidate-ab-journey.json")
        snap["tickets"][1]["comments"].append(
            {
                "id": "c-cand-inc-1",
                "author": "deliver-spec-bot",
                "spec": "#88",
                "ticket": "#94",
                "pr": "#105",
                "kind": "spec_verification",
                "revision_kind": "candidate",
                "evaluated_revision": "b1",
                "base_head": "base1",
                "journeys": ["J-AB-REPORT"],
                "criteria_verified": [],
                "omitted_criteria": [],
                "verdict": "INCONCLUSIVE",
                "verifier_isolated": True,
                "evidence": "Missing independent reference artifact for report A",
                "unlock_condition": "Provide distinct reference artifacts A and B and rerun candidate verify-spec.",
            }
        )
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "pause")
        self.assertEqual(out["reason"], "candidate_spec_verification_inconclusive")
        self.assertEqual(out["pause_target"], "pr")
        self.assertEqual(out["attempts_used"], 0)
        self.assertIsNone(out["next_attempt"])
        self.assertIn("reference", out["unlock_condition"].lower())
        self.assertEqual(out["reflection_action"], "none")

    def test_ac1_candidate_pass_and_ci_green_allows_merge(self):
        snap = self.load_fixture("candidate-ab-journey.json")
        snap["tickets"][1]["comments"].append(
            {
                "id": "c-cand-pass-1",
                "author": "deliver-spec-bot",
                "spec": "#88",
                "ticket": "#94",
                "pr": "#105",
                "kind": "spec_verification",
                "revision_kind": "candidate",
                "evaluated_revision": "b1",
                "base_head": "base1",
                "journeys": ["J-AB-REPORT"],
                "criteria_verified": ["AC-AB-SELECT-A", "AC-AB-DOWNLOAD-A", "AC-AB-SWITCH-B"],
                "omitted_criteria": [],
                "verdict": "PASS",
                "verifier_isolated": True,
                "evidence": "Candidate A/B report download passed for both A and B",
            }
        )
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "merge_pr")
        self.assertEqual(out["ticket"], "#94")
        self.assertEqual(out["pr"], "#105")
        self.assertEqual(out["head"], "b1")

    def test_ac1_candidate_not_exercisable_proceeds_to_merge_and_defers_to_final_base(self):
        snap = self.load_fixture("candidate-ab-journey.json")
        snap["transversal_acceptance"]["journeys"][0]["candidate_exercisable"] = False
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "merge_pr")
        self.assertEqual(out["pr"], "#105")

    def test_ac1_base_movement_invalidates_candidate_spec_verification(self):
        snap = self.load_fixture("candidate-ab-journey.json")
        snap["local_state"]["base_head"] = "base2"
        snap["tickets"][1]["comments"].append(
            {
                "id": "c-cand-pass-old-base",
                "author": "deliver-spec-bot",
                "spec": "#88",
                "ticket": "#94",
                "pr": "#105",
                "kind": "spec_verification",
                "revision_kind": "candidate",
                "evaluated_revision": "b1",
                "base_head": "base1",
                "journeys": ["J-AB-REPORT"],
                "criteria_verified": ["AC-AB-SELECT-A", "AC-AB-DOWNLOAD-A", "AC-AB-SWITCH-B"],
                "omitted_criteria": [],
                "verdict": "PASS",
                "verifier_isolated": True,
                "evidence": "Passed against older base1",
            }
        )
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "verify_spec_candidate")
        self.assertEqual(out["reason"], "candidate_spec_evidence_invalidated")
        self.assertEqual(out["attempts_used"], 0)

    # --- AC2: Post-integration final base verification & proportional single-issue flow ---

    def test_ac2_final_base_requires_isolated_verify_spec_before_complete_spec(self):
        snap = self.load_fixture("final-base-ab-failure.json")
        snap["transversal_acceptance"]["parent_comments"] = []
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "verify_spec_final_base")
        self.assertEqual(out["reason"], "final_base_verification_required")
        self.assertIsNone(out["ticket"])
        self.assertIsNone(out["pr"])
        self.assertEqual(out["head"], "base2")
        self.assertEqual(out["integration_status"], "tickets_integrated")
        self.assertEqual(out["acceptance_status"], "pending")
        self.assertEqual(out["reflection_action"], "none")
        self.assertEqual(out["journeys"], ["J-AB-REPORT"])

    def test_final_criteria_must_be_linked_to_their_journey(self):
        snap = self.load_fixture("final-base-ab-failure.json")
        inventory = snap["transversal_acceptance"]
        inventory["journeys"].append({"id": "audit", "criteria": ["log"], "completing_ticket": "#94"})
        report = dict(id="report-pass", author="deliver-spec-bot", spec="#88",
                      kind="spec_verification", revision_kind="final_base", evaluated_revision="base2",
                      journeys=["J-AB-REPORT"], criteria_verified=["AC-AB-SELECT-A"],
                      verdict="PASS", verifier_isolated=True)
        audit = dict(report, id="audit-pass", journeys=["audit"],
                     criteria_verified=["log", "AC-AB-DOWNLOAD-A", "AC-AB-SWITCH-B"])
        inventory["parent_comments"] = [report, audit]
        result = json.loads(self.run_planner(self.write_snapshot(snap)).stdout)
        self.assertEqual(result["reason"], "final_base_criteria_incomplete")
        report["criteria_verified"] = inventory["journeys"][0]["criteria"]
        audit["criteria_verified"] = ["log"]
        self.assertEqual(json.loads(self.run_planner(self.write_snapshot(snap)).stdout)["action"], "complete_spec")

    def test_ac2_final_base_pass_all_criteria_declares_acceptance_and_full_reflection(self):
        snap = self.load_fixture("final-base-ab-failure.json")
        snap["transversal_acceptance"]["parent_comments"] = [
            {
                "id": "c-spec-pass-base2",
                "author": "deliver-spec-bot",
                "spec": "#88",
                "kind": "spec_verification",
                "revision_kind": "final_base",
                "evaluated_revision": "base2",
                "journeys": ["J-AB-REPORT"],
                "criteria_verified": ["AC-AB-SELECT-A", "AC-AB-DOWNLOAD-A", "AC-AB-SWITCH-B"],
                "omitted_criteria": [],
                "verdict": "PASS",
                "blocking_notes": False,
                "verifier_isolated": True,
                "evidence": "Isolated verify-spec passed all A/B criteria on final_base@base2",
            }
        ]
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "complete_spec")
        self.assertEqual(out["head"], "base2")
        self.assertEqual(out["integration_status"], "tickets_integrated")
        self.assertEqual(out["acceptance_status"], "accepted")
        self.assertEqual(out["reflection_action"], "run_full_reflection")

    def test_ac2_final_base_omitted_criterion_blocks_acceptance(self):
        snap = self.load_fixture("final-base-ab-failure.json")
        snap["transversal_acceptance"]["parent_comments"] = [
            {
                "id": "c-spec-partial-base2",
                "author": "deliver-spec-bot",
                "spec": "#88",
                "kind": "spec_verification",
                "revision_kind": "final_base",
                "evaluated_revision": "base2",
                "journeys": ["J-AB-REPORT"],
                "criteria_verified": ["AC-AB-SELECT-A", "AC-AB-DOWNLOAD-A"],
                "omitted_criteria": ["AC-AB-SWITCH-B"],
                "verdict": "PASS",
                "verifier_isolated": True,
                "evidence": "Missing switch-to-B criterion",
            }
        ]
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "pause")
        self.assertEqual(out["reason"], "final_base_criteria_incomplete")
        self.assertEqual(out["pause_target"], "parent_spec")
        self.assertEqual(out["integration_status"], "tickets_integrated")
        self.assertEqual(out["acceptance_status"], "pending")
        self.assertEqual(out["reflection_action"], "none")

    def test_ac2_final_base_missing_verifier_isolation_pauses_on_parent_spec(self):
        snap = self.load_fixture("final-base-ab-failure.json")
        snap["harness"]["verifier_isolation_available"] = False
        snap["transversal_acceptance"]["parent_comments"] = []
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "pause")
        self.assertEqual(out["reason"], "final_base_verifier_isolation_unavailable")
        self.assertEqual(out["pause_target"], "parent_spec")
        self.assertEqual(out["integration_status"], "tickets_integrated")
        self.assertEqual(out["acceptance_status"], "pending")
        self.assertEqual(out["reflection_action"], "none")

    def test_ac2_proportional_single_issue_without_transversal_journeys_completes_directly(self):
        snap = {
            "spec": "#200",
            "target_base": "master",
            "orchestrator_identity": "deliver-spec-bot",
            "harness": {
                "verifier_isolation_available": True,
                "deferred_merge_bound_to_head": True,
            },
            "local_state": {
                "base_synced_to_remote": True,
                "base_head": "single1",
                "pending_cleanup": [],
            },
            "transversal_acceptance": {
                "journeys": [],
                "parent_comments": [],
            },
            "tickets": [
                {
                    "id": "#201",
                    "title": "Single self-contained issue",
                    "state": "closed",
                    "state_reason": "completed",
                    "dependencies": [],
                    "linked_prs": [
                        {
                            "id": "#210",
                            "state": "closed",
                            "base": "master",
                            "head": "s1",
                            "merged": True,
                            "merged_head": "s1",
                            "link_verified": True,
                        }
                    ],
                    "comments": [],
                }
            ],
        }
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "complete_spec")
        self.assertEqual(out["integration_status"], "tickets_integrated")
        self.assertEqual(out["acceptance_status"], "accepted")
        self.assertEqual(out["reflection_action"], "run_full_reflection")

    # --- AC3: Final base failure handling, parent pause, and reflection gating ---

    def test_ac3_final_base_failure_pauses_on_parent_spec_without_reopen_attempt_or_revert(self):
        result = self.run_planner(FIXTURES / "final-base-ab-failure.json", as_json=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        out = json.loads(result.stdout)
        self.assertEqual(out["action"], "pause")
        self.assertEqual(out["reason"], "final_base_verification_failed")
        self.assertEqual(out["pause_target"], "parent_spec")
        self.assertIsNone(out["ticket"])
        self.assertIsNone(out["pr"])
        self.assertEqual(out["head"], "base2")
        self.assertEqual(out["attempts_used"], 0)
        self.assertIsNone(out["next_attempt"])
        self.assertEqual(out["integration_status"], "tickets_integrated")
        self.assertEqual(out["acceptance_status"], "pending")
        self.assertIn("SHA-256 of B", out["reproduction"])
        self.assertTrue(out["unlock_condition"])
        self.assertEqual(
            out["prohibited_actions"],
            ["auto_revert", "consume_closed_pr_attempts", "reopen_prs"],
        )
        # Partial reflection NOT requested -> reflection_action must be none
        self.assertEqual(out["reflection_action"], "none")

    def test_ac3_partial_reflection_only_when_explicitly_requested(self):
        snap = self.load_fixture("final-base-ab-failure.json")
        snap["invocation"]["partial_reflection_requested"] = True
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "pause")
        self.assertEqual(out["pause_target"], "parent_spec")
        self.assertEqual(out["acceptance_status"], "pending")
        self.assertEqual(out["reflection_action"], "run_partial_reflection")

    # --- Restart & base movement scenarios ---

    def test_each_gate_requires_explicit_isolation_on_the_verdict(self):
        candidate = self.candidate_snapshot("PASS")
        final = self.load_fixture("final-base-ab-failure.json")
        final_record = final["transversal_acceptance"]["parent_comments"][0]
        final_record.update(verdict="PASS", evidence="A/B passed on base2")
        del final_record["reproduction"], final_record["next_action"]
        pr_record, candidate_record = candidate["tickets"][1]["comments"]
        for snap, record, expected in (
            (candidate, pr_record, "verify_pr"),
            (candidate, candidate_record, "verify_spec_candidate"),
            (final, final_record, "verify_spec_final_base"),
        ):
            for value in (False, None, 1, "true", "absent"):
                with self.subTest(expected=expected, isolation=value):
                    if value == "absent":
                        del record["verifier_isolated"]
                    else:
                        record["verifier_isolated"] = value
                    res = self.run_planner(self.write_snapshot(snap))
                    self.assertEqual(res.returncode, 0, res.stderr)
                    out = json.loads(res.stdout)
                    self.assertEqual(out["action"], expected)
                    self.assertEqual(out["acceptance_status"], "pending")
                    self.assertIsNone(out["next_attempt"])
            record["verifier_isolated"] = True

    def test_harness_must_confirm_isolation_before_merge_or_acceptance(self):
        candidate = self.candidate_snapshot("PASS")
        final = self.load_fixture("final-base-ab-failure.json")
        final["transversal_acceptance"]["parent_comments"][0]["verdict"] = "PASS"
        for snap, target in ((candidate, "pr"), (final, "parent_spec")):
            for value in (False, None, 1, "true", "absent"):
                with self.subTest(target=target, isolation=value):
                    if value == "absent":
                        del snap["harness"]["verifier_isolation_available"]
                    else:
                        snap["harness"]["verifier_isolation_available"] = value
                    res = self.run_planner(self.write_snapshot(snap))
                    self.assertEqual(res.returncode, 0, res.stderr)
                    out = json.loads(res.stdout)
                    self.assertEqual(out["action"], "pause")
                    self.assertEqual(out["pause_target"], target)
                    self.assertIn("isolation_unavailable", out["reason"])
                    self.assertTrue(out["unlock_condition"])

    def test_restart_before_final_merge_resumes_without_duplicate_delivery(self):
        snap = self.load_fixture("candidate-ab-journey.json")
        # Simulate restart after correction attempt 1 pushed b2: no duplicate deliver_ticket
        snap["tickets"][1]["linked_prs"][0]["head"] = "b2"
        snap["tickets"][1]["linked_prs"][0]["ci"] = {"head": "b2", "status": "green", "checks": ["tests"]}
        snap["tickets"][1]["comments"].extend(
            [
                {
                    "id": "c-res-1",
                    "author": "deliver-spec-bot",
                    "spec": "#88",
                    "ticket": "#94",
                    "pr": "#105",
                    "kind": "correction_reservation",
                    "attempt": 1,
                    "input_head": "b1",
                },
                {
                    "id": "c-out-1",
                    "author": "deliver-spec-bot",
                    "spec": "#88",
                    "ticket": "#94",
                    "pr": "#105",
                    "kind": "correction_outcome",
                    "attempt": 1,
                    "disposition": "success",
                    "resulting_head": "b2",
                },
            ]
        )
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "verify_pr")
        self.assertEqual(out["ticket"], "#94")
        self.assertEqual(out["pr"], "#105")
        self.assertEqual(out["head"], "b2")
        self.assertEqual(out["attempts_used"], 1)

    def test_restart_after_final_merge_with_parent_pause_persists_without_reopening_prs(self):
        snap = self.load_fixture("final-base-ab-failure.json")
        snap["transversal_acceptance"]["parent_comments"].append(
            {
                "id": "c-parent-pause-base2",
                "author": "deliver-spec-bot",
                "spec": "#88",
                "kind": "pause",
                "base_head": "base2",
                "resolved": False,
                "reason": "final_base_verification_failed",
                "reproduction": "Select A, reload, download -> received B on base2",
                "unlock_condition": "Land follow-up fix on master and rerun verify-spec on the new base.",
                "evidence": "Persisted parent pause on spec #88 for base2",
            }
        )
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "pause")
        self.assertEqual(out["reason"], "parent_spec_pause_active")
        self.assertEqual(out["pause_target"], "parent_spec")
        self.assertIsNone(out["ticket"])
        self.assertIsNone(out["pr"])
        self.assertEqual(out["head"], "base2")
        self.assertEqual(out["integration_status"], "tickets_integrated")
        self.assertEqual(out["acceptance_status"], "pending")
        self.assertEqual(out["reflection_action"], "none")

    def test_base_movement_invalidates_prior_final_base_pass_and_forces_revalidation(self):
        snap = self.load_fixture("final-base-ab-failure.json")
        snap["local_state"]["base_head"] = "base3"
        snap["transversal_acceptance"]["parent_comments"] = [
            {
                "id": "c-spec-pass-base2",
                "author": "deliver-spec-bot",
                "spec": "#88",
                "kind": "spec_verification",
                "revision_kind": "final_base",
                "evaluated_revision": "base2",
                "journeys": ["J-AB-REPORT"],
                "criteria_verified": ["AC-AB-SELECT-A", "AC-AB-DOWNLOAD-A", "AC-AB-SWITCH-B"],
                "omitted_criteria": [],
                "verdict": "PASS",
                "verifier_isolated": True,
                "evidence": "Passed on older base2",
            }
        ]
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "verify_spec_final_base")
        self.assertEqual(out["reason"], "final_base_moved_revalidation_required")
        self.assertEqual(out["head"], "base3")
        self.assertEqual(out["acceptance_status"], "pending")
        self.assertEqual(out["reflection_action"], "none")

    def test_base_movement_supersedes_stale_parent_pause_on_older_base(self):
        snap = self.load_fixture("final-base-ab-failure.json")
        snap["local_state"]["base_head"] = "base3"
        snap["transversal_acceptance"]["parent_comments"].append(
            {
                "id": "c-parent-pause-base2",
                "author": "deliver-spec-bot",
                "spec": "#88",
                "kind": "pause",
                "base_head": "base2",
                "resolved": False,
                "reason": "final_base_verification_failed",
                "unlock_condition": "Land follow-up fix on master and rerun verify-spec.",
            }
        )
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "verify_spec_final_base")
        self.assertEqual(out["reason"], "final_base_moved_revalidation_required")
        self.assertEqual(out["head"], "base3")

    def test_end_to_end_with_real_verify_spec_journeys_ab_fixture(self):
        # 1. Run real verify_spec_journeys.py with defective_fixed_b on base2 -> FAIL -> planner pauses on parent_spec
        defective = subprocess.run(
            [
                sys.executable,
                str(VERIFY_SPEC),
                "--spec-map",
                str(SPEC_MAP),
                "--revision-kind",
                "final_base",
                "--evaluated-revision",
                "base2",
                "--variant",
                "fixed-b",
                "--json",
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        self.assertNotEqual(defective.returncode, 0)
        defective_report = json.loads(defective.stdout)
        self.assertEqual(defective_report["verdict"], "FAIL")

        snap = self.load_fixture("final-base-ab-failure.json")
        criteria_keys = [c["key"] for c in defective_report["criteria"]]
        snap["transversal_acceptance"]["journeys"] = [
            {
                "id": "J-AB-REPORT",
                "criteria": criteria_keys,
                "completing_ticket": "#94",
                "candidate_exercisable": True,
            }
        ]
        snap["transversal_acceptance"]["parent_comments"] = [
            {
                "id": "c-live-verify-spec-fail",
                "author": "deliver-spec-bot",
                "spec": "#88",
                "kind": "spec_verification",
                "revision_kind": "final_base",
                "evaluated_revision": defective_report["revision"]["evaluated_revision"],
                "journeys": ["J-AB-REPORT"],
                "criteria_verified": criteria_keys,
                "omitted_criteria": [],
                "verdict": defective_report["verdict"],
                "verifier_isolated": True,
                "reproduction": "; ".join(defective_report.get("reproduction", [])) or "fixed-b mismatch",
                "evidence": "verify_spec_journeys.py fixed-b on base2",
            }
        ]
        res_fail = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res_fail.returncode, 0, res_fail.stderr)
        out_fail = json.loads(res_fail.stdout)
        self.assertEqual(out_fail["action"], "pause")
        self.assertEqual(out_fail["pause_target"], "parent_spec")
        self.assertEqual(out_fail["integration_status"], "tickets_integrated")
        self.assertEqual(out_fail["acceptance_status"], "pending")
        self.assertEqual(out_fail["reflection_action"], "none")

        # 2. Run real verify_spec_journeys.py with correct variant on base3 -> PASS -> planner completes spec
        correct = subprocess.run(
            [
                sys.executable,
                str(VERIFY_SPEC),
                "--spec-map",
                str(SPEC_MAP),
                "--revision-kind",
                "final_base",
                "--evaluated-revision",
                "base3",
                "--variant",
                "correct",
                "--json",
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(correct.returncode, 0, correct.stderr)
        correct_report = json.loads(correct.stdout)
        self.assertEqual(correct_report["verdict"], "PASS")

        snap["local_state"]["base_head"] = "base3"
        snap["transversal_acceptance"]["parent_comments"].append(
            {
                "id": "c-live-verify-spec-pass",
                "author": "deliver-spec-bot",
                "spec": "#88",
                "kind": "spec_verification",
                "revision_kind": "final_base",
                "evaluated_revision": correct_report["revision"]["evaluated_revision"],
                "journeys": ["J-AB-REPORT"],
                "criteria_verified": [c["key"] for c in correct_report["criteria"]],
                "omitted_criteria": [],
                "verdict": correct_report["verdict"],
                "verifier_isolated": True,
                "evidence": "verify_spec_journeys.py correct on base3",
            }
        )
        res_pass = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res_pass.returncode, 0, res_pass.stderr)
        out_pass = json.loads(res_pass.stdout)
        self.assertEqual(out_pass["action"], "complete_spec")
        self.assertEqual(out_pass["head"], "base3")
        self.assertEqual(out_pass["acceptance_status"], "accepted")
        self.assertEqual(out_pass["reflection_action"], "run_full_reflection")

    def test_determinism_with_shuffled_transversal_inputs(self):
        original = self.load_fixture("final-base-ab-failure.json")
        original["transversal_acceptance"]["journeys"].append(
            {
                "id": "J-SECONDARY",
                "criteria": ["AC-SEC-1"],
                "completing_ticket": "#89",
                "candidate_exercisable": False,
            }
        )
        baseline = self.run_planner(self.write_snapshot(original), as_json=True)
        self.assertEqual(baseline.returncode, 0, baseline.stderr)

        rng = random.Random(96)
        for _ in range(5):
            shuffled = copy.deepcopy(original)
            rng.shuffle(shuffled["tickets"])
            rng.shuffle(shuffled["transversal_acceptance"]["journeys"])
            rng.shuffle(shuffled["transversal_acceptance"]["parent_comments"])
            res = self.run_planner(self.write_snapshot(shuffled), as_json=True)
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertEqual(res.stdout, baseline.stdout)

    def test_candidate_head_must_agree_with_evaluated_revision_before_merge_or_retry(self):
        for verdict, head, pending, expected in (
            ("PASS", "b0", False, "verify_spec_candidate"),
            ("FAIL", "b0", False, "verify_spec_candidate"),
            ("PASS", "b0", True, "cancel_pending_merge"),
            ("PASS", "b1", True, "wait_for_merge"),
            ("FAIL", "b1", False, "correct_pr"),
            ("PASS", None, False, "merge_pr"),  # Legacy record with evaluated_revision only.
        ):
            with self.subTest(verdict=verdict, head=head, pending=pending):
                snap = self.candidate_snapshot(verdict)
                ticket = snap["tickets"][1]
                candidate = ticket["comments"][-1]
                candidate["attributable_to_open_pr"] = True
                if head is not None:
                    candidate["head"] = head
                if pending:
                    request = ticket["linked_prs"][0]["merge_request"]
                    request.update(pending=True, attributable=True, cancelable=True, bound_to_head=True, expected_head="b1")
                res = self.run_planner(self.write_snapshot(snap))
                self.assertEqual(res.returncode, 0, res.stderr)
                out = json.loads(res.stdout)
                self.assertEqual(out["action"], expected)
                self.assertEqual(out["attempts_used"], 0)
                self.assertEqual(out["next_attempt"], 1 if expected == "correct_pr" else None)
                if expected == "verify_spec_candidate":
                    self.assertEqual(out["reason"], "candidate_spec_evidence_invalidated")

    def test_pending_candidate_reconciles_unsynced_base_and_interrupted_correction(self):
        for blocker, resumed_action in (("unsynced", "sync_base"), ("interrupted", "pause")):
            with self.subTest(blocker=blocker):
                snap = self.candidate_snapshot("PASS")
                ticket = snap["tickets"][1]
                request = ticket["linked_prs"][0]["merge_request"]
                request.update(pending=True, attributable=True, cancelable=True, bound_to_head=True, expected_head="b1")
                if blocker == "unsynced":
                    snap["local_state"]["base_synced_to_remote"] = False
                else:
                    ticket["comments"].append({
                        "id": "reservation",
                        "kind": "correction_reservation",
                        "author": snap["orchestrator_identity"],
                        "spec": snap["spec"],
                        "ticket": ticket["id"],
                        "pr": "#105",
                        "input_head": "b1",
                        "attempt": 1,
                    })
                for pending, action in ((True, "cancel_pending_merge"), (False, resumed_action)):
                    request["pending"] = pending
                    res = self.run_planner(self.write_snapshot(snap))
                    self.assertEqual(res.returncode, 0, res.stderr)
                    out = json.loads(res.stdout)
                    self.assertEqual(out["action"], action)
                    self.assertIsNone(out["next_attempt"])
                    if blocker == "interrupted":
                        self.assertEqual(out["attempts_used"], 1)

    def test_pending_merge_canceled_when_candidate_spec_verification_missing(self):
        snap = self.load_fixture("candidate-ab-journey.json")
        snap["tickets"][1]["linked_prs"][0]["merge_request"] = {
            "pending": True,
            "attributable": True,
            "expected_head": "b1",
            "bound_to_head": True,
            "cancelable": True,
        }
        snap["tickets"][1]["comments"].append(
            {
                "id": "c-mi-b1",
                "author": "deliver-spec-bot",
                "spec": "#88",
                "ticket": "#94",
                "pr": "#105",
                "kind": "merge_intent",
                "head": "b1",
            }
        )
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "cancel_pending_merge")
        self.assertEqual(out["pr"], "#105")

    def test_non_isolated_or_unattributed_final_base_pass_is_ignored(self):
        snap = self.load_fixture("final-base-ab-failure.json")
        snap["transversal_acceptance"]["parent_comments"] = [
            {
                "id": "c-unisolated-pass",
                "author": "deliver-spec-bot",
                "spec": "#88",
                "kind": "spec_verification",
                "revision_kind": "final_base",
                "evaluated_revision": "base2",
                "journeys": ["J-AB-REPORT"],
                "criteria_verified": ["AC-AB-SELECT-A", "AC-AB-DOWNLOAD-A", "AC-AB-SWITCH-B"],
                "omitted_criteria": [],
                "verdict": "PASS",
                "verifier_isolated": False,
            },
            {
                "id": "c-spoofed-pass",
                "author": "random-user",
                "spec": "#88",
                "kind": "spec_verification",
                "revision_kind": "final_base",
                "evaluated_revision": "base2",
                "journeys": ["J-AB-REPORT"],
                "criteria_verified": ["AC-AB-SELECT-A", "AC-AB-DOWNLOAD-A", "AC-AB-SWITCH-B"],
                "omitted_criteria": [],
                "verdict": "PASS",
                "verifier_isolated": True,
            },
        ]
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "verify_spec_final_base")
        self.assertEqual(out["acceptance_status"], "pending")

    def test_candidate_fail_requires_explicit_consistent_attribution(self):
        canonical, legacy = "attributable_to_open_pr", "attributable_to_pr"
        for fields, expected in (
            ({}, "pause"),
            ({canonical: None}, "pause"),
            ({canonical: 1}, "pause"),
            ({legacy: "true"}, "pause"),
            ({legacy: False}, "pause"),
            ({canonical: True, legacy: False}, "pause"),
            ({canonical: False, legacy: True}, "pause"),
            ({canonical: None, legacy: True}, "pause"),
            ({legacy: True}, "correct_pr"),
            ({canonical: True, legacy: True}, "correct_pr"),
        ):
            with self.subTest(fields=fields):
                snap = self.candidate_snapshot("FAIL")
                snap["tickets"][1]["comments"][-1].update(fields)
                res = self.run_planner(self.write_snapshot(snap))
                self.assertEqual(res.returncode, 0, res.stderr)
                out = json.loads(res.stdout)
                self.assertEqual(out["action"], expected)
                self.assertEqual(out["attempts_used"], 0)
                if expected == "pause":
                    self.assertIsNone(out["next_attempt"])
                    self.assertTrue(out["unlock_condition"])
                else:
                    self.assertEqual(out["next_attempt"], 1)

    def test_candidate_fail_not_attributable_to_open_pr_pauses_without_attempt(self):
        snap = self.load_fixture("candidate-ab-journey.json")
        snap["tickets"][1]["comments"].append(
            {
                "id": "c-cand-fail-ext",
                "author": "deliver-spec-bot",
                "spec": "#88",
                "ticket": "#94",
                "pr": "#105",
                "kind": "spec_verification",
                "revision_kind": "candidate",
                "evaluated_revision": "b1",
                "base_head": "base1",
                "journeys": ["J-AB-REPORT"],
                "criteria_verified": ["AC-AB-SELECT-A", "AC-AB-DOWNLOAD-A", "AC-AB-SWITCH-B"],
                "omitted_criteria": [],
                "verdict": "FAIL",
                "verifier_isolated": True,
                "attributable_to_open_pr": False,
                "evidence": "Failure originates in already-merged ticket #89 storage format",
            }
        )
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "pause")
        self.assertEqual(out["reason"], "candidate_spec_failure_not_attributable_to_pr")
        self.assertEqual(out["attempts_used"], 0)
        self.assertIsNone(out["next_attempt"])

    def test_final_base_inconclusive_pauses_on_parent_spec_without_full_reflection(self):
        snap = self.load_fixture("final-base-ab-failure.json")
        snap["transversal_acceptance"]["parent_comments"] = [
            {
                "id": "c-spec-inc-base2",
                "author": "deliver-spec-bot",
                "spec": "#88",
                "kind": "spec_verification",
                "revision_kind": "final_base",
                "evaluated_revision": "base2",
                "journeys": ["J-AB-REPORT"],
                "criteria_verified": [],
                "omitted_criteria": [],
                "verdict": "INCONCLUSIVE",
                "verifier_isolated": True,
                "evidence": "Missing independent reference B artifact",
                "unlock_condition": "Provide independent reference B and rerun verify-spec on base2.",
            }
        ]
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "pause")
        self.assertEqual(out["reason"], "final_base_verification_inconclusive")
        self.assertEqual(out["pause_target"], "parent_spec")
        self.assertEqual(out["integration_status"], "tickets_integrated")
        self.assertEqual(out["acceptance_status"], "pending")
        self.assertEqual(out["reflection_action"], "none")

    def test_human_format_includes_transversal_acceptance_fields(self):
        res = self.run_planner(FIXTURES / "final-base-ab-failure.json", as_json=False)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("integration_status: tickets_integrated", res.stdout)
        self.assertIn("acceptance_status: pending", res.stdout)
        self.assertIn("pause_target: parent_spec", res.stdout)
        self.assertIn("reflection_action: none", res.stdout)
        self.assertIn("prohibited_actions: auto_revert, consume_closed_pr_attempts, reopen_prs", res.stdout)
        self.assertIn("reproduction:", res.stdout)

    def test_disjoint_journeys_candidate_pass_and_fail_triggers_correct_pr(self):
        snap = self.load_fixture("candidate-ab-journey.json")
        snap["transversal_acceptance"]["journeys"].append(
            {
                "id": "J-EXPORT-AUDIT",
                "criteria": ["AC-AUDIT-LOG"],
                "completing_ticket": "#94",
                "candidate_exercisable": True,
            }
        )
        snap["tickets"][1]["comments"].extend(
            [
                {
                    "id": "c-cand-j1-pass",
                    "author": "deliver-spec-bot",
                    "spec": "#88",
                    "ticket": "#94",
                    "pr": "#105",
                    "kind": "spec_verification",
                    "revision_kind": "candidate",
                    "evaluated_revision": "b1",
                    "base_head": "base1",
                    "journeys": ["J-AB-REPORT"],
                    "criteria_verified": ["AC-AB-SELECT-A", "AC-AB-DOWNLOAD-A", "AC-AB-SWITCH-B"],
                    "omitted_criteria": [],
                    "verdict": "PASS",
                    "verifier_isolated": True,
                },
                {
                    "id": "c-cand-j2-fail",
                    "author": "deliver-spec-bot",
                    "spec": "#88",
                    "ticket": "#94",
                    "pr": "#105",
                    "kind": "spec_verification",
                    "revision_kind": "candidate",
                    "evaluated_revision": "b1",
                    "base_head": "base1",
                    "journeys": ["J-EXPORT-AUDIT"],
                    "criteria_verified": ["AC-AUDIT-LOG"],
                    "omitted_criteria": [],
                    "verdict": "FAIL",
                    "verifier_isolated": True,
                    "attributable_to_open_pr": True,
                    "reproduction": "Export audit log missing downloaded version ID on #105@b1",
                },
            ]
        )
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "correct_pr")
        self.assertEqual(out["reason"], "candidate_spec_verification_failed")
        self.assertEqual(out["next_attempt"], 1)
        self.assertIn("Export audit log", out["reproduction"])

    def test_disjoint_journeys_pass_and_nonblocking_pass_notes_succeed(self):
        snap = self.load_fixture("candidate-ab-journey.json")
        snap["transversal_acceptance"]["journeys"].append(
            {
                "id": "J-EXPORT-AUDIT",
                "criteria": ["AC-AUDIT-LOG"],
                "completing_ticket": "#94",
                "candidate_exercisable": True,
            }
        )
        snap["tickets"][1]["comments"].extend(
            [
                {
                    "id": "c-cand-j1-pass",
                    "author": "deliver-spec-bot",
                    "spec": "#88",
                    "ticket": "#94",
                    "pr": "#105",
                    "kind": "spec_verification",
                    "revision_kind": "candidate",
                    "evaluated_revision": "b1",
                    "base_head": "base1",
                    "journeys": ["J-AB-REPORT"],
                    "criteria_verified": ["AC-AB-SELECT-A", "AC-AB-DOWNLOAD-A", "AC-AB-SWITCH-B"],
                    "omitted_criteria": [],
                    "verdict": "PASS",
                    "verifier_isolated": True,
                },
                {
                    "id": "c-cand-j2-pass-notes",
                    "author": "deliver-spec-bot",
                    "spec": "#88",
                    "ticket": "#94",
                    "pr": "#105",
                    "kind": "spec_verification",
                    "revision_kind": "candidate",
                    "evaluated_revision": "b1",
                    "base_head": "base1",
                    "journeys": ["J-EXPORT-AUDIT"],
                    "criteria_verified": ["AC-AUDIT-LOG"],
                    "omitted_criteria": [],
                    "verdict": "PASS+NOTES",
                    "blocking_notes": False,
                    "verifier_isolated": True,
                },
            ]
        )
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "merge_pr")

    def test_disjoint_journeys_final_base_pass_and_fail_reports_failure_with_repro(self):
        snap = self.load_fixture("final-base-ab-failure.json")
        snap["transversal_acceptance"]["journeys"].append(
            {
                "id": "J-EXPORT-AUDIT",
                "criteria": ["AC-AUDIT-LOG"],
                "completing_ticket": "#94",
                "candidate_exercisable": True,
            }
        )
        snap["transversal_acceptance"]["parent_comments"] = [
            {
                "id": "c-fb-j1-pass",
                "author": "deliver-spec-bot",
                "spec": "#88",
                "kind": "spec_verification",
                "revision_kind": "final_base",
                "evaluated_revision": "base2",
                "journeys": ["J-AB-REPORT"],
                "criteria_verified": ["AC-AB-SELECT-A", "AC-AB-DOWNLOAD-A", "AC-AB-SWITCH-B"],
                "omitted_criteria": [],
                "verdict": "PASS",
                "verifier_isolated": True,
            },
            {
                "id": "c-fb-j2-fail",
                "author": "deliver-spec-bot",
                "spec": "#88",
                "kind": "spec_verification",
                "revision_kind": "final_base",
                "evaluated_revision": "base2",
                "journeys": ["J-EXPORT-AUDIT"],
                "criteria_verified": ["AC-AUDIT-LOG"],
                "omitted_criteria": [],
                "verdict": "FAIL",
                "verifier_isolated": True,
                "reproduction": "Audit log missing version ID on base2",
            },
        ]
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "pause")
        self.assertEqual(out["reason"], "final_base_verification_failed")
        self.assertEqual(out["pause_target"], "parent_spec")
        self.assertIn("Audit log missing", out["reproduction"])

    def test_same_journey_conflicting_verdicts_still_pause_as_conflict(self):
        snap = self.load_fixture("final-base-ab-failure.json")
        snap["transversal_acceptance"]["parent_comments"].append(
            {
                "id": "c-spec-pass-conflict-base2",
                "author": "deliver-spec-bot",
                "spec": "#88",
                "kind": "spec_verification",
                "revision_kind": "final_base",
                "evaluated_revision": "base2",
                "journeys": ["J-AB-REPORT"],
                "criteria_verified": ["AC-AB-SELECT-A", "AC-AB-DOWNLOAD-A", "AC-AB-SWITCH-B"],
                "omitted_criteria": [],
                "verdict": "PASS",
                "verifier_isolated": True,
            }
        )
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "pause")
        self.assertEqual(out["reason"], "conflicting_final_base_verification_records")
        self.assertEqual(out["pause_target"], "parent_spec")

    def test_candidate_record_missing_base_head_is_invalidated_when_base_head_known(self):
        snap = self.load_fixture("candidate-ab-journey.json")
        snap["tickets"][1]["comments"].append(
            {
                "id": "c-cand-pass-no-base",
                "author": "deliver-spec-bot",
                "spec": "#88",
                "ticket": "#94",
                "pr": "#105",
                "kind": "spec_verification",
                "revision_kind": "candidate",
                "evaluated_revision": "b1",
                "journeys": ["J-AB-REPORT"],
                "criteria_verified": ["AC-AB-SELECT-A", "AC-AB-DOWNLOAD-A", "AC-AB-SWITCH-B"],
                "omitted_criteria": [],
                "verdict": "PASS",
                "verifier_isolated": True,
            }
        )
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "verify_spec_candidate")
        self.assertEqual(out["reason"], "candidate_spec_evidence_invalidated")

    def test_unsynced_base_runs_sync_base_before_final_base_verification(self):
        snap = self.load_fixture("final-base-ab-failure.json")
        snap["local_state"]["base_synced_to_remote"] = False
        snap["transversal_acceptance"]["parent_comments"] = []
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "sync_base")

    def test_missing_base_head_pauses_on_candidate_and_final_base(self):
        cand = self.load_fixture("candidate-ab-journey.json")
        cand["local_state"].pop("base_head", None)
        res_cand = self.run_planner(self.write_snapshot(cand))
        self.assertEqual(res_cand.returncode, 0, res_cand.stderr)
        out_cand = json.loads(res_cand.stdout)
        self.assertEqual(out_cand["action"], "pause")
        self.assertEqual(out_cand["reason"], "candidate_base_revision_unknown")
        self.assertEqual(out_cand["pause_target"], "pr")
        self.assertEqual(out_cand["attempts_used"], 0)

        fb = self.load_fixture("final-base-ab-failure.json")
        fb["local_state"].pop("base_head", None)
        res_fb = self.run_planner(self.write_snapshot(fb))
        self.assertEqual(res_fb.returncode, 0, res_fb.stderr)
        out_fb = json.loads(res_fb.stdout)
        self.assertEqual(out_fb["action"], "pause")
        self.assertEqual(out_fb["reason"], "final_base_revision_unknown")
        self.assertEqual(out_fb["pause_target"], "parent_spec")

    def test_null_spec_verification_list_fields_do_not_crash(self):
        snap = self.load_fixture("final-base-ab-failure.json")
        snap["transversal_acceptance"]["parent_comments"] = [
            {
                "id": "c-null-lists",
                "author": "deliver-spec-bot",
                "spec": "#88",
                "kind": "spec_verification",
                "revision_kind": "final_base",
                "evaluated_revision": "base2",
                "journeys": None,
                "criteria_verified": None,
                "omitted_criteria": None,
                "verdict": "PASS",
                "verifier_isolated": True,
            }
        ]
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "pause")
        self.assertEqual(out["reason"], "final_base_criteria_incomplete")

    def test_blocking_notes_pause_on_candidate_and_final_base(self):
        cand = self.load_fixture("candidate-ab-journey.json")
        cand["tickets"][1]["comments"].append(
            {
                "id": "c-cand-bn",
                "author": "deliver-spec-bot",
                "spec": "#88",
                "ticket": "#94",
                "pr": "#105",
                "kind": "spec_verification",
                "revision_kind": "candidate",
                "evaluated_revision": "b1",
                "base_head": "base1",
                "journeys": ["J-AB-REPORT"],
                "criteria_verified": ["AC-AB-SELECT-A", "AC-AB-DOWNLOAD-A", "AC-AB-SWITCH-B"],
                "omitted_criteria": [],
                "verdict": "PASS+NOTES",
                "blocking_notes": True,
                "verifier_isolated": True,
            }
        )
        res_cand = self.run_planner(self.write_snapshot(cand))
        self.assertEqual(res_cand.returncode, 0, res_cand.stderr)
        out_cand = json.loads(res_cand.stdout)
        self.assertEqual(out_cand["action"], "pause")
        self.assertEqual(out_cand["reason"], "candidate_spec_verification_blocking_notes")
        self.assertEqual(out_cand["attempts_used"], 0)

        fb = self.load_fixture("final-base-ab-failure.json")
        fb["transversal_acceptance"]["parent_comments"] = [
            {
                "id": "c-fb-bn",
                "author": "deliver-spec-bot",
                "spec": "#88",
                "kind": "spec_verification",
                "revision_kind": "final_base",
                "evaluated_revision": "base2",
                "journeys": ["J-AB-REPORT"],
                "criteria_verified": ["AC-AB-SELECT-A", "AC-AB-DOWNLOAD-A", "AC-AB-SWITCH-B"],
                "omitted_criteria": [],
                "verdict": "PASS+NOTES",
                "blocking_notes": True,
                "verifier_isolated": True,
            }
        ]
        res_fb = self.run_planner(self.write_snapshot(fb))
        self.assertEqual(res_fb.returncode, 0, res_fb.stderr)
        out_fb = json.loads(res_fb.stdout)
        self.assertEqual(out_fb["action"], "pause")
        self.assertEqual(out_fb["reason"], "final_base_verification_blocking_notes")
        self.assertEqual(out_fb["pause_target"], "parent_spec")

    def test_partial_multi_journey_candidate_dispatches_only_missing_journey(self):
        snap = self.load_fixture("candidate-ab-journey.json")
        snap["transversal_acceptance"]["journeys"].append(
            {
                "id": "J-EXPORT-AUDIT",
                "criteria": ["AC-AUDIT-LOG"],
                "completing_ticket": "#94",
                "candidate_exercisable": True,
            }
        )
        snap["tickets"][1]["comments"].append(
            {
                "id": "c-cand-j1-pass",
                "author": "deliver-spec-bot",
                "spec": "#88",
                "ticket": "#94",
                "pr": "#105",
                "kind": "spec_verification",
                "revision_kind": "candidate",
                "evaluated_revision": "b1",
                "base_head": "base1",
                "journeys": ["J-AB-REPORT"],
                "criteria_verified": ["AC-AB-SELECT-A", "AC-AB-DOWNLOAD-A", "AC-AB-SWITCH-B"],
                "omitted_criteria": [],
                "verdict": "PASS",
                "verifier_isolated": True,
            }
        )
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "verify_spec_candidate")
        self.assertEqual(out["journeys"], ["J-EXPORT-AUDIT"])

    def test_final_base_fail_takes_precedence_over_disjoint_inconclusive(self):
        snap = self.load_fixture("final-base-ab-failure.json")
        snap["transversal_acceptance"]["journeys"].append(
            {
                "id": "J-EXPORT-AUDIT",
                "criteria": ["AC-AUDIT-LOG"],
                "completing_ticket": "#94",
                "candidate_exercisable": True,
            }
        )
        snap["transversal_acceptance"]["parent_comments"].append(
            {
                "id": "c-fb-j2-inc",
                "author": "deliver-spec-bot",
                "spec": "#88",
                "kind": "spec_verification",
                "revision_kind": "final_base",
                "evaluated_revision": "base2",
                "journeys": ["J-EXPORT-AUDIT"],
                "criteria_verified": [],
                "omitted_criteria": [],
                "verdict": "INCONCLUSIVE",
                "verifier_isolated": True,
            }
        )
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "pause")
        self.assertEqual(out["reason"], "final_base_verification_failed")
        self.assertIn("SHA-256 of B", out["reproduction"])


if __name__ == "__main__":
    unittest.main()

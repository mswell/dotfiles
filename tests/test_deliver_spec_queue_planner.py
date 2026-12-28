import ast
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
FIXTURES = ROOT / "tests/fixtures/deliver-spec/queue"


class DeliverSpecQueuePlannerTest(unittest.TestCase):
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

    def base_healthy_snapshot(self):
        return {
            "spec": "#88",
            "target_base": "master",
            "orchestrator_identity": "deliver-spec-bot",
            "harness": {
                "verifier_isolation_available": True,
                "deferred_merge_bound_to_head": True,
            },
            "local_state": {
                "base_synced_to_remote": True,
                "pending_cleanup": [],
            },
            "tickets": [
                {
                    "id": "#89",
                    "title": "Ticket A",
                    "state": "closed",
                    "state_reason": "completed",
                    "dependencies": [],
                    "linked_prs": [
                        {
                            "id": "#100",
                            "state": "closed",
                            "base": "master",
                            "head": "a1",
                            "merged": True,
                            "merged_head": "a1",
                            "link_verified": True,
                        }
                    ],
                    "comments": [],
                },
                {
                    "id": "#94",
                    "title": "Ticket B: A/B report download",
                    "state": "open",
                    "dependencies": ["#89"],
                    "linked_prs": [],
                    "comments": [],
                },
                {
                    "id": "#96",
                    "title": "Ticket C",
                    "state": "open",
                    "dependencies": ["#94"],
                    "linked_prs": [],
                    "comments": [],
                },
            ],
        }

    def test_empty_inventory_pauses_on_parent_even_with_journeys(self):
        snap = self.base_healthy_snapshot()
        snap["local_state"]["base_head"] = "a1"
        snap["tickets"] = []
        for journeys in ([], [{"id": "review", "criteria": ["open"]}]):
            with self.subTest(journeys=journeys):
                snap["transversal_acceptance"] = {"journeys": journeys}
                result = self.run_planner(self.write_snapshot(snap))
                self.assertEqual(result.returncode, 0, result.stderr)
                out = json.loads(result.stdout)
                self.assertEqual(out["action"], "pause")
                self.assertEqual(out["reason"], "empty_ticket_inventory")
                self.assertEqual(out["pause_target"], "parent_spec")
                self.assertEqual(out["acceptance_status"], "pending")
                self.assertEqual(out["reflection_action"], "none")
                self.assertTrue(out["unlock_condition"])

    def test_one_confirmed_merge_can_complete_without_journeys(self):
        snap = self.base_healthy_snapshot()
        snap["tickets"] = snap["tickets"][:1]
        result = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["action"], "complete_spec")

    def test_resume_open_pr_dispatches_verify_without_redelivering(self):
        result = self.run_planner(FIXTURES / "resume-open-pr.json", as_json=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["mode"], "read_only")
        self.assertTrue(payload["live_recheck_required"])
        self.assertEqual(payload["action"], "verify_pr")
        self.assertEqual(payload["ticket"], "#94")
        self.assertEqual(payload["pr"], "#105")
        self.assertEqual(payload["head"], "b1")
        self.assertEqual(payload["attempts_used"], 0)
        self.assertIsNone(payload["unlock_condition"])
        self.assertTrue(payload["evidence"])

    def test_healthy_path_progression_from_delivery_to_completion(self):
        # 1. B open without PR -> deliver_ticket
        snap = self.base_healthy_snapshot()
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "deliver_ticket")
        self.assertEqual(out["ticket"], "#94")

        # 2. B has open PR at b1, verified PASS+NOTES (nonblocking), CI pending -> wait_for_ci
        snap["tickets"][1]["linked_prs"] = [
            {
                "id": "#105",
                "state": "open",
                "base": "master",
                "head": "b1",
                "merged": False,
                "link_verified": True,
                "merge_request": {"pending": False},
                "ci": {"head": "b1", "status": "pending", "checks": ["tests"]},
            }
        ]
        snap["tickets"][1]["comments"] = [
            {
                "id": "c-v-b1",
                "author": "deliver-spec-bot",
                "spec": "#88",
                "ticket": "#94",
                "pr": "#105",
                "kind": "verification",
                "head": "b1",
                "verdict": "PASS+NOTES",
                "blocking_notes": False,
                "verifier_isolated": True,
                "evidence": "A/B download passed with minor note",
            }
        ]
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "wait_for_ci")
        self.assertEqual(out["ticket"], "#94")
        self.assertEqual(out["head"], "b1")

        # 3. CI turns green at b1 -> merge_pr
        snap["tickets"][1]["linked_prs"][0]["ci"]["status"] = "green"
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "merge_pr")
        self.assertEqual(out["ticket"], "#94")
        self.assertEqual(out["pr"], "#105")
        self.assertEqual(out["head"], "b1")

        # 4. B merged with pending attributable cleanup -> sync_and_cleanup
        snap["tickets"][1]["state"] = "closed"
        snap["tickets"][1]["state_reason"] = "completed"
        snap["tickets"][1]["linked_prs"][0]["state"] = "closed"
        snap["tickets"][1]["linked_prs"][0]["merged"] = True
        snap["tickets"][1]["linked_prs"][0]["merged_head"] = "b1"
        snap["local_state"]["pending_cleanup"] = [
            {
                "ticket": "#94",
                "pr": "#105",
                "branch": "feat/ab-report",
                "head": "b1",
                "attributable": True,
                "local_branch_matches_merged_head": True,
                "worktree_clean": True,
            }
        ]
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "sync_and_cleanup")
        self.assertEqual(out["ticket"], "#94")

        # 5. Cleanup done -> deliver_ticket for C
        snap["local_state"]["pending_cleanup"] = []
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "deliver_ticket")
        self.assertEqual(out["ticket"], "#96")

        # 6. C also completed -> complete_spec
        snap["tickets"][2]["state"] = "closed"
        snap["tickets"][2]["state_reason"] = "completed"
        snap["tickets"][2]["linked_prs"] = [
            {
                "id": "#106",
                "state": "closed",
                "base": "master",
                "head": "c1",
                "merged": True,
                "merged_head": "c1",
                "link_verified": True,
            }
        ]
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "complete_spec")

    def test_shuffled_order_produces_byte_identical_deterministic_decision(self):
        original = self.load_fixture("two-corrections-exhausted.json")
        baseline = self.run_planner(self.write_snapshot(original), as_json=True)
        self.assertEqual(baseline.returncode, 0, baseline.stderr)

        rng = random.Random(42)
        for _ in range(5):
            shuffled = copy.deepcopy(original)
            rng.shuffle(shuffled["tickets"])
            for ticket in shuffled["tickets"]:
                rng.shuffle(ticket["dependencies"])
                rng.shuffle(ticket["linked_prs"])
                rng.shuffle(ticket["comments"])
            result = self.run_planner(self.write_snapshot(shuffled), as_json=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, baseline.stdout)

    def test_pending_merge_reconciliation_prioritized_over_other_eligible_tickets(self):
        result = self.run_planner(FIXTURES / "pending-merge-reconciliation.json", as_json=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        out = json.loads(result.stdout)
        self.assertEqual(out["action"], "cancel_pending_merge")
        self.assertEqual(out["ticket"], "#94")
        self.assertEqual(out["pr"], "#105")
        self.assertEqual(out["head"], "b2")
        self.assertEqual(out["reason"], "pending_merge_stale_head")

    def test_pending_merge_on_now_blocked_ticket_still_cancels_before_eligible_ticket(self):
        snap = self.load_fixture("pending-merge-reconciliation.json")
        # Ticket #94 gains an unresolved dependency (#99) while #96 is eligible
        snap["tickets"].append(
            {
                "id": "#99",
                "title": "New blocker",
                "state": "open",
                "dependencies": [],
                "linked_prs": [],
                "comments": [],
            }
        )
        snap["tickets"][1]["dependencies"].append("#99")
        snap["tickets"][1]["linked_prs"][0]["head"] = "b1"
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "cancel_pending_merge")
        self.assertEqual(out["ticket"], "#94")
        self.assertEqual(out["reason"], "pending_merge_ticket_blocked")

    def test_unattributable_pending_merge_pauses(self):
        snap = self.load_fixture("pending-merge-reconciliation.json")
        snap["tickets"][1]["linked_prs"][0]["merge_request"]["attributable"] = False
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "pause")
        self.assertEqual(out["ticket"], "#94")
        self.assertEqual(out["reason"], "unattributable_pending_merge")
        self.assertTrue(out["unlock_condition"])

    def test_attributed_pause_takes_priority_over_other_eligible_ticket(self):
        snap = self.base_healthy_snapshot()
        # Make #96 independently eligible, while #94 has an active attributable pause
        snap["tickets"][2]["dependencies"] = ["#89"]
        snap["tickets"][1]["comments"] = [
            {
                "id": "c-pause-1",
                "author": "deliver-spec-bot",
                "spec": "#88",
                "ticket": "#94",
                "kind": "pause",
                "reason": "product_decision_required",
                "unlock_condition": "Confirm whether report A reload preserves filter query params",
                "resolved": False,
                "evidence": "Delivery paused waiting for product decision",
            }
        ]
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "pause")
        self.assertEqual(out["ticket"], "#94")
        self.assertEqual(out["reason"], "attributable_pause_active")
        self.assertIn("filter query params", out["unlock_condition"])

    def test_blocked_delivery_outcome_acts_as_pause_even_without_pause_comment(self):
        snap = self.base_healthy_snapshot()
        snap["tickets"][2]["dependencies"] = ["#89"]
        snap["tickets"][1]["comments"] = [
            {
                "id": "c-blocked-1",
                "author": "deliver-spec-bot",
                "spec": "#88",
                "ticket": "#94",
                "kind": "delivery_outcome",
                "disposition": "blocked",
                "reason": "product_decision_required",
                "unlock_condition": "Product owner approves fallback behavior",
                "resolved": False,
                "evidence": "Interrupted before separate pause comment",
            }
        ]
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "pause")
        self.assertEqual(out["ticket"], "#94")
        self.assertEqual(out["reason"], "blocked_outcome_pending_pause")
        self.assertIn("Product owner approves", out["unlock_condition"])

    def test_unattributed_pause_comment_is_ignored(self):
        snap = self.base_healthy_snapshot()
        snap["tickets"][1]["comments"] = [
            {
                "id": "c-spoof",
                "author": "random-commenter",
                "spec": "#88",
                "ticket": "#94",
                "kind": "pause",
                "reason": "spoofed_pause",
                "unlock_condition": "Never",
                "resolved": False,
                "evidence": "Spoofed comment",
            }
        ]
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "deliver_ticket")
        self.assertEqual(out["ticket"], "#94")

    def test_dependency_cycle_pauses_without_releasing_delivery(self):
        snap = self.base_healthy_snapshot()
        snap["tickets"][1]["dependencies"] = ["#96"]
        snap["tickets"][2]["dependencies"] = ["#94"]
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "pause")
        self.assertEqual(out["reason"], "dependency_cycle")
        self.assertEqual(out["pause_target"], "ticket")
        self.assertEqual(out["attempts_used"], 0)
        self.assertTrue(any("#94" in e and "#96" in e for e in out["evidence"]))
        self.assertTrue(out["unlock_condition"])

    def test_dependency_pauses_keep_the_blocked_tickets_budget_and_open_pr(self):
        for reason in ("unresolved_dependency", "dependency_cycle", "dependency_closed_without_merge"):
            with self.subTest(reason=reason):
                snap = self.load_fixture("two-corrections-exhausted.json")
                previous, blocked, downstream = snap["tickets"]
                if reason == "unresolved_dependency":
                    blocked["external_dependencies"] = ["#999"]
                elif reason == "dependency_cycle":
                    blocked["dependencies"] = [downstream["id"]]
                else:
                    previous["linked_prs"] = []

                result = self.run_planner(self.write_snapshot(snap))
                self.assertEqual(result.returncode, 0, result.stderr)
                decision = json.loads(result.stdout)
                self.assertEqual(decision["action"], "pause")
                self.assertEqual(decision["reason"], reason)
                self.assertEqual(decision["ticket"], blocked["id"])
                self.assertEqual(decision["attempts_used"], 2)
                self.assertIsNone(decision["next_attempt"])
                self.assertEqual(decision["pause_target"], "pr")
                self.assertEqual((decision["pr"], decision["head"]), ("#105", "b3"))

    def test_dependency_pause_requires_explicit_link_verification_to_target_a_pr(self):
        for link in (
            {},
            {"link_verified": None},
            {"link_verified": "false"},
            {"link_verified": "true"},
            {"link_verified": 1},
        ):
            with self.subTest(link=link):
                snap = self.load_fixture("two-corrections-exhausted.json")
                ticket = snap["tickets"][1]
                ticket["external_dependencies"] = ["#999"]
                pr = ticket["linked_prs"][0]
                del pr["link_verified"]
                pr.update(link)

                result = self.run_planner(self.write_snapshot(snap))
                self.assertEqual(result.returncode, 0, result.stderr)
                decision = json.loads(result.stdout)
                self.assertEqual(decision["action"], "pause")
                self.assertEqual(decision["reason"], "unresolved_dependency")
                self.assertEqual(decision["ticket"], ticket["id"])
                self.assertEqual(decision["attempts_used"], 2)
                self.assertEqual(decision["pause_target"], "ticket")
                self.assertIsNone(decision["pr"])
                self.assertIsNone(decision["head"])

    def test_external_dependency_pause_preserves_the_next_attempt_after_resume(self):
        for link in ("unique", "ambiguous", "unverified"):
            with self.subTest(link=link):
                snap = self.load_fixture("two-corrections-exhausted.json")
                ticket = snap["tickets"][1]
                ticket["external_dependencies"] = ["#999"]
                ticket["comments"] = [c for c in ticket["comments"] if c["id"] != "c-res-2"]
                pr = ticket["linked_prs"][0]
                if link == "ambiguous":
                    ticket["linked_prs"].append(dict(pr, id="#109", head="other"))
                elif link == "unverified":
                    pr["link_verified"] = False

                result = self.run_planner(self.write_snapshot(snap))
                self.assertEqual(result.returncode, 0, result.stderr)
                decision = json.loads(result.stdout)
                self.assertEqual(decision["action"], "pause")
                self.assertEqual(decision["reason"], "unresolved_dependency")
                self.assertEqual(decision["ticket"], ticket["id"])
                self.assertEqual(decision["attempts_used"], 1)
                self.assertIsNone(decision["next_attempt"])
                if link != "unique":
                    self.assertEqual(decision["pause_target"], "ticket")
                    self.assertIsNone(decision["pr"])
                    self.assertIsNone(decision["head"])
                    continue

                self.assertEqual(decision["pause_target"], "pr")
                self.assertEqual((decision["pr"], decision["head"]), (pr["id"], pr["head"]))
                ticket["external_dependencies"] = []
                resumed = self.run_planner(self.write_snapshot(snap))
                self.assertEqual(resumed.returncode, 0, resumed.stderr)
                after = json.loads(resumed.stdout)
                self.assertEqual(after["action"], "correct_pr")
                self.assertEqual((after["pr"], after["head"]), (pr["id"], pr["head"]))
                self.assertEqual(after["attempts_used"], 1)
                self.assertEqual(after["next_attempt"], 2)

    def test_ambiguous_pr_link_pauses(self):
        snap = self.load_fixture("resume-open-pr.json")
        snap["tickets"][1]["linked_prs"].append(
            {
                "id": "#109",
                "state": "open",
                "base": "master",
                "head": "b1-alt",
                "merged": False,
                "link_verified": True,
            }
        )
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "pause")
        self.assertEqual(out["ticket"], "#94")
        self.assertEqual(out["reason"], "ambiguous_pr_link")
        self.assertTrue(out["unlock_condition"])

    def test_ambiguous_pr_base_pauses(self):
        snap = self.load_fixture("resume-open-pr.json")
        snap["tickets"][1]["linked_prs"][0]["base"] = "develop"
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "pause")
        self.assertEqual(out["ticket"], "#94")
        self.assertEqual(out["reason"], "ambiguous_pr_base")

    def test_interrupted_attempt_without_result_on_unchanged_head_pauses(self):
        snap = self.load_fixture("resume-open-pr.json")
        snap["tickets"][1]["comments"] = [
            {
                "id": "c-v-b1",
                "author": "deliver-spec-bot",
                "spec": "#88",
                "ticket": "#94",
                "pr": "#105",
                "kind": "verification",
                "head": "b1",
                "verdict": "FAIL",
                "verifier_isolated": True,
                "evidence": "Failed on b1",
            },
            {
                "id": "c-res-1",
                "author": "deliver-spec-bot",
                "spec": "#88",
                "ticket": "#94",
                "pr": "#105",
                "kind": "correction_reservation",
                "attempt": 1,
                "input_head": "b1",
                "evidence": "Reserved attempt 1 at b1; session interrupted",
            },
        ]
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "pause")
        self.assertEqual(out["ticket"], "#94")
        self.assertEqual(out["reason"], "interrupted_attempt_without_result")
        self.assertEqual(out["attempts_used"], 1)
        self.assertTrue(out["unlock_condition"])

    def test_dependency_closed_without_merge_does_not_unblock_dependent(self):
        snap = self.base_healthy_snapshot()
        snap["tickets"][0]["linked_prs"] = []
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "pause")
        self.assertEqual(out["reason"], "dependency_closed_without_merge")
        self.assertTrue(any("#89" in e for e in out["evidence"]))
        self.assertTrue(out["unlock_condition"])

    def test_stale_ci_failure_on_old_head_does_not_spend_attempt(self):
        snap = self.load_fixture("resume-open-pr.json")
        snap["tickets"][1]["linked_prs"][0]["head"] = "b2"
        snap["tickets"][1]["linked_prs"][0]["ci"] = {
            "head": "b1",
            "status": "failed",
            "checks": ["tests"],
        }
        snap["tickets"][1]["comments"] = [
            {
                "id": "c-v-b1",
                "author": "deliver-spec-bot",
                "spec": "#88",
                "ticket": "#94",
                "pr": "#105",
                "kind": "verification",
                "head": "b1",
                "verdict": "PASS",
                "verifier_isolated": True,
                "evidence": "Passed on b1 before head moved to b2",
            }
        ]
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "verify_pr")
        self.assertEqual(out["ticket"], "#94")
        self.assertEqual(out["head"], "b2")
        self.assertEqual(out["attempts_used"], 0)
        self.assertEqual(out["reason"], "new_head_requires_fresh_verification")

    def test_stale_ci_failure_after_new_head_verified_waits_for_current_ci_without_attempt(self):
        snap = self.load_fixture("resume-open-pr.json")
        snap["tickets"][1]["linked_prs"][0]["head"] = "b2"
        snap["tickets"][1]["linked_prs"][0]["ci"] = {
            "head": "b1",
            "status": "failed",
            "checks": ["tests"],
        }
        snap["tickets"][1]["comments"] = [
            {
                "id": "c-v-b2",
                "author": "deliver-spec-bot",
                "spec": "#88",
                "ticket": "#94",
                "pr": "#105",
                "kind": "verification",
                "head": "b2",
                "verdict": "PASS",
                "verifier_isolated": True,
                "evidence": "Passed on b2",
            }
        ]
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "wait_for_ci")
        self.assertEqual(out["head"], "b2")
        self.assertEqual(out["attempts_used"], 0)
        self.assertEqual(out["reason"], "stale_ci_ignored_awaiting_current_head")

    def test_new_head_requires_fresh_verification_even_if_previous_head_passed(self):
        snap = self.load_fixture("resume-open-pr.json")
        snap["tickets"][1]["linked_prs"][0]["head"] = "b2"
        snap["tickets"][1]["linked_prs"][0]["ci"] = {
            "head": "b2",
            "status": "green",
            "checks": ["tests"],
        }
        snap["tickets"][1]["comments"] = [
            {
                "id": "c-v-b1",
                "author": "deliver-spec-bot",
                "spec": "#88",
                "ticket": "#94",
                "pr": "#105",
                "kind": "verification",
                "head": "b1",
                "verdict": "PASS",
                "verifier_isolated": True,
                "evidence": "Passed on b1",
            }
        ]
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "verify_pr")
        self.assertEqual(out["head"], "b2")
        self.assertEqual(out["reason"], "new_head_requires_fresh_verification")

    def test_two_used_corrections_persist_across_restart_and_block_third_attempt(self):
        result = self.run_planner(FIXTURES / "two-corrections-exhausted.json", as_json=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        out = json.loads(result.stdout)
        self.assertEqual(out["action"], "pause")
        self.assertEqual(out["ticket"], "#94")
        self.assertEqual(out["pr"], "#105")
        self.assertEqual(out["head"], "b3")
        self.assertEqual(out["attempts_used"], 2)
        self.assertEqual(out["reason"], "correction_attempts_exhausted")
        self.assertTrue(out["unlock_condition"])

    def paused_after_one_reservation(self, attempts_used, resolved=True):
        snap = self.load_fixture("two-corrections-exhausted.json")
        ticket = snap["tickets"][1]
        ticket["comments"] = [c for c in ticket["comments"] if c["id"] != "c-res-2"]
        ticket["comments"].append({
            "id": "pause-b3",
            "kind": "pause",
            "author": snap["orchestrator_identity"],
            "spec": snap["spec"],
            "ticket": ticket["id"],
            "pr": "#105",
            "head": "b3",
            "attempts_used": attempts_used,
            "resolved": resolved,
        })
        return snap

    def test_pause_preserves_the_highest_attempt_until_reservations_are_reconciled(self):
        for resolved in (True, False):
            for reservations in (0, 1):
                with self.subTest(resolved=resolved, reservations=reservations):
                    snap = self.paused_after_one_reservation(2, resolved)
                    ticket = snap["tickets"][1]
                    if not reservations:
                        ticket["comments"] = [
                            c for c in ticket["comments"] if c["id"] not in ("c-res-1", "c-out-1")
                        ]
                    res = self.run_planner(self.write_snapshot(snap))
                    self.assertEqual(res.returncode, 0, res.stderr)
                    out = json.loads(res.stdout)
                    self.assertEqual(out["action"], "pause")
                    self.assertEqual(out["reason"], "conflicting_orchestration_records")
                    self.assertEqual(out["attempts_used"], 2)
                    self.assertIsNone(out["next_attempt"])
                    self.assertIn("pause-b3", " ".join(out["evidence"]))
                    self.assertTrue(out["unlock_condition"])

    def test_resolved_pause_with_an_unknown_or_invalid_count_requires_reconciliation(self):
        for value in (None, True, -1, 3, "2", "unknown", "absent"):
            with self.subTest(attempts_used=value):
                snap = self.paused_after_one_reservation(value)
                if value == "absent":
                    del snap["tickets"][1]["comments"][-1]["attempts_used"]
                res = self.run_planner(self.write_snapshot(snap))
                self.assertEqual(res.returncode, 0, res.stderr)
                out = json.loads(res.stdout)
                self.assertEqual(out["action"], "pause")
                self.assertEqual(out["reason"], "conflicting_orchestration_records")
                self.assertEqual(out["attempts_used"], 1)
                self.assertIsNone(out["next_attempt"])

    def test_pause_with_blank_pr_targets_a_single_open_pr_or_the_ticket(self):
        for ambiguous in (False, True):
            with self.subTest(ambiguous=ambiguous):
                snap = self.paused_after_one_reservation(1, resolved=False)
                ticket = snap["tickets"][1]
                ticket["comments"][-1]["pr"] = "   "
                if ambiguous:
                    ticket["linked_prs"].append(dict(ticket["linked_prs"][0], id="#106"))
                res = self.run_planner(self.write_snapshot(snap))
                self.assertEqual(res.returncode, 0, res.stderr)
                out = json.loads(res.stdout)
                self.assertEqual(out["action"], "pause")
                self.assertEqual(out["reason"], "attributable_pause_active")
                self.assertEqual(out["attempts_used"], 1)
                self.assertEqual(out["pause_target"], "ticket" if ambiguous else "pr")
                self.assertEqual(out["pr"], None if ambiguous else "#105")
                self.assertEqual(out["head"], None if ambiguous else "b3")

    def test_resolved_pause_does_not_reset_or_block_later_reservations(self):
        for count in (0, 1):
            with self.subTest(count=count):
                snap = self.paused_after_one_reservation(count)
                if count == 0:
                    snap["tickets"][1]["comments"][-1]["head"] = "b1"
                res = self.run_planner(self.write_snapshot(snap))
                self.assertEqual(res.returncode, 0, res.stderr)
                out = json.loads(res.stdout)
                self.assertEqual(out["action"], "correct_pr")
                self.assertEqual(out["attempts_used"], 1)
                self.assertEqual(out["next_attempt"], 2)

    def test_conflicting_correction_input_heads_block_retry_but_legacy_outcomes_remain_valid(self):
        for input_head, expected in (
            ("b0", "pause"), ("duplicate", "pause"), ("b1", "correct_pr"), (None, "correct_pr")
        ):
            with self.subTest(input_head=input_head):
                snap = self.paused_after_one_reservation(1)
                comments = snap["tickets"][1]["comments"]
                outcome = next(c for c in comments if c["kind"] == "correction_outcome")
                if input_head is None:
                    del outcome["input_head"]
                elif input_head == "duplicate":
                    comments.append(dict(outcome, id="c-out-1-copy", input_head="b0"))
                else:
                    outcome["input_head"] = input_head
                res = self.run_planner(self.write_snapshot(snap))
                self.assertEqual(res.returncode, 0, res.stderr)
                out = json.loads(res.stdout)
                self.assertEqual(out["action"], expected)
                self.assertEqual(out["attempts_used"], 1)
                if expected == "pause":
                    self.assertEqual(out["reason"], "conflicting_orchestration_records")
                    self.assertIn("input_head", " ".join(out["evidence"]))
                    self.assertIsNone(out["next_attempt"])
                else:
                    self.assertEqual(out["next_attempt"], 2)

    def test_outcome_must_match_the_reserved_pr_even_with_duplicate_reports(self):
        for reported_pr, duplicate, expected in (
            ("#102", False, "pause"),
            ("#102", True, "pause"),
            ("#109", True, "pause"),
            ("#105", True, "correct_pr"),
        ):
            with self.subTest(reported_pr=reported_pr, duplicate=duplicate):
                snap = self.load_fixture("two-corrections-exhausted.json")
                ticket = snap["tickets"][1]
                pr = ticket["linked_prs"][0]
                pr["head"] = pr["ci"]["head"] = "b1"
                if reported_pr != pr["id"]:
                    ticket["linked_prs"].append({
                        "id": reported_pr, "state": "closed", "base": "master", "merged": False, "head": "b2",
                    })
                ticket["comments"] = [
                    c for c in ticket["comments"] if c["id"] in ("c-v-b1", "c-res-1", "c-out-1")
                ]
                outcome = next(c for c in ticket["comments"] if c["kind"] == "correction_outcome")
                if duplicate:
                    ticket["comments"].append(dict(outcome, id="c-out-1-copy"))
                outcome["pr"] = reported_pr

                res = self.run_planner(self.write_snapshot(snap))
                self.assertEqual(res.returncode, 0, res.stderr)
                out = json.loads(res.stdout)
                self.assertEqual(out["action"], expected)
                self.assertEqual(out["attempts_used"], 1)
                if expected == "pause":
                    self.assertEqual(out["reason"], "conflicting_orchestration_records")
                    self.assertEqual(out["pause_target"], "pr")
                    self.assertEqual((out["pr"], out["head"]), ("#105", "b1"))
                    self.assertIsNone(out["next_attempt"])
                    self.assertTrue(out["unlock_condition"])
                    self.assertTrue(any(pr["id"] in e and reported_pr in e for e in out["evidence"]))
                else:
                    self.assertEqual(out["next_attempt"], 2)

    def correction_snapshot(self, head="b1", pending=False):
        snap = self.load_fixture("two-corrections-exhausted.json")
        ticket = snap["tickets"][1]
        ticket["comments"] = [
            c for c in ticket["comments"] if c.get("attempt") == 1 or c.get("head") == head
        ]
        pr = ticket["linked_prs"][0]
        pr["head"] = pr["ci"]["head"] = head
        if pending:
            pr["merge_request"].update(
                pending=True, expected_head=head, attributable=True, cancelable=True, bound_to_head=True
            )
        ticket["linked_prs"].append({
            "id": "#106", "state": "closed", "base": "master", "merged": False, "head": "b2",
        })
        return snap

    def test_missing_correction_pr_preserves_attempt_and_blocks_retry_merge_and_wait(self):
        for value in ("omitted", None, "", "  "):
            for head, pending in (("b1", False), ("b2", False), ("b2", True)):
                with self.subTest(pr=value, head=head, pending=pending):
                    snap = self.correction_snapshot(head, pending)
                    for comment in snap["tickets"][1]["comments"]:
                        if comment.get("attempt") == 1:
                            if value == "omitted":
                                del comment["pr"]
                            else:
                                comment["pr"] = value
                    res = self.run_planner(self.write_snapshot(snap))
                    self.assertEqual(res.returncode, 0, res.stderr)
                    out = json.loads(res.stdout)
                    self.assertEqual(out["attempts_used"], 1)
                    self.assertEqual(out["action"], "cancel_pending_merge" if pending else "pause")
                    self.assertEqual((out["pr"], out["head"]), ("#105", head))
                    self.assertIsNone(out["next_attempt"])
                    if not pending:
                        self.assertIn("PR", " ".join(out["evidence"]))
                        self.assertTrue(out["unlock_condition"])

    def test_legacy_reservation_cannot_hide_conflicting_input_heads_in_duplicate_outcomes(self):
        for duplicate_head, expected in (("b1", "correct_pr"), ("other", "pause")):
            with self.subTest(duplicate_head=duplicate_head):
                snap = self.correction_snapshot()
                comments = snap["tickets"][1]["comments"]
                reservation = next(c for c in comments if c["kind"] == "correction_reservation")
                outcome = next(c for c in comments if c["kind"] == "correction_outcome")
                del reservation["input_head"]
                comments.append(dict(outcome, id="c-out-2-copy", input_head=duplicate_head))
                # The first report in canonical order is also missing its input.
                legacy = dict(outcome, id="c-out-0")
                del legacy["input_head"]
                comments.append(legacy)

                res = self.run_planner(self.write_snapshot(snap))
                self.assertEqual(res.returncode, 0, res.stderr)
                out = json.loads(res.stdout)
                self.assertEqual(out["action"], expected)
                self.assertEqual(out["attempts_used"], 1)
                self.assertEqual(out["next_attempt"], 2 if expected == "correct_pr" else None)
                if expected == "pause":
                    self.assertIn("input_head", " ".join(out["evidence"]))
                comments.reverse()
                self.assertEqual(self.run_planner(self.write_snapshot(snap)).stdout, res.stdout)

    def test_legacy_reservation_duplicate_keeps_the_confirmed_input(self):
        for interrupted, expected in ((False, "correct_pr"), (True, "pause")):
            with self.subTest(interrupted=interrupted):
                snap = self.correction_snapshot()
                ticket = snap["tickets"][1]
                reservation = next(c for c in ticket["comments"] if c["kind"] == "correction_reservation")
                legacy = dict(reservation, id="c-res-0")
                del legacy["input_head"]
                ticket["comments"].insert(0, legacy)
                if interrupted:
                    ticket["comments"] = [c for c in ticket["comments"] if c["kind"] != "correction_outcome"]
                res = self.run_planner(self.write_snapshot(snap))
                self.assertEqual(res.returncode, 0, res.stderr)
                out = json.loads(res.stdout)
                self.assertEqual(out["action"], expected)
                self.assertEqual(out["attempts_used"], 1)
                if interrupted:
                    self.assertEqual(out["reason"], "interrupted_attempt_without_result")

    def test_correction_outcome_needs_a_valid_disposition_to_resume(self):
        for disposition, expected in (
            ("omitted", "pause"), (None, "pause"), ("", "pause"), ("unknown", "pause"),
            ("blocked", "pause"), ("stale", "merge_pr"), ("success", "merge_pr"),
        ):
            with self.subTest(disposition=disposition):
                snap = self.correction_snapshot("b2")
                comments = snap["tickets"][1]["comments"]
                outcome = next(c for c in comments if c["kind"] == "correction_outcome")
                if disposition == "omitted":
                    del outcome["disposition"]
                else:
                    outcome["disposition"] = disposition
                res = self.run_planner(self.write_snapshot(snap))
                self.assertEqual(res.returncode, 0, res.stderr)
                out = json.loads(res.stdout)
                self.assertEqual(out["action"], expected)
                self.assertEqual(out["attempts_used"], 1)
                self.assertIsNone(out["next_attempt"])
                if disposition == "blocked":
                    self.assertEqual(out["reason"], "blocked_outcome_pending_pause")
                elif expected == "pause":
                    self.assertIn("disposition", " ".join(out["evidence"]))

    def test_only_a_successful_correction_requires_a_resulting_head(self):
        for disposition, value, expected in (
            ("success", "omitted", "pause"), ("success", None, "pause"), ("success", "  ", "pause"),
            ("stale", "omitted", "correct_pr"), ("blocked", "omitted", "pause"),
        ):
            with self.subTest(disposition=disposition, resulting_head=value):
                snap = self.correction_snapshot()
                comments = snap["tickets"][1]["comments"]
                outcome = next(c for c in comments if c["kind"] == "correction_outcome")
                outcome["disposition"] = disposition
                if value == "omitted":
                    del outcome["resulting_head"]
                else:
                    outcome["resulting_head"] = value
                res = self.run_planner(self.write_snapshot(snap))
                self.assertEqual(res.returncode, 0, res.stderr)
                out = json.loads(res.stdout)
                self.assertEqual(out["action"], expected)
                self.assertEqual(out["attempts_used"], 1)
                if disposition == "success":
                    self.assertIsNone(out["next_attempt"])
                    self.assertIn("resulting_head", " ".join(out["evidence"]))
                elif disposition == "blocked":
                    self.assertEqual(out["reason"], "blocked_outcome_pending_pause")

    def test_correction_requires_at_least_one_known_input_even_if_interrupted(self):
        for interrupted in (False, True):
            for pending in (False, True):
                with self.subTest(interrupted=interrupted, pending=pending):
                    snap = self.correction_snapshot("b2", pending)
                    ticket = snap["tickets"][1]
                    if interrupted:
                        ticket["comments"] = [c for c in ticket["comments"] if c["kind"] != "correction_outcome"]
                    for comment in ticket["comments"]:
                        if comment.get("attempt") == 1:
                            comment["input_head"] = "" if interrupted else None
                    res = self.run_planner(self.write_snapshot(snap))
                    self.assertEqual(res.returncode, 0, res.stderr)
                    out = json.loads(res.stdout)
                    self.assertEqual(out["action"], "cancel_pending_merge" if pending else "pause")
                    self.assertEqual(out["attempts_used"], 1)
                    self.assertIsNone(out["next_attempt"])
                    if not pending:
                        self.assertIn("input_head", " ".join(out["evidence"]))

    def test_interrupted_correction_requires_movement_on_the_reserved_pr(self):
        for reserved_pr, pending, expected in (
            ("#105", False, "merge_pr"), ("#106", False, "pause"),
            ("#105", True, "wait_for_merge"), ("#106", True, "cancel_pending_merge"),
        ):
            with self.subTest(reserved_pr=reserved_pr, pending=pending):
                snap = self.correction_snapshot("b2", pending)
                comments = snap["tickets"][1]["comments"]
                reservation = next(c for c in comments if c["kind"] == "correction_reservation")
                reservation["pr"] = reserved_pr
                # A third party cannot confirm the result of this reservation.
                outcome = next(c for c in comments if c["kind"] == "correction_outcome")
                outcome.update(author="someone-else", pr=reserved_pr)
                res = self.run_planner(self.write_snapshot(snap))
                self.assertEqual(res.returncode, 0, res.stderr)
                out = json.loads(res.stdout)
                self.assertEqual(out["action"], expected)
                self.assertEqual(out["attempts_used"], 1)
                self.assertEqual(out["pr"], "#105")
                self.assertIsNone(out["next_attempt"])

    def test_correction_conflict_pauses_on_ticket_without_one_identifiable_open_pr(self):
        for state in ("open", "closed"):
            with self.subTest(state=state):
                snap = self.paused_after_one_reservation(1)
                ticket = snap["tickets"][1]
                ticket["linked_prs"][0]["state"] = state
                ticket["linked_prs"].append({
                    "id": "#102", "state": state, "base": "master", "merged": False, "head": "b2",
                })
                outcome = next(c for c in ticket["comments"] if c["kind"] == "correction_outcome")
                outcome["pr"] = "#102"
                res = self.run_planner(self.write_snapshot(snap))
                self.assertEqual(res.returncode, 0, res.stderr)
                out = json.loads(res.stdout)
                self.assertEqual(out["action"], "pause")
                self.assertEqual(out["pause_target"], "ticket")
                self.assertEqual(out["ticket"], "#94")
                self.assertIsNone(out["pr"])
                self.assertIsNone(out["head"])
                self.assertEqual(out["attempts_used"], 1)
                self.assertIsNone(out["next_attempt"])

    def test_interrupted_second_attempt_that_pushed_b3_verifies_b3_keeping_two_attempts(self):
        snap = self.load_fixture("two-corrections-exhausted.json")
        # Remove c-v-b3 so b3 has not been verified yet after restart
        snap["tickets"][1]["comments"] = [
            c for c in snap["tickets"][1]["comments"] if c["id"] != "c-v-b3"
        ]
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "verify_pr")
        self.assertEqual(out["head"], "b3")
        self.assertEqual(out["attempts_used"], 2)

    def test_conflicting_records_pause_instead_of_assuming_zero_attempts(self):
        snap = self.load_fixture("resume-open-pr.json")
        snap["tickets"][1]["comments"] = [
            {
                "id": "c-res-1a",
                "author": "deliver-spec-bot",
                "spec": "#88",
                "ticket": "#94",
                "pr": "#105",
                "kind": "correction_reservation",
                "attempt": 1,
                "input_head": "b1",
                "evidence": "Reservation 1 on b1",
            },
            {
                "id": "c-res-1b",
                "author": "deliver-spec-bot",
                "spec": "#88",
                "ticket": "#94",
                "pr": "#105",
                "kind": "correction_reservation",
                "attempt": 1,
                "input_head": "b0",
                "evidence": "Conflicting reservation 1 on b0",
            },
        ]
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "pause")
        self.assertEqual(out["ticket"], "#94")
        self.assertEqual(out["reason"], "conflicting_orchestration_records")
        self.assertTrue(out["unlock_condition"])

    def test_unattributed_local_artifact_pauses_before_next_ticket(self):
        snap = self.base_healthy_snapshot()
        snap["local_state"]["pending_cleanup"] = [
            {
                "ticket": "#89",
                "pr": "#100",
                "branch": "feat/a",
                "head": "a1",
                "attributable": False,
                "local_branch_matches_merged_head": True,
                "worktree_clean": True,
            }
        ]
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "pause")
        self.assertEqual(out["ticket"], "#89")
        self.assertEqual(out["reason"], "unattributed_local_artifact")
        self.assertTrue(out["unlock_condition"])

    def test_human_readable_summary_output_and_read_only_guarantees(self):
        result = self.run_planner(FIXTURES / "resume-open-pr.json", as_json=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("action: verify_pr", result.stdout)
        self.assertIn("ticket: #94", result.stdout)
        self.assertIn("mode: read_only", result.stdout)
        self.assertIn("live_recheck_required: true", result.stdout)

        # Static audit: planner must not import network, subprocess, or file-mutation modules
        tree = ast.parse(PLANNER.read_text(encoding="utf-8"))
        forbidden_modules = {
            "urllib",
            "http",
            "socket",
            "subprocess",
            "shutil",
            "requests",
            "os",
        }
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported.add(alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        self.assertFalse(
            imported & forbidden_modules,
            f"Planner imported forbidden side-effect modules: {sorted(imported & forbidden_modules)}",
        )

    def test_verification_fail_and_ci_fail_propose_correct_pr_until_limit(self):
        snap = self.load_fixture("resume-open-pr.json")
        snap["tickets"][1]["comments"] = [
            {
                "id": "c-v-b1",
                "author": "deliver-spec-bot",
                "spec": "#88",
                "ticket": "#94",
                "pr": "#105",
                "kind": "verification",
                "head": "b1",
                "verdict": "FAIL",
                "verifier_isolated": True,
                "evidence": "A/B download failed on b1",
            }
        ]
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "correct_pr")
        self.assertEqual(out["next_attempt"], 1)
        self.assertEqual(out["attempts_used"], 0)
        self.assertEqual(out["reason"], "verification_failed")

        # After attempt 1 succeeds on b2 and verifies PASS, CI fails on b2 -> attempt 2
        snap["tickets"][1]["linked_prs"][0]["head"] = "b2"
        snap["tickets"][1]["linked_prs"][0]["ci"] = {"head": "b2", "status": "failed"}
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
                    "input_head": "b1",
                    "resulting_head": "b2",
                    "disposition": "success",
                },
                {
                    "id": "c-v-b2",
                    "author": "deliver-spec-bot",
                    "spec": "#88",
                    "ticket": "#94",
                    "pr": "#105",
                    "kind": "verification",
                    "head": "b2",
                    "verdict": "PASS",
                    "verifier_isolated": True,
                },
            ]
        )
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "correct_pr")
        self.assertEqual(out["next_attempt"], 2)
        self.assertEqual(out["attempts_used"], 1)
        self.assertEqual(out["reason"], "ci_failed_on_verified_head")

    def test_inconclusive_verification_and_missing_isolation_pause_without_correction(self):
        snap = self.load_fixture("resume-open-pr.json")
        snap["harness"]["verifier_isolation_available"] = False
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "pause")
        self.assertEqual(out["reason"], "verifier_isolation_unavailable")

        snap["harness"]["verifier_isolation_available"] = True
        snap["tickets"][1]["comments"] = [
            {
                "id": "c-v-inc",
                "author": "deliver-spec-bot",
                "spec": "#88",
                "ticket": "#94",
                "pr": "#105",
                "kind": "verification",
                "head": "b1",
                "verdict": "INCONCLUSIVE",
                "verifier_isolated": True,
                "evidence": "Missing A/B seed fixture",
            }
        ]
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "pause")
        self.assertEqual(out["reason"], "verification_inconclusive")
        self.assertEqual(out["attempts_used"], 0)

    def test_records_unreadable_and_invalid_snapshot_handling(self):
        snap = self.base_healthy_snapshot()
        snap["records_unreadable"] = True
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "pause")
        self.assertEqual(out["reason"], "orchestration_records_unreadable")

        bad = self.write_snapshot({"spec": ""})
        res = self.run_planner(bad)
        self.assertEqual(res.returncode, 1)
        self.assertIn("error:", res.stderr)

    def test_pending_merge_rechecks_harness_and_recorded_isolation(self):
        for isolation in (False, None, "absent", "unproven_verdict"):
            for cancelable in (True, False, None):
                with self.subTest(isolation=isolation, cancelable=cancelable):
                    snap = self.load_fixture("pending-merge-reconciliation.json")
                    ticket = snap["tickets"][1]
                    pr = ticket["linked_prs"][0]
                    pr["head"] = pr["ci"]["head"] = "b1"
                    pr["merge_request"]["cancelable"] = cancelable
                    if isolation == "unproven_verdict":
                        del ticket["comments"][1]["verifier_isolated"]
                    elif isolation == "absent":
                        del snap["harness"]["verifier_isolation_available"]
                    else:
                        snap["harness"]["verifier_isolation_available"] = isolation
                    res = self.run_planner(self.write_snapshot(snap))
                    self.assertEqual(res.returncode, 0, res.stderr)
                    out = json.loads(res.stdout)
                    self.assertEqual(out["action"], "cancel_pending_merge" if cancelable else "pause")
                    self.assertEqual(out["pr"], "#105")
                    self.assertIsNone(out["next_attempt"])
                    if not cancelable:
                        self.assertEqual(out["reason"], "uncancelable_pending_merge")
                        self.assertTrue(out["unlock_condition"])

    def test_pending_request_requires_a_matching_unresolved_intent_to_infer_ownership(self):
        for intent_head, resolved, current_head, expected in (
            ("b0", True, "b1", "pause"),
            ("b0", False, "b1", "pause"),
            ("b1", True, "b1", "pause"),
            ("b1", False, "b1", "cancel_pending_merge"),
            ("b1", False, "b2", "cancel_pending_merge"),
        ):
            with self.subTest(intent=intent_head, resolved=resolved, current=current_head):
                snap = self.load_fixture("pending-merge-reconciliation.json")
                snap["harness"]["verifier_isolation_available"] = False
                ticket = snap["tickets"][1]
                pr = ticket["linked_prs"][0]
                pr["head"] = pr["ci"]["head"] = current_head
                del pr["merge_request"]["attributable"]
                ticket["comments"][0].update(head=intent_head, resolved=resolved)
                res = self.run_planner(self.write_snapshot(snap))
                self.assertEqual(res.returncode, 0, res.stderr)
                out = json.loads(res.stdout)
                self.assertEqual(out["action"], expected)
                if expected == "pause":
                    self.assertEqual(out["reason"], "unattributable_pending_merge")
                    self.assertTrue(out["unlock_condition"])

    def test_pending_merge_without_a_pr_identifier_pauses_before_wait_or_cancel(self):
        for isolation in (True, False):
            with self.subTest(isolation=isolation):
                snap = self.load_fixture("pending-merge-reconciliation.json")
                snap["harness"]["verifier_isolation_available"] = isolation
                ticket = snap["tickets"][1]
                pr = ticket["linked_prs"][0]
                pr["head"] = pr["ci"]["head"] = "b1"
                del pr["id"], pr["merge_request"]["attributable"]
                for comment in ticket["comments"]:
                    del comment["pr"]
                res = self.run_planner(self.write_snapshot(snap))
                self.assertEqual(res.returncode, 0, res.stderr)
                out = json.loads(res.stdout)
                self.assertEqual(out["action"], "pause")
                self.assertEqual(out["pause_target"], "ticket")
                self.assertTrue(out["unlock_condition"])

    def test_matching_empty_heads_cannot_validate_a_pending_merge(self):
        snap = self.load_fixture("pending-merge-reconciliation.json")
        ticket = snap["tickets"][1]
        pr = ticket["linked_prs"][0]
        pr["head"] = pr["ci"]["head"] = pr["merge_request"]["expected_head"] = ""
        for comment in ticket["comments"]:
            comment["head"] = ""
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(json.loads(res.stdout)["action"], "cancel_pending_merge")

    def test_wait_for_merge_requires_explicit_consistent_head_binding(self):
        for request_flag, harness_flag, cancelable, expected in (
            ("absent", "absent", True, "cancel_pending_merge"),
            ("absent", "absent", False, "pause"),
            ("absent", None, True, "cancel_pending_merge"),
            (1, "absent", True, "cancel_pending_merge"),
            ("true", True, True, "cancel_pending_merge"),
            (True, False, True, "cancel_pending_merge"),
            (True, "absent", True, "wait_for_merge"),
            ("absent", True, True, "wait_for_merge"),
            (True, True, True, "wait_for_merge"),
        ):
            with self.subTest(request=request_flag, harness=harness_flag, cancelable=cancelable):
                snap = self.load_fixture("pending-merge-reconciliation.json")
                pr = snap["tickets"][1]["linked_prs"][0]
                pr["head"] = pr["ci"]["head"] = "b1"
                request = pr["merge_request"]
                request["cancelable"] = cancelable
                if request_flag == "absent":
                    del request["bound_to_head"]
                else:
                    request["bound_to_head"] = request_flag
                if harness_flag == "absent":
                    del snap["harness"]["deferred_merge_bound_to_head"]
                else:
                    snap["harness"]["deferred_merge_bound_to_head"] = harness_flag

                res = self.run_planner(self.write_snapshot(snap))
                self.assertEqual(res.returncode, 0, res.stderr)
                out = json.loads(res.stdout)
                self.assertEqual(out["action"], expected)
                self.assertIsNone(out["next_attempt"])
                if expected == "cancel_pending_merge":
                    self.assertEqual(out["reason"], "pending_merge_unbound_head")
                elif expected == "pause":
                    self.assertEqual(out["reason"], "uncancelable_pending_merge")

    def test_insufficient_budget_blocks_new_and_pending_merges(self):
        snap = self.load_fixture("pending-merge-reconciliation.json")
        pr = snap["tickets"][1]["linked_prs"][0]
        pr.update(head="b1", ci={"head": "b1", "status": "green"})
        snap["harness"]["budget_sufficient"] = False
        for pending, bound, expected in [(True, True, "cancel_pending_merge"), (False, True, "pause"),
                                         (False, False, "pause")]:
            with self.subTest(pending=pending, bound=bound):
                snap["harness"]["deferred_merge_bound_to_head"] = bound
                pr["merge_request"]["pending"] = pending
                out = json.loads(self.run_planner(self.write_snapshot(snap)).stdout)
                self.assertEqual(out["action"], expected)
                self.assertEqual(out["reason"], "insufficient_budget")

    def test_pending_merge_valid_waits_for_merge_and_rejects_wrong_base_or_unverified_link(self):
        snap = self.load_fixture("pending-merge-reconciliation.json")
        # Align head with merge_intent b1 and green CI on b1 -> wait_for_merge
        snap["tickets"][1]["linked_prs"][0]["head"] = "b1"
        snap["tickets"][1]["linked_prs"][0]["ci"] = {"head": "b1", "status": "green"}
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "wait_for_merge")
        self.assertEqual(out["ticket"], "#94")

        # Wrong base on pending merge must NOT wait_for_merge
        wrong_base = copy.deepcopy(snap)
        wrong_base["tickets"][1]["linked_prs"][0]["base"] = "develop"
        res = self.run_planner(self.write_snapshot(wrong_base))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "cancel_pending_merge")

        # Unverified link on pending merge must NOT wait_for_merge
        unverified = copy.deepcopy(snap)
        unverified["tickets"][1]["linked_prs"][0]["link_verified"] = False
        res = self.run_planner(self.write_snapshot(unverified))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "cancel_pending_merge")

        # Uncancelable pending merge pauses
        uncancelable = copy.deepcopy(snap)
        uncancelable["tickets"][1]["linked_prs"][0]["head"] = "b2"
        uncancelable["tickets"][1]["linked_prs"][0]["merge_request"]["cancelable"] = False
        res = self.run_planner(self.write_snapshot(uncancelable))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "pause")
        self.assertEqual(out["reason"], "uncancelable_pending_merge")

        # Unbound deferred pending merge cancels
        unbound = copy.deepcopy(snap)
        unbound["tickets"][1]["linked_prs"][0]["merge_request"]["bound_to_head"] = False
        res = self.run_planner(self.write_snapshot(unbound))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "cancel_pending_merge")
        self.assertEqual(out["reason"], "pending_merge_unbound_head")

    def test_per_ticket_records_unreadable_blocks_other_eligible_ticket(self):
        snap = self.base_healthy_snapshot()
        snap["tickets"][2]["dependencies"] = ["#89"]  # #96 is independently eligible
        snap["tickets"][1]["dependencies"] = ["#96"]  # #94 is blocked, but unreadable
        snap["tickets"][1]["records_unreadable"] = True
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "pause")
        self.assertEqual(out["ticket"], "#94")
        self.assertEqual(out["reason"], "orchestration_records_unreadable")

    def test_multiple_merge_intents_select_latest_by_id_not_lexicographical_head(self):
        snap = self.load_fixture("pending-merge-reconciliation.json")
        pr = snap["tickets"][1]["linked_prs"][0]
        pr["head"] = "01abcd"
        pr["merge_request"] = {"pending": True, "attributable": True, "cancelable": True}
        pr["ci"] = {"head": "01abcd", "status": "green"}
        snap["tickets"][1]["comments"] = [
            {
                "id": "c-1",
                "author": "deliver-spec-bot",
                "spec": "#88",
                "ticket": "#94",
                "pr": "#105",
                "kind": "merge_intent",
                "head": "ff0000",
            },
            {
                "id": "c-2",
                "author": "deliver-spec-bot",
                "spec": "#88",
                "ticket": "#94",
                "pr": "#105",
                "kind": "merge_intent",
                "head": "01abcd",
            },
            {
                "id": "c-v-2",
                "author": "deliver-spec-bot",
                "spec": "#88",
                "ticket": "#94",
                "pr": "#105",
                "kind": "verification",
                "head": "01abcd",
                "verdict": "PASS",
                "verifier_isolated": True,
            },
        ]
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "wait_for_merge")
        self.assertEqual(out["head"], "01abcd")

    def test_non_integer_attempt_reports_conflict_without_crashing(self):
        snap = self.load_fixture("resume-open-pr.json")
        snap["tickets"][1]["comments"] = [
            {
                "id": "c-bad-attempt",
                "author": "deliver-spec-bot",
                "spec": "#88",
                "ticket": "#94",
                "pr": "#105",
                "kind": "correction_reservation",
                "attempt": "bad",
                "input_head": "b1",
            }
        ]
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "pause")
        self.assertEqual(out["reason"], "conflicting_orchestration_records")

    def test_dirty_worktree_and_local_branch_mismatch_and_sync_base(self):
        snap = self.base_healthy_snapshot()
        snap["local_state"]["pending_cleanup"] = [
            {
                "ticket": "#89",
                "pr": "#100",
                "branch": "feat/a",
                "head": "a1",
                "attributable": True,
                "local_branch_matches_merged_head": True,
                "worktree_clean": False,
            }
        ]
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "pause")
        self.assertEqual(out["reason"], "dirty_local_worktree")

        snap["local_state"]["pending_cleanup"][0]["worktree_clean"] = True
        snap["local_state"]["pending_cleanup"][0]["local_branch_matches_merged_head"] = False
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "pause")
        self.assertEqual(out["reason"], "local_branch_mismatch")

        snap["local_state"]["pending_cleanup"] = []
        snap["local_state"]["base_synced_to_remote"] = False
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "sync_base")

        # Cleanup entry for an unmerged ticket pauses instead of cleaning
        snap["local_state"]["base_synced_to_remote"] = True
        snap["local_state"]["pending_cleanup"] = [
            {
                "ticket": "#94",
                "pr": "#105",
                "branch": "feat/b",
                "head": "b1",
                "attributable": True,
                "local_branch_matches_merged_head": True,
                "worktree_clean": True,
            }
        ]
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["action"], "pause")
        self.assertEqual(out["reason"], "cleanup_ticket_not_confirmed_merged")

    def test_interrupted_merge_on_now_blocked_ticket_pauses_deterministically(self):
        snap = self.load_fixture("pending-merge-reconciliation.json")
        # Pending merge was already canceled, interrupted before pause comment, ticket #94 is now blocked by #99
        snap["tickets"].append(
            {
                "id": "#99",
                "title": "New blocker",
                "state": "open",
                "dependencies": [],
                "linked_prs": [],
                "comments": [],
            }
        )
        snap["tickets"][1]["dependencies"].append("#99")
        snap["tickets"][1]["linked_prs"][0]["merge_request"]["pending"] = False
        # Add a second open PR and point merge_intent at #109 to verify PR/head match & order invariance
        snap["tickets"][1]["linked_prs"].append(
            {
                "id": "#109",
                "state": "open",
                "base": "master",
                "head": "b9",
                "merged": False,
                "link_verified": True,
            }
        )
        snap["tickets"][1]["comments"][0]["pr"] = "#109"
        snap["tickets"][1]["comments"][0]["head"] = "b9"

        res1 = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res1.returncode, 0, res1.stderr)
        out1 = json.loads(res1.stdout)
        self.assertEqual(out1["action"], "pause")
        self.assertEqual(out1["ticket"], "#94")
        self.assertEqual(out1["pr"], "#109")
        self.assertEqual(out1["head"], "b9")
        self.assertEqual(out1["reason"], "interrupted_merge_ticket_blocked")

        snap_rev = copy.deepcopy(snap)
        snap_rev["tickets"][1]["linked_prs"].reverse()
        res2 = self.run_planner(self.write_snapshot(snap_rev))
        self.assertEqual(res2.returncode, 0, res2.stderr)
        self.assertEqual(res1.stdout, res2.stdout)

    def test_blocking_notes_unknown_ci_unbound_deferred_merge_open_after_merge_and_stdin(self):
        # Ticket open after confirmed merge
        snap = self.load_fixture("resume-open-pr.json")
        snap["tickets"][1]["linked_prs"][0]["merged"] = True
        snap["tickets"][1]["linked_prs"][0]["state"] = "closed"
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(json.loads(res.stdout)["reason"], "ticket_open_after_confirmed_merge")

        # Blocking notes on PASS+NOTES
        snap = self.load_fixture("resume-open-pr.json")
        snap["tickets"][1]["comments"] = [
            {
                "id": "c-v-block",
                "author": "deliver-spec-bot",
                "spec": "#88",
                "ticket": "#94",
                "pr": "#105",
                "kind": "verification",
                "head": "b1",
                "verdict": "PASS+NOTES",
                "blocking_notes": True,
                "verifier_isolated": True,
            }
        ]
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(json.loads(res.stdout)["reason"], "verification_blocking_notes")

        # Unknown CI status pauses
        snap["tickets"][1]["comments"][0]["blocking_notes"] = False
        snap["tickets"][1]["linked_prs"][0]["ci"] = {"head": "b1", "status": "unknown"}
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(json.loads(res.stdout)["reason"], "ci_status_unknown")

        # Deferred merge not bound to head pauses
        snap["tickets"][1]["linked_prs"][0]["ci"] = {"head": "b1", "status": "green"}
        snap["harness"]["deferred_merge_bound_to_head"] = False
        res = self.run_planner(self.write_snapshot(snap))
        self.assertEqual(json.loads(res.stdout)["reason"], "deferred_merge_not_bound_to_head")

        # Stdin ('-') input works cleanly
        proc = subprocess.run(
            [sys.executable, str(PLANNER), "-", "--json"],
            input=json.dumps(self.load_fixture("resume-open-pr.json")),
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(json.loads(proc.stdout)["action"], "verify_pr")


if __name__ == "__main__":
    unittest.main()

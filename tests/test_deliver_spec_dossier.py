import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
CHECK = ROOT / ".agents/skills/deliver-spec/scripts/check_dossier.py"
FIXTURES = ROOT / "tests/fixtures/deliver-spec"


class DeliverSpecDossierTest(unittest.TestCase):
    def run_check(self, path, as_json=False):
        cmd = [sys.executable, str(CHECK), str(path)]
        if as_json:
            cmd.append("--json")
        return subprocess.run(
            cmd,
            cwd=ROOT,
            capture_output=True,
            text=True,
        )

    def write_case(self, data):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        target = Path(temp.name) / "dossier_case.json"
        target.write_text(json.dumps(data), encoding="utf-8")
        return target

    def load_fixture(self, name):
        return json.loads((FIXTURES / name).read_text(encoding="utf-8"))

    def correction_case(self):
        case = self.load_fixture("reviewer-unavailable-isolated-verifier.json")
        context = {key: case[key] for key in ("spec", "ticket", "pr")}
        parent = dict(context, id="p", author="deliver-spec-bot", stage="correction_outcome",
                      attempt=1, input_head="b1", head="b2", resulting_head="b2",
                      disposition="success", executed=True)
        child = dict(case["comments"][1], id="c", attempt=1, head="b2")
        case["current_head"] = "b2"
        case["comments"] = [parent, child]
        case["local_usage"] = {
            "p": dict(revision="b2", scope="exclusive", input_tokens=100, output_tokens=0),
            "c": dict(revision="b2", scope="exclusive", input_tokens=16, output_tokens=0, parent_id="p"),
        }
        return case

    def correction_metrics(self, case, entries, *, reconstructed=False):
        data = {key: case[key] for key in ("spec", "ticket", "pr", "orchestration_identities", "local_usage")
                if key in case}
        if reconstructed:
            # check_dossier already filters authorship and omits raw identities from its entries.
            data.pop("orchestration_identities")
        result = subprocess.run(
            [sys.executable, str(CHECK.with_name("summarize_metrics.py")),
             str(self.write_case(dict(data, entries=entries))), "--json"],
            cwd=ROOT, capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        metrics = json.loads(result.stdout)
        usage = metrics["execution_usage"]
        return (metrics["delivery_outcome"]["executed_corrections"]["numerator"],
                usage["executions"], usage["total_tokens"], usage["token_coverage"])

    def reconstructed_entries(self, case):
        result = self.run_check(self.write_case(case), as_json=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)["entries"]

    def test_correction_execution_usage_survives_dossier_reconstruction(self):
        for shape in ("canonical", "legacy_reservation", "legacy_outcome", "legacy_success"):
            with self.subTest(shape=shape):
                case = self.correction_case()
                parent = case["comments"][0]
                if shape != "canonical":
                    parent["legacy"] = True
                    parent.pop("input_head")
                if shape == "legacy_reservation":
                    parent.update(stage="correction_reservation", disposition="reserved",
                                  revision=parent.pop("head"))
                if shape == "legacy_outcome":
                    parent.pop("disposition")
                if shape == "legacy_success":
                    parent.pop("executed")
                expected = (1, 2, 116, "2/2")
                self.assertEqual(self.correction_metrics(case, case["comments"]), expected)
                entries = self.reconstructed_entries(case)
                self.assertEqual(self.correction_metrics(case, entries, reconstructed=True), expected)

    def test_resumed_outcome_retains_explicit_input_for_conflict_checks(self):
        case = self.correction_case()
        parent, child = case["comments"]
        legacy = {key: value for key, value in parent.items() if key not in ("input_head", "resulting_head")}
        legacy.update(id="q", legacy=True)
        case["local_usage"]["q"] = case["local_usage"]["p"]

        # An equivalent snapshot without an input must not replace the known input.
        no_input = {key: value for key, value in parent.items() if key != "input_head"}
        no_input["id"] = "no-input"
        for comments in ([parent, child], [no_input, parent, child], [parent, no_input, child]):
            checked = self.reconstructed_entries(dict(case, comments=comments))
            for replay, expected in [(legacy, (1, 2, 116, "2/2")),
                                     (dict(legacy, input_head="a0"), (0, 1, None, "0/1"))]:
                with self.subTest(order=[item["id"] for item in comments], replay=replay):
                    self.assertEqual(self.correction_metrics(case, [*comments, replay]), expected)
                    self.assertEqual(self.correction_metrics(case, [*checked, replay], reconstructed=True), expected)

    def test_resumed_reservation_retains_input_without_exposing_private_values(self):
        case = self.correction_case()
        parent, child = case["comments"]
        reservation = dict(parent, id="reserved", stage="correction_reservation", head="b1", disposition="reserved")
        reservation.pop("executed")
        reservation.pop("resulting_head")
        no_input = {key: value for key, value in reservation.items() if key != "input_head"}
        no_input["id"] = "no-input"
        entries = self.reconstructed_entries(dict(case, comments=[no_input, reservation, child]))
        self.assertEqual([entry["input_head"] for entry in entries if entry["stage"] == "correction_reservation"],
                         ["b1"])
        self.assertEqual(self.correction_metrics(case, [*entries, dict(parent, input_head="a0")],
                                                 reconstructed=True), (0, 1, None, "0/1"))

        for name in ("refs/heads/release_candidate/_next", "refs/heads/release/versão"):
            with self.subTest(ref=name):
                ref = dict(parent, input_head=name)
                entries = self.reconstructed_entries(dict(case, comments=[ref, child]))
                self.assertEqual(entries[0]["input_head"], name)
                self.assertEqual(self.correction_metrics(case, entries, reconstructed=True), (1, 2, 116, "2/2"))

        shorthand = "release/next"
        past_reservation = dict(reservation, input_head=shorthand)
        past_outcome = dict(parent, input_head=shorthand)
        checked = self.reconstructed_entries(dict(case, comments=[past_reservation, past_outcome, child]))
        self.assertEqual(self.correction_metrics(case, checked, reconstructed=True), (1, 2, 116, "2/2"))

        input_omitted = {key: value for key, value in parent.items() if key != "input_head"}
        input_omitted.update(id="q", legacy=True)
        for name in ("release/next", "release/with]bracket", "session-fixture", "测试@例子.测试",
                     "fixtures/private-session-id.txt", "/Users/fixture/notes",
                     "11111111-2222-3333-4444-555555555555"):
            with self.subTest(input=name):
                unshared = dict(parent, input_head=name)
                checked = self.reconstructed_entries(dict(case, comments=[unshared, child]))
                self.assertNotIn(name, json.dumps(checked, ensure_ascii=False))
                self.assertTrue(checked[0]["input_head_redacted"])
                expected = (1, 2, 116, "2/2")
                self.assertEqual(self.correction_metrics(case, [unshared, child]), expected)
                self.assertEqual(self.correction_metrics(case, checked, reconstructed=True), expected)
                self.assertEqual(self.correction_metrics(case, [*checked, input_omitted], reconstructed=True),
                                 expected)
                competitor = dict(input_omitted, input_head="a0")
                self.assertEqual(self.correction_metrics(case, [*checked, competitor], reconstructed=True),
                                 (0, 1, None, "0/1"))

    def test_dossier_correction_nonexecution_does_not_credit_child(self):
        for change in ({"disposition": "blocked"}, {"executed": False},
                       {"stage": "correction_reservation", "executed": False}):
            with self.subTest(change=change):
                case = self.correction_case()
                case["comments"][0].update(change)
                expected = (0, 1, None, "0/1")
                self.assertEqual(self.correction_metrics(case, case["comments"]), expected)
                entries = self.reconstructed_entries(case)
                self.assertEqual(self.correction_metrics(case, entries, reconstructed=True), expected)

    def test_dossier_correction_conflicting_event_does_not_credit_tree(self):
        for reverse in (False, True):
            for changes in ({"resulting_head": "b3"}, {"id": "q", "resulting_head": "b3"},
                            {"id": "q", "disposition": "blocked"}, {"id": "q", "executed": False},
                            {"id": "q", "input_head": "b0"},
                            {"id": "q", "legacy": True, "head": "b3", "input_head": None,
                             "resulting_head": None},
                            {"id": "q", "stage": "correction_reservation", "input_head": "b0",
                             "disposition": "reserved", "executed": False, "resulting_head": None},
                            {"author": "outsider"}, {"pr": "#999"}):
                with self.subTest(reverse=reverse, changes=changes):
                    case = self.correction_case()
                    case["comments"].insert(1, dict(case["comments"][0], **changes))
                    if reverse:
                        case["comments"].reverse()
                    entries = self.reconstructed_entries(case)
                    bound = [entry for entry in entries
                             if entry["id"] == "p" or "p" in entry["duplicate_ids"]]
                    self.assertTrue(bound)
                    self.assertTrue(all(entry.get("ambiguous_binding") is True for entry in bound))
                    self.assertEqual(self.correction_metrics(case, entries, reconstructed=True),
                                     (0, 1, None, "0/1"))

    def test_reconstructed_blocked_reservation_does_not_override_disposition(self):
        case = self.correction_case()
        case["comments"][0].update(stage="correction_reservation", disposition="blocked")
        entries = self.reconstructed_entries(case)
        self.assertEqual(self.correction_metrics(case, entries, reconstructed=True), (0, 1, None, "0/1"))

    def test_correction_reconstruction_omits_raw_identity_and_private_revision_metadata(self):
        case = self.correction_case()
        case["orchestration_identities"].append("agent@example.invalid")
        case["comments"][0].update(author="agent@example.invalid",
                                   input_head="/Users/fixture/private-project",
                                   resulting_head="agent@example.invalid")
        for result in ("agent@example.invalid", "cafef00d-dead-beef-cafe-cafebad00000"):
            with self.subTest(result=result):
                case["comments"][0]["resulting_head"] = result
                serialized = json.dumps(self.reconstructed_entries(case))
                self.assertNotIn(result, serialized)
                self.assertNotIn("agent@example.invalid", serialized)
                self.assertNotIn("/Users/fixture/private-project", serialized)

    def test_reviewer_unavailable_with_isolated_verifier_available_is_eligible(self):
        result = self.run_check(FIXTURES / "reviewer-unavailable-isolated-verifier.json", as_json=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["merge_gate"], "eligible_for_merge_gate")
        self.assertEqual(payload["review_modalities"]["declared_self_review"], 1)
        self.assertEqual(payload["review_modalities"]["independent_review"], 0)
        self.assertEqual(payload["review_modalities"]["unavailable"], 0)
        self.assertEqual(len(payload["entries"]), 2)
        review_entry = payload["entries"][0]
        self.assertEqual(review_entry["stage"], "delivery_review")
        self.assertEqual(review_entry["review_modality"], "declared_self_review")
        self.assertIn("independent_reviewer_unavailable", review_entry["gaps"])
        verify_entry = payload["entries"][1]
        self.assertEqual(verify_entry["stage"], "verification")
        self.assertTrue(verify_entry["verifier_isolated"])
        self.assertEqual(verify_entry["verdict"], "PASS")

    def test_review_modality_unavailable_with_isolated_verifier_records_gap_and_allows_gate(self):
        data = self.load_fixture("reviewer-unavailable-isolated-verifier.json")
        data["comments"][0]["review_modality"] = "unavailable"
        data["comments"][0]["findings"] = []
        data["comments"][0]["disposition"] = "review_not_available"
        data["comments"][0]["gaps"] = ["review_information_unavailable"]
        path = self.write_case(data)
        result = self.run_check(path, as_json=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["merge_gate"], "eligible_for_merge_gate")
        self.assertEqual(payload["review_modalities"]["unavailable"], 1)

    def test_verifier_isolation_unavailable_pauses_before_merge_even_with_self_review(self):
        result = self.run_check(FIXTURES / "verifier-isolation-unavailable.json", as_json=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["merge_gate"], "pause_before_merge")
        self.assertEqual(payload["merge_gate_reason"], "verifier_isolation_unavailable")
        self.assertFalse(payload["verifier_isolation_available"])

    def test_verifier_isolation_unavailable_pauses_even_with_independent_review_and_unisolated_verify(self):
        data = self.load_fixture("verifier-isolation-unavailable.json")
        data["harness"]["independent_reviewer_available"] = True
        data["comments"][0]["review_modality"] = "independent_review"
        data["comments"][0]["gaps"] = ["verifier_isolation_unavailable"]
        data["comments"].append(
            {
                "id": "c-verify-unisolated",
                "author": "deliver-spec-bot",
                "spec": "#88",
                "ticket": "#93",
                "pr": "#104",
                "stage": "verification",
                "attempt": 0,
                "base": "9bb6575",
                "head": "b1",
                "verifier_isolated": False,
                "verdict": "PASS",
                "criteria": ["AB report download"],
                "evidence": "Ran in same session as author",
                "gaps": ["verifier_not_isolated"],
                "limits": ["harness_lacks_session_isolation"],
            }
        )
        path = self.write_case(data)
        result = self.run_check(path, as_json=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["merge_gate"], "pause_before_merge")
        self.assertEqual(payload["merge_gate_reason"], "verifier_isolation_unavailable")

    def test_head_change_preserves_history_legacy_gaps_deduplication_and_attribution(self):
        result = self.run_check(FIXTURES / "head-change-history-and-legacy.json", as_json=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["merge_gate"], "eligible_for_merge_gate")
        self.assertEqual(payload["counts"]["deduplicated"], 1)
        self.assertEqual(payload["counts"]["ignored_unattributed"], 1)
        self.assertEqual(payload["counts"]["legacy"], 1)
        self.assertEqual(payload["counts"]["historical"], 3)
        self.assertEqual(payload["counts"]["current"], 2)

        by_id = {entry["id"]: entry for entry in payload["entries"]}
        self.assertNotIn("c-untrusted-comment", by_id)
        self.assertNotIn("c-review-b1-dup", by_id)

        legacy = by_id["c-legacy-b0"]
        self.assertTrue(legacy["legacy"])
        self.assertTrue(legacy["historical"])
        self.assertEqual(legacy["review_modality"], "unavailable")
        self.assertIn("legacy_missing:review_modality", legacy["gaps"])
        self.assertIn("legacy_missing:base", legacy["gaps"])
        self.assertIn("legacy_missing:criteria", legacy["gaps"])
        self.assertIn("legacy_missing:limits", legacy["gaps"])

        b1_review = by_id["c-review-b1"]
        self.assertTrue(b1_review["historical"])
        self.assertEqual(b1_review["duplicate_ids"], ["c-review-b1-dup"])

        b1_verify = by_id["c-verify-b1"]
        self.assertTrue(b1_verify["historical"])
        self.assertEqual(b1_verify["verdict"], "FAIL")

        b2_review = by_id["c-review-b2"]
        self.assertFalse(b2_review["historical"])
        self.assertEqual(b2_review["review_modality"], "independent_review")

        b2_verify = by_id["c-verify-b2"]
        self.assertFalse(b2_verify["historical"])
        self.assertEqual(b2_verify["verdict"], "PASS")

    def test_head_change_with_verifier_isolation_unavailable_still_pauses_and_keeps_history(self):
        data = self.load_fixture("head-change-history-and-legacy.json")
        data["harness"]["verifier_isolation_available"] = False
        data["comments"] = [c for c in data["comments"] if c["id"] != "c-verify-b2"]
        path = self.write_case(data)
        result = self.run_check(path, as_json=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["merge_gate"], "pause_before_merge")
        self.assertEqual(payload["merge_gate_reason"], "verifier_isolation_unavailable")
        self.assertEqual(payload["counts"]["historical"], 3)
        self.assertEqual(payload["counts"]["current"], 1)

    def test_self_review_without_verification_awaits_isolated_verification(self):
        data = self.load_fixture("reviewer-unavailable-isolated-verifier.json")
        data["comments"] = [data["comments"][0]]
        path = self.write_case(data)
        result = self.run_check(path, as_json=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["merge_gate"], "await_isolated_verification")

    def test_non_legacy_delivery_review_missing_required_fields_is_rejected(self):
        data = self.load_fixture("reviewer-unavailable-isolated-verifier.json")
        del data["comments"][0]["criteria"]
        del data["comments"][0]["base"]
        data["comments"][0]["gaps"] = []
        data["comments"][0]["limits"] = []
        path = self.write_case(data)
        result = self.run_check(path)
        self.assertEqual(result.returncode, 1)
        self.assertIn("criteria", result.stderr)
        self.assertIn("base", result.stderr)
        self.assertIn("declared_self_review", result.stderr)

    def test_invalid_review_modality_is_rejected(self):
        data = self.load_fixture("reviewer-unavailable-isolated-verifier.json")
        data["comments"][0]["review_modality"] = "quick_glance"
        path = self.write_case(data)
        result = self.run_check(path)
        self.assertEqual(result.returncode, 1)
        self.assertIn("review_modality", result.stderr)

    def test_private_logs_and_secrets_in_comments_are_rejected(self):
        for bad_value in [
            "Uploaded raw log from /Users/alice/.gemini/brain/123/transcript.jsonl",
            "Token leaked: ghp_1234567890abcdef1234567890",
            "-----BEGIN PRIVATE KEY-----",
        ]:
            data = self.load_fixture("reviewer-unavailable-isolated-verifier.json")
            data["comments"][0]["findings"] = [bad_value]
            path = self.write_case(data)
            result = self.run_check(path)
            self.assertEqual(result.returncode, 1, f"Expected rejection for: {bad_value}")
            self.assertIn("private", result.stderr.lower())

    def test_handoff_scope_escalation_or_comment_source_or_private_history_is_rejected(self):
        base_data = self.load_fixture("head-change-history-and-legacy.json")

        escalated = copy.deepcopy(base_data)
        escalated["handoffs"][1]["permitted_actions"].append("apply_learning_proposals")
        result = self.run_check(self.write_case(escalated))
        self.assertEqual(result.returncode, 1)
        self.assertIn("handoffs[1].permitted_actions: unauthorized actions", result.stderr)
        self.assertNotIn("apply_learning_proposals", result.stderr)

        dropped_limit = copy.deepcopy(base_data)
        dropped_limit["handoffs"][0]["limits"] = ["no_learning_writes"]
        result = self.run_check(self.write_case(dropped_limit))
        self.assertEqual(result.returncode, 1)
        self.assertIn("handoffs[0].limits: dropped required authorized limits", result.stderr)
        self.assertNotIn("no_external_services", result.stderr)

        from_comment = copy.deepcopy(base_data)
        from_comment["handoffs"][1]["scope_source"] = "pr_comment"
        result = self.run_check(self.write_case(from_comment))
        self.assertEqual(result.returncode, 1)
        self.assertIn("scope_source", result.stderr)

        private_hist = copy.deepcopy(base_data)
        private_hist["handoffs"][0]["includes_private_history"] = True
        result = self.run_check(self.write_case(private_hist))
        self.assertEqual(result.returncode, 1)
        self.assertIn("private", result.stderr.lower())

        wrong_pr = copy.deepcopy(base_data)
        wrong_pr["handoffs"][1]["pr"] = "#999"
        result = self.run_check(self.write_case(wrong_pr))
        self.assertEqual(result.returncode, 1)
        self.assertIn("handoffs[1].pr: must match authorized PR", result.stderr)
        self.assertNotIn("#999", result.stderr)

    def test_human_readable_summary_output(self):
        result = self.run_check(FIXTURES / "head-change-history-and-legacy.json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("spec: #88 ticket: #93 pr: #104 current_head: b2", result.stdout)
        self.assertIn("deduplicated=1", result.stdout)
        self.assertIn("ignored_unattributed=1", result.stdout)
        self.assertIn("merge_gate: eligible_for_merge_gate", result.stdout)

    def test_verification_fail_inconclusive_and_blocking_notes_gates(self):
        for verdict, blocking, expected_gate in [
            ("FAIL", False, "requires_correction"),
            ("INCONCLUSIVE", False, "pause_before_merge"),
            ("PASS+NOTES", True, "pause_before_merge"),
            ("PASS+NOTES", False, "eligible_for_merge_gate"),
        ]:
            data = self.load_fixture("reviewer-unavailable-isolated-verifier.json")
            data["comments"][1]["verdict"] = verdict
            data["comments"][1]["blocking_notes"] = blocking
            path = self.write_case(data)
            result = self.run_check(path, as_json=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            payload = json.loads(result.stdout)
            self.assertEqual(payload["merge_gate"], expected_gate)

    def test_legacy_verification_record_preserves_explicit_gaps_and_does_not_satisfy_gate(self):
        data = self.load_fixture("reviewer-unavailable-isolated-verifier.json")
        data["comments"] = [
            data["comments"][0],
            {
                "id": "c-legacy-verify-b1",
                "author": "deliver-spec-bot",
                "spec": "#88",
                "ticket": "#93",
                "pr": "#104",
                "stage": "verification",
                "attempt": 0,
                "head": "b1",
                "legacy": True,
                "verdict": "PASS",
            },
        ]
        path = self.write_case(data)
        result = self.run_check(path, as_json=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["merge_gate"], "await_isolated_verification")
        self.assertEqual(payload["counts"]["legacy"], 1)
        legacy_verify = payload["entries"][1]
        self.assertTrue(legacy_verify["legacy"])
        self.assertIsNone(legacy_verify["verifier_isolated"])
        self.assertIn("legacy_missing:verifier_isolated", legacy_verify["gaps"])
        self.assertIn("legacy_missing:evidence", legacy_verify["gaps"])
        self.assertIn("legacy_missing:base", legacy_verify["gaps"])

    def test_other_orchestration_stages_and_mismatched_pr_attribution(self):
        data = self.load_fixture("head-change-history-and-legacy.json")
        data["comments"].extend(
            [
                {
                    "id": "c-reserve-1",
                    "author": "deliver-spec-bot",
                    "spec": "#88",
                    "ticket": "#93",
                    "pr": "#104",
                    "stage": "correction_reservation",
                    "attempt": 1,
                    "head": "b1",
                    "evidence": "Reserved attempt 1 after FAIL on b1",
                },
                {
                    "id": "c-wrong-pr",
                    "author": "deliver-spec-bot",
                    "spec": "#88",
                    "ticket": "#93",
                    "pr": "#999",
                    "stage": "merge_intent",
                    "attempt": 1,
                    "head": "b2",
                    "evidence": "Belongs to a different PR",
                },
            ]
        )
        path = self.write_case(data)
        result = self.run_check(path, as_json=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        by_id = {entry["id"]: entry for entry in payload["entries"]}
        self.assertIn("c-reserve-1", by_id)
        self.assertTrue(by_id["c-reserve-1"]["historical"])
        self.assertNotIn("c-wrong-pr", by_id)
        self.assertEqual(payload["counts"]["ignored_unattributed"], 2)


if __name__ == "__main__":
    unittest.main()

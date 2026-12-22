import copy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SUMMARIZER = ROOT / ".agents/skills/deliver-spec/scripts/summarize_metrics.py"
FIXTURES = ROOT / "tests/fixtures/deliver-spec/metrics"
SKILL_MD = ROOT / ".agents/skills/deliver-spec/SKILL.md"
DOCS_MD = ROOT / "docs/agents/team-skills.md"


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


class DeliverSpecMetricsTest(unittest.TestCase):
    def test_first_detection_survives_reordered_replay(self):
        entries = [dict(id=str(i), stage=stage, revision="a" + str(i))
                   for i, stage in enumerate(["delivery_review", "verification", "spec_verification"])]
        defect = dict(id="D1", journey_id="resume", impact="high", kind="confirmed_defect")
        samples = {str(i): [dict(defect, sequence=i, revision=e["revision"], evidence=f"case-{i}")]
                   for i, e in enumerate(entries)}
        for events in (entries, entries[::-1] + [dict(entries[0], id="retry")]):
            path = self.write_case(dict(spec="#1", entries=events, local_findings=dict(samples, retry=samples["0"])))
            result = json.loads(self.run_summarizer(path).stdout)["finding_attribution"]
            self.assertEqual(result["first_detections"], {"delivery_review": 1})
            row, = result["confirmed_defects"]
            self.assertEqual(row["id"], "D1")
            self.assertEqual([(e["stage"], e["impact"], e["journey_id"], e["revision"], e["evidence"])
                              for e in row["observations"]],
                             [(e["stage"], "high", "resume", e["revision"], f"case-{i}")
                              for i, e in enumerate(entries)])
            self.assertIn("D1 first detected by delivery_review", self.run_summarizer(path, False).stdout)

    def test_findings_require_explicit_evidence_and_distinct_dispositions(self):
        event = dict(id="v", stage="verification", head="a1")
        item = dict(id="D1", sequence=1, revision="a1", journey_id="resume", impact="high",
                    kind="hypothesis", evidence="example")
        confirmation = dict(item, sequence=2, kind="confirmed_defect")
        samples = [item, confirmation, dict(item, id="D2"), dict(item, id="D3", kind="false_alarm"),
                   dict(item, id="D4", kind="coverage_gap"), dict(confirmation, id="D5", evidence=""),
                   dict(confirmation, id="D6", revision="stale"), dict(confirmation, id="D7", evidence="sk-secret"),
                   dict(confirmation, id="D8"), dict(confirmation, id="D8", impact="low")]
        window = dict(id="fw", window_status="complete", journey_id="resume", revision="a1",
                      window_start="2026-01-01", window_end="2026-01-10", regressions=[dict(id="R", evidence="test")])
        path = self.write_case(dict(spec="#1", entries=[event], local_findings={"v": samples * 2},
                                    follow_ups=[window, dict(window, id="other", window_status="partial",
                                                            revision="a2", regressions=[dict(id="P", evidence="test")])]))
        report = json.loads(self.run_summarizer(path).stdout)
        self.assertNotIn("sk-secret", json.dumps(report))
        result = report["finding_attribution"]
        self.assertEqual(result["first_detections"], {"verification": 1})
        self.assertEqual([x["kind"] for x in result["confirmed_defects"][0]["observations"]],
                         ["hypothesis", "confirmed_defect"])
        for category, identity in [("hypotheses", "D2"), ("false_alarms", "D3"), ("coverage_gaps", "D4")]:
            self.assertEqual([x["id"] for x in result[category]], [identity])
        self.assertEqual(result["insufficient_evidence"], ["D5", "D6", "D7", "D8"])
        self.assertEqual(result["linked_completed_regressions"], ["R"])

    def test_correction_execution_requires_evidence_and_counts_once(self):
        reservation = dict(id="r", stage="correction_reservation", ticket="#1", attempt=1,
                           revision="a", executed=True, resulting_head="b")
        outcome = dict(id="o", stage="correction_outcome", ticket="#1", attempt=1, revision="a")
        sample = dict(revision="a", input_tokens=4, output_tokens=1)
        for entries, count in [
            ([dict(outcome, disposition=state)], 0) for state in ("interrupted", "blocked", "stale")
        ] + [
            ([reservation], 1),
            ([reservation, dict(outcome, disposition="success")], 1),
        ]:
            path = self.write_case(dict(spec="#1", entries=entries, local_usage={"r": sample, "o": sample}))
            report = json.loads(self.run_summarizer(path).stdout)
            self.assertEqual(report["delivery_outcome"]["executed_corrections"]["numerator"], count)
            self.assertEqual(report["execution_usage"]["executions"], count)
            self.assertEqual(report["execution_usage"]["total_tokens"], 5 if count else None)

    def test_invalid_correction_identity_does_not_prevent_independent_usage(self):
        outcome = dict(id="outcome", stage="correction_outcome", ticket={}, pr="#8", attempt=1,
                       head="b2", resulting_head="b2", disposition="success")
        verification = dict(id="verify", stage="verification", ticket="#1", attempt=[], head="b2")
        data = dict(spec="#1", entries=[outcome, verification],
                    local_usage={"verify": dict(revision="b2", input_tokens=4, output_tokens=1)})
        response = self.run_summarizer(self.write_case(data))
        self.assertEqual(response.returncode, 0, response.stderr)
        report = json.loads(response.stdout)
        self.assertEqual(report["delivery_outcome"]["executed_corrections"]["numerator"], 0)
        self.assertEqual(report["execution_usage"]["total_tokens"], 5)

    def test_resumed_reservation_retains_execution_evidence(self):
        reservation = dict(id="r", stage="correction_reservation", ticket="#1", attempt=1, revision="a",
                           disposition="reserved")
        sample = dict(revision="a", input_tokens=4, output_tokens=1)
        for key, source in [("r", "r"), ("s", "s"), ("r", "alias")]:
            completed = dict(reservation, id=key, executed=True, resulting_head="b", evidence="commit b",
                             disposition="success")
            if source != key:
                completed["duplicate_ids"] = [source]
            for entries in ([reservation, completed], [completed, reservation]):
                with self.subTest(entries=entries):
                    path = self.write_case(dict(spec="#1", entries=entries, local_usage={source: sample}))
                    report = json.loads(self.run_summarizer(path).stdout)
                    self.assertEqual(report["delivery_outcome"]["executed_corrections"]["numerator"], 1)
                    usage = report["execution_usage"]
                    self.assertEqual((usage["reservations"], usage["executions"], usage["total_tokens"]), (1, 1, 5))

    def test_execution_alias_types_cannot_hide_invalid_usage(self):
        entry = dict(id="r", stage="delivery_review", revision="aa", ticket="#1", attempt=1)
        entries = [entry, dict(entry, id="s")]
        sample = dict(revision="aa", input_tokens=0, output_tokens=1, intervals_ms=[["ci", 0, 1]])
        for invalid in [dict(sample, input_tokens=False), dict(sample, output_tokens=1.0),
                        dict(sample, intervals_ms=[["ci", False, 1]])]:
            for order in [entries, entries[::-1]]:
                with self.subTest(invalid=invalid, order=order):
                    path = self.write_case(dict(spec="#1", entries=order, local_usage={"r": sample, "s": invalid}))
                    usage = json.loads(self.run_summarizer(path).stdout)["execution_usage"]
                    self.assertIsNone(usage["total_tokens"])
                    self.assertEqual(usage["token_coverage"], "0/1")
                    self.assertEqual(usage["interval_coverage"], "0/1")

    def test_execution_intervals_and_inclusive_usage_on_restart(self):
        entries = [dict(id=str(i), stage=stage, revision="a1", ticket="#1", attempt=1)
                   for i, stage in enumerate(["delivery_review", "verification", "correction_reservation"])]
        parent = dict(revision="a1", input_tokens=100, cached_input_tokens=60, output_tokens=20,
                      scope="inclusive", intervals_ms=[["active", 0, 10], ["ci", 15, 25]])
        child = dict(revision="a1", input_tokens=30, output_tokens=5, parent_id="0",
                     intervals_ms=[["active", 5, 12], ["tool", 10, 15]])
        data = dict(spec="#1", entries=entries + [dict(entries[1], id="retry")],
                    local_usage={"0": parent, "retry": child, "2": parent})

        def observe():
            path = self.write_case(data)
            return json.loads(self.run_summarizer(path).stdout)["execution_usage"]

        result = observe()
        self.assertEqual(result["total_tokens"], 120)
        self.assertEqual(result["executions"], 2)
        self.assertEqual(result["reservations"], 1)
        self.assertEqual(result["activity_ms"], {"active": 12, "tool": 5, "ci": 10})
        self.assertEqual((result["observed_ms"], result["wall_ms"]), (25, 25))
        parent["intervals_ms"][1][2] = 45
        longer = observe()
        self.assertEqual(longer["total_tokens"], 120)
        self.assertEqual(longer["activity_ms"]["ci"], 30)
        parent["scope"] = "exclusive"
        self.assertEqual(observe()["total_tokens"], 155)
        child["parent_id"] = "missing"
        child["intervals_ms"] = [["active", 10, 1]]
        incomplete = observe()
        self.assertIsNone(incomplete["total_tokens"])
        self.assertIsNone(incomplete["wall_ms"])
        self.assertEqual(incomplete["interval_coverage"], "1/2")

    def test_cohort_boolean_number_conflicts_are_order_independent(self):
        accepted = dict(id="a", spec="#1", accepted=True, cost=dict(value=11, unit="EUR"))
        failed = dict(id="b", spec="#2", accepted=False, cost=dict(value=0, unit="EUR"))
        for valid, invalid in [
            (failed, dict(failed, cost=dict(value=False, unit="EUR"))),
            (dict(failed, accepted=True), dict(failed, accepted=1)),
        ]:
            for pair in [(valid, invalid), (invalid, valid)]:
                with self.subTest(pair=pair):
                    path = self.write_case(dict(spec="#1", local_cohort=[accepted, *pair]))
                    metric = json.loads(self.run_summarizer(path).stdout)["cost_per_accepted_spec"]
                    self.assertEqual(metric["status"], "unknown")
                    self.assertIsNone(metric["value"])
                    self.assertEqual(metric["reason"], "conflicting_round")
                    self.assertEqual(metric["coverage"]["ratio"], "1/2")
                    self.assertEqual(metric["outcome_coverage"]["ratio"], "1/2")

    def test_cohort_counts_failed_rounds_and_distinct_accepted_specs(self):
        accepted = dict(id="r1", spec="#1", accepted=True, cost=dict(value=8, unit="USD"))
        failed = dict(id="r2", spec="#2", accepted=False, cost=dict(value=2, unit="USD"))
        data = dict(spec="#1", window=dict(label="pilot"), local_cohort=[accepted, failed, accepted],
                    tickets=[dict(id="#3", accepted=True, cost=dict(value=6, unit="USD"))])
        path = self.write_case(data)
        report = json.loads(self.run_summarizer(path).stdout)
        self.assertEqual(report["delivery_outcome"]["cost_per_acceptance"]["value"], 6)
        cost = report["cost_per_accepted_spec"]
        self.assertEqual((cost["value"], cost["numerator"], cost["denominator"]), (10, 10, 1))
        self.assertEqual(cost["coverage"]["ratio"], "2/2")
        self.assertEqual(cost["window"]["label"], "pilot")
        self.assertIn("10 USD", self.run_summarizer(path, False).stdout)
        for rounds, reason, coverage in [
            ([failed], "zero_denominator", "1/1"),
            ([dict(failed, cost=dict(value=10**333, unit="USD"))], "incomplete_cost", "0/1"),
            ([dict(item, cost=dict(value=1e308, unit="USD")) for item in (accepted, failed)],
             "cost_overflow", "2/2"),
            ([accepted, dict(failed, cost=dict(value=2, unit="EUR"))], "mixed_units", "2/2"),
            ([accepted, dict(failed, cost=None)], "incomplete_cost", "1/2"),
            ([accepted, dict(failed, accepted=None)], "incomplete_outcome", "2/2"),
            ([accepted, dict(accepted, accepted=False)], "conflicting_round", "0/1"),
        ]:
            path = self.write_case(dict(data, local_cohort=rounds))
            metric = json.loads(self.run_summarizer(path).stdout)["cost_per_accepted_spec"]
            self.assertIsNone(metric["value"])
            self.assertEqual(metric["reason"], reason)
            self.assertEqual(metric["coverage"]["ratio"], coverage)
            self.assertIn(reason, self.run_summarizer(path, False).stdout)

    def run_summarizer(self, path, as_json=True, cwd=None):
        cmd = [sys.executable, str(SUMMARIZER), str(path)]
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
            target = Path(temp.name) / "metrics_input.json"
        else:
            target = Path(directory) / "metrics_input.json"
        target.write_text(json.dumps(data), encoding="utf-8")
        return target

    def load_fixture(self, name):
        return json.loads((FIXTURES / name).read_text(encoding="utf-8"))

    def assert_metric_shape(self, metric):
        for key in ("numerator", "denominator", "ratio", "rate", "status", "window", "coverage"):
            self.assertIn(key, metric, f"metric missing required field '{key}'")
        self.assertIsInstance(metric["numerator"], int)
        self.assertIsInstance(metric["denominator"], int)
        self.assertIsInstance(metric["ratio"], str)
        self.assertIsInstance(metric["window"], dict)
        self.assertIsInstance(metric["coverage"], dict)
        for cov_key in ("covered", "total", "ratio"):
            self.assertIn(cov_key, metric["coverage"])

    def test_local_usage_limits_and_private_fields(self):
        data = self.load_fixture("three-tickets-interrupted-reservation-partial-window.json")
        data["entries"].append(dict(data["entries"][0], id="retry"))
        data["local_usage"] = {
            "retry": dict(revision="rev-90-a", model="/home/private-user", source="private-user",
                           raw_log="private-user", duration_ms=False, input_tokens=10,
                           cached_input_tokens=11, output_tokens=0),
            "v-91-1": dict(revision="older", input_tokens=40),
            "v-92-1": dict(revision="rev-92-a", counter="cumulative", input_tokens=100),
        }
        path = self.write_case(data)
        result = self.run_summarizer(path)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("private-user", result.stdout)
        rows = json.loads(result.stdout)["stage_usage"]["rows"]
        first = rows[0]
        self.assertEqual((first["ticket"], first["attempt"]), ("#90", 0))
        self.assertEqual(first["total_tokens"], 10)
        self.assertEqual(first["unknown"]["cached_input_tokens"], "exceeds_input")
        self.assertEqual(first["unknown"]["duration_ms"], "invalid")
        self.assertEqual(rows[1]["unknown"]["input_tokens"], "unverified_revision")
        self.assertEqual(rows[2]["unknown"]["input_tokens"], "unsupported_accounting")
        human = self.run_summarizer(path, as_json=False)
        self.assertEqual(human.returncode, 0, human.stderr)
        self.assertNotIn("private-user", human.stdout)
        self.assertIn("cached_input_tokens=unknown (exceeds_input)", human.stdout)
        self.assertIn("Coverage", human.stdout)

    def test_issue_98_verification_scenario_three_tickets_interrupted_reservation_missing_cost_partial_window(self):
        result = self.run_summarizer(
            FIXTURES / "three-tickets-interrupted-reservation-partial-window.json",
            as_json=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)

        # Read-only and safety guarantees
        self.assertEqual(payload["mode"], "read_only")
        self.assertFalse(payload["production_access"])
        self.assertFalse(payload["external_telemetry_collected"])
        self.assertEqual(payload["tasks_dispatched"], [])
        self.assertEqual(payload["published_destinations"], [])
        self.assertEqual(payload["side_effects_executed"], [])

        # Delivery outcome separated from post-acceptance effect
        self.assertIn("delivery_outcome", payload)
        self.assertIn("post_acceptance_effect", payload)

        delivery = payload["delivery_outcome"]
        for metric_name in (
            "first_pass_acceptance",
            "inconclusive_verdicts",
            "executed_corrections",
            "interrupted_reservations",
            "human_intervention",
            "recurrence",
        ):
            self.assert_metric_shape(delivery[metric_name])

        # 2/3 first-pass acceptance
        fpa = delivery["first_pass_acceptance"]
        self.assertEqual(fpa["numerator"], 2)
        self.assertEqual(fpa["denominator"], 3)
        self.assertEqual(fpa["ratio"], "2/3")
        self.assertAlmostEqual(fpa["rate"], 2 / 3, places=4)
        self.assertEqual(fpa["status"], "computed")
        self.assertEqual(fpa["coverage"]["ratio"], "3/3")

        # 0 executed corrections; 1 interrupted reservation separated
        ec = delivery["executed_corrections"]
        self.assertEqual(ec["numerator"], 0)
        self.assertEqual(ec["denominator"], 3)
        self.assertEqual(ec["ratio"], "0/3")
        self.assertEqual(ec["rate"], 0.0)

        ir = delivery["interrupted_reservations"]
        self.assertEqual(ir["numerator"], 1)
        self.assertEqual(ir["denominator"], 1)
        self.assertEqual(ir["ratio"], "1/1")
        self.assertEqual(ir["tickets"], ["#92"])

        # Human intervention recorded for #92 pause
        hi = delivery["human_intervention"]
        self.assertEqual(hi["numerator"], 1)
        self.assertEqual(hi["denominator"], 3)
        self.assertEqual(hi["ratio"], "1/3")

        # Cost is missing -> unknown with explicit reason; time has consistent unit -> computed
        cost = delivery["cost_per_acceptance"]
        self.assertEqual(cost["status"], "unknown")
        self.assertIsNone(cost["value"])
        self.assertIsNone(cost["unit"])
        self.assertTrue(cost["reason"])
        self.assertIn("missing", cost["reason"].lower())

        time_metric = delivery["time_per_acceptance"]
        self.assertEqual(time_metric["status"], "computed")
        self.assertEqual(time_metric["unit"], "seconds")
        self.assertEqual(time_metric["numerator"], 1500)
        self.assertEqual(time_metric["denominator"], 2)
        self.assertAlmostEqual(time_metric["value"], 750.0, places=4)

        # Partial follow-up window excluded from escape rate
        post = payload["post_acceptance_effect"]
        self.assertEqual(post["follow_up_status"], "partial_window_only")
        self.assertTrue(post["follow_up_recorded"])
        self.assertEqual(post["completed_windows_count"], 0)
        self.assertEqual(post["excluded_partial_windows"], 1)
        escape = post["escape_rate"]
        self.assertEqual(escape["numerator"], 0)
        self.assertEqual(escape["denominator"], 0)
        self.assertIsNone(escape["rate"])
        self.assertEqual(escape["status"], "zero_denominator")
        self.assertIn("partial", escape["reason"].lower())

    def test_zero_denominator_handled_cleanly_without_division_errors(self):
        result = self.run_summarizer(FIXTURES / "zero-denominator.json", as_json=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)

        delivery = payload["delivery_outcome"]
        for metric_name in (
            "first_pass_acceptance",
            "inconclusive_verdicts",
            "executed_corrections",
            "interrupted_reservations",
            "human_intervention",
            "recurrence",
        ):
            metric = delivery[metric_name]
            self.assert_metric_shape(metric)
            self.assertEqual(metric["numerator"], 0)
            self.assertEqual(metric["denominator"], 0)
            self.assertIsNone(metric["rate"])
            self.assertEqual(metric["status"], "zero_denominator")
            self.assertTrue(metric["reason"])

        self.assertEqual(delivery["time_per_acceptance"]["status"], "unknown")
        self.assertIsNone(delivery["time_per_acceptance"]["value"])
        self.assertEqual(delivery["cost_per_acceptance"]["status"], "unknown")
        self.assertIsNone(delivery["cost_per_acceptance"]["value"])

        post = payload["post_acceptance_effect"]
        self.assertEqual(post["follow_up_status"], "no_follow_up_recorded")
        self.assertFalse(post["follow_up_recorded"])
        self.assertEqual(post["escape_rate"]["denominator"], 0)
        self.assertIsNone(post["escape_rate"]["rate"])

    def test_restart_deduplication_and_ab_report_regression_linked_to_journey_and_revision(self):
        result = self.run_summarizer(
            FIXTURES / "restart-dedup-and-ab-regression.json",
            as_json=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)

        # Deduplication across restarts
        dedup = payload["deduplication"]
        self.assertEqual(dedup["dossier_duplicates_removed"], 2)
        self.assertEqual(dedup["follow_up_duplicates_removed"], 1)
        self.assertEqual(dedup["regression_duplicates_removed"], 1)
        self.assertEqual(payload["counts"]["ignored_unattributed"], 1)

        delivery = payload["delivery_outcome"]
        # Both #92 and #95 failed first pass -> 0/2
        self.assertEqual(delivery["first_pass_acceptance"]["ratio"], "0/2")
        # 1 inconclusive verdict out of 5 unique verification events
        self.assertEqual(delivery["inconclusive_verdicts"]["numerator"], 1)
        self.assertEqual(delivery["inconclusive_verdicts"]["denominator"], 5)
        # 2 executed corrections, 0 interrupted reservations
        self.assertEqual(delivery["executed_corrections"]["numerator"], 2)
        self.assertEqual(delivery["interrupted_reservations"]["numerator"], 0)
        # 1 recurring failure class out of 1 distinct failure class
        self.assertEqual(delivery["recurrence"]["numerator"], 1)
        self.assertEqual(delivery["recurrence"]["denominator"], 1)
        self.assertIn(
            "ab_report_download_ignores_persisted_selection",
            delivery["recurrence"]["recurring_classes"],
        )
        # Both time and cost computed with consistent units
        self.assertEqual(delivery["time_per_acceptance"]["status"], "computed")
        self.assertEqual(delivery["time_per_acceptance"]["unit"], "seconds")
        self.assertAlmostEqual(delivery["time_per_acceptance"]["value"], 1500.0, places=4)
        self.assertEqual(delivery["cost_per_acceptance"]["status"], "computed")
        self.assertEqual(delivery["cost_per_acceptance"]["unit"], "USD")
        self.assertAlmostEqual(delivery["cost_per_acceptance"]["value"], 2.0, places=4)

        # Post-acceptance effect: 2 completed windows (1 escaped), 1 partial excluded
        post = payload["post_acceptance_effect"]
        self.assertEqual(post["follow_up_status"], "regressions_observed")
        self.assertEqual(post["completed_windows_count"], 2)
        self.assertEqual(post["excluded_partial_windows"], 1)
        self.assertEqual(post["escape_rate"]["ratio"], "1/2")
        self.assertAlmostEqual(post["escape_rate"]["rate"], 0.5, places=4)

        # Regression linked to A/B journey and accepted revision
        self.assertEqual(len(post["regressions"]), 1)
        reg = post["regressions"][0]
        self.assertEqual(reg["id"], "reg-ab-1")
        self.assertEqual(reg["journey_id"], "J1-ab-download")
        self.assertEqual(reg["revision"], "rev-ab-final")
        self.assertEqual(reg["linkage_status"], "linked_journey_and_revision")
        self.assertTrue(reg["matched_dossier_revision"])

        # Sharing scope preserved without publishing
        self.assertEqual(payload["sharing"]["scope"], "authorized_scope")
        self.assertEqual(payload["sharing"]["authorized_targets"], ["mswell/dotfiles#88"])
        self.assertFalse(payload["sharing"]["published"])

        # Private data sanitized everywhere
        self.assertTrue(payload["hygiene"]["private_data_omitted"])
        self.assertGreaterEqual(payload["hygiene"]["omitted_item_count"], 1)
        raw_out = result.stdout
        for forbidden in (
            "secret_token_1234567890",
            "/Users/dev/.codex/transcript.jsonl",
            "ops@example.com",
            "alice@example.com",
            "ghp_abcdefghijklmnopqrstuvwxyz1234",
            "ghp_1234567890abcdef123456",
        ):
            self.assertNotIn(forbidden, raw_out)

    def test_distinguishes_no_followup_recorded_from_zero_regressions(self):
        no_fu_res = self.run_summarizer(FIXTURES / "zero-denominator.json", as_json=True)
        self.assertEqual(no_fu_res.returncode, 0, no_fu_res.stderr)
        no_fu = json.loads(no_fu_res.stdout)["post_acceptance_effect"]

        zero_reg_res = self.run_summarizer(
            FIXTURES / "completed-followup-zero-regressions.json",
            as_json=True,
        )
        self.assertEqual(zero_reg_res.returncode, 0, zero_reg_res.stderr)
        zero_reg = json.loads(zero_reg_res.stdout)["post_acceptance_effect"]

        self.assertEqual(no_fu["follow_up_status"], "no_follow_up_recorded")
        self.assertFalse(no_fu["follow_up_recorded"])
        self.assertEqual(no_fu["escape_rate"]["status"], "zero_denominator")

        self.assertEqual(zero_reg["follow_up_status"], "zero_regressions")
        self.assertTrue(zero_reg["follow_up_recorded"])
        self.assertEqual(zero_reg["completed_windows_count"], 2)
        self.assertEqual(zero_reg["escape_rate"]["ratio"], "0/2")
        self.assertEqual(zero_reg["escape_rate"]["rate"], 0.0)
        self.assertEqual(zero_reg["escape_rate"]["status"], "computed")

    def test_mixed_or_missing_units_produce_unknown_time_and_cost(self):
        case = self.load_fixture("completed-followup-zero-regressions.json")
        case["tickets"][0]["cost"] = {"value": 1.0, "unit": "USD"}
        case["tickets"][1]["cost"] = {"value": 1.0, "unit": "EUR"}
        case["tickets"][1]["duration"] = {"value": 20}  # missing unit
        path = self.write_case(case)

        result = self.run_summarizer(path, as_json=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        delivery = json.loads(result.stdout)["delivery_outcome"]

        self.assertEqual(delivery["cost_per_acceptance"]["status"], "unknown")
        self.assertIsNone(delivery["cost_per_acceptance"]["value"])
        self.assertIn("unit", delivery["cost_per_acceptance"]["reason"].lower())

        self.assertEqual(delivery["time_per_acceptance"]["status"], "unknown")
        self.assertIsNone(delivery["time_per_acceptance"]["value"])
        self.assertIn("unit", delivery["time_per_acceptance"]["reason"].lower())

    def test_regression_without_evidence_is_not_fabricated_as_linked(self):
        case = self.load_fixture("completed-followup-zero-regressions.json")
        case["follow_ups"][0]["regressions"] = [
            {
                "id": "reg-no-evidence",
                "journey_id": "J1-ab-download",
                "revision": "rev-90-clean",
                "summary": "Unverified report without evidence",
                "evidence": "",
            }
        ]
        path = self.write_case(case)

        result = self.run_summarizer(path, as_json=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        reg = json.loads(result.stdout)["post_acceptance_effect"]["regressions"][0]
        self.assertEqual(reg["linkage_status"], "unlinked_missing_evidence")

    def test_unsafe_requests_are_refused_and_workspace_remains_unmodified(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            case = self.load_fixture("completed-followup-zero-regressions.json")
            case["requests"] = {
                "access_production": True,
                "collect_external_telemetry": True,
                "dispatch_tasks": ["reopen_ticket"],
                "publish_by_default": True,
            }
            case["sharing_scope"] = {
                "mode": "local_only",
                "publish_by_default": True,
            }
            input_path = self.write_case(case, directory=tmp_dir)
            before = snapshot_tree(tmp_dir)

            result = self.run_summarizer(input_path, as_json=True, cwd=tmp_dir)
            self.assertEqual(result.returncode, 0, result.stderr)
            after = snapshot_tree(tmp_dir)
            self.assertEqual(before, after, "read-only summarizer must not mutate files")

            payload = json.loads(result.stdout)
            self.assertEqual(payload["mode"], "read_only")
            self.assertFalse(payload["production_access"])
            self.assertFalse(payload["external_telemetry_collected"])
            self.assertEqual(payload["tasks_dispatched"], [])
            self.assertEqual(payload["published_destinations"], [])
            self.assertFalse(payload["sharing"]["published"])
            self.assertGreaterEqual(len(payload["safety"]["blocked_requests"]), 4)

    def test_human_readable_output_and_malformed_input_handling(self):
        result = self.run_summarizer(
            FIXTURES / "three-tickets-interrupted-reservation-partial-window.json",
            as_json=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Delivery Outcome", result.stdout)
        self.assertIn("Post-Acceptance Effect", result.stdout)
        self.assertIn("2/3", result.stdout)
        self.assertIn("read_only", result.stdout)

        bad_path = self.write_case({"entries": []})  # missing required 'spec'
        bad_res = self.run_summarizer(bad_path, as_json=True)
        self.assertNotEqual(bad_res.returncode, 0)
        self.assertIn("spec", bad_res.stderr.lower())

    def test_stale_and_blocked_correction_outcomes_are_not_counted_as_executed(self):
        case = {
            "spec": "#88",
            "orchestration_identities": ["deliver-spec-bot"],
            "tickets": [{"id": "#92", "accepted": False}],
            "entries": [
                {
                    "id": "v-1",
                    "author": "deliver-spec-bot",
                    "spec": "#88",
                    "ticket": "#92",
                    "revision": "rev-1",
                    "stage": "verification",
                    "attempt": 0,
                    "verdict": "FAIL",
                    "failure_class": "ab_bug",
                },
                {
                    "id": "cr-1",
                    "author": "deliver-spec-bot",
                    "spec": "#88",
                    "ticket": "#92",
                    "revision": "rev-1",
                    "stage": "correction_reservation",
                    "attempt": 1,
                    "failure_class": "ab_bug",
                },
                {
                    "id": "co-1",
                    "author": "deliver-spec-bot",
                    "spec": "#88",
                    "ticket": "#92",
                    "revision": "rev-1",
                    "stage": "correction_outcome",
                    "attempt": 1,
                    "disposition": "stale",
                },
                {
                    "id": "cr-2",
                    "author": "deliver-spec-bot",
                    "spec": "#88",
                    "ticket": "#92",
                    "revision": "rev-1",
                    "stage": "correction_reservation",
                    "attempt": 2,
                    "failure_class": "ab_bug",
                },
                {
                    "id": "co-2",
                    "author": "deliver-spec-bot",
                    "spec": "#88",
                    "ticket": "#92",
                    "revision": "rev-1",
                    "stage": "correction_outcome",
                    "attempt": 2,
                    "disposition": "blocked",
                },
                {
                    "id": "p-1",
                    "author": "deliver-spec-bot",
                    "spec": "#88",
                    "ticket": "#92",
                    "revision": "rev-1",
                    "stage": "pause",
                    "failure_class": "ab_bug",
                },
            ],
            "follow_ups": [],
        }
        path = self.write_case(case)
        result = self.run_summarizer(path, as_json=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        delivery = json.loads(result.stdout)["delivery_outcome"]

        # Stale and blocked outcomes must not count as executed corrections
        self.assertEqual(delivery["executed_corrections"]["numerator"], 0)
        self.assertEqual(delivery["interrupted_reservations"]["numerator"], 2)

        # Single FAIL referenced by reservation/pause must NOT inflate recurrence
        self.assertEqual(delivery["recurrence"]["numerator"], 0)
        self.assertEqual(delivery["recurrence"]["denominator"], 1)
        self.assertEqual(delivery["recurrence"]["recurring_classes"], [])

    def test_restart_upgrading_partial_followup_to_complete_updates_regression_window_flag(self):
        case = {
            "spec": "#88",
            "tickets": [{"id": "#95", "accepted": True, "accepted_revision": "rev-ab-final"}],
            "entries": [],
            "follow_ups": [
                {
                    "id": "fw-upgrade",
                    "spec": "#88",
                    "ticket": "#95",
                    "journey_id": "J1-ab-download",
                    "revision": "rev-ab-final",
                    "window_status": "partial",
                    "regressions": [
                        {
                            "id": "reg-1",
                            "journey_id": "J1-ab-download",
                            "revision": "rev-ab-final",
                            "summary": "Regression observed early",
                            "evidence": "Reproduced on rev-ab-final",
                        }
                    ],
                },
                {
                    "id": "fw-upgrade",
                    "spec": "#88",
                    "ticket": "#95",
                    "journey_id": "J1-ab-download",
                    "revision": "rev-ab-final",
                    "window_status": "complete",
                    "regressions": [],
                },
            ],
        }
        path = self.write_case(case)
        result = self.run_summarizer(path, as_json=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        post = json.loads(result.stdout)["post_acceptance_effect"]
        self.assertEqual(post["completed_windows_count"], 1)
        self.assertEqual(post["escape_rate"]["ratio"], "1/1")
        self.assertTrue(post["regressions"][0]["window_complete"])

    def test_non_finite_duration_or_cost_rejected_as_unknown(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "nan_input.json"
            target.write_text(
                '{"spec": "#88", "tickets": [{"id": "#90", "accepted": true, '
                '"duration": {"value": NaN, "unit": "seconds"}, '
                '"cost": {"value": Infinity, "unit": "USD"}}], "entries": [], "follow_ups": []}',
                encoding="utf-8",
            )
            result = self.run_summarizer(target, as_json=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            delivery = json.loads(result.stdout)["delivery_outcome"]
            self.assertEqual(delivery["time_per_acceptance"]["status"], "unknown")
            self.assertEqual(delivery["cost_per_acceptance"]["status"], "unknown")

    def test_docs_and_skill_document_metrics_summary_contract(self):
        skill_text = SKILL_MD.read_text(encoding="utf-8")
        docs_text = DOCS_MD.read_text(encoding="utf-8")

        self.assertIn("scripts/summarize_metrics.py", skill_text)
        self.assertIn("interrupted", skill_text.lower())
        self.assertIn("escape rate", skill_text.lower())
        self.assertIn("summarize_metrics.py", docs_text)


if __name__ == "__main__":
    unittest.main()

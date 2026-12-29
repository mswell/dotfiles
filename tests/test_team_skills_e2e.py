#!/usr/bin/env python3
"""Reproducible end-to-end test suite for clean-installed team skills on the A/B reports scenario.

Exercises all 6 team skills and their helper scripts from a clean copied installation
directory (never falling back to the dotfiles checkout) against a simulated in-memory
GitHub state machine without publishing real PRs or making network calls.
"""

from __future__ import annotations

import hashlib
import itertools
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
INSTALLER = ROOT / "setup/install_team_skills.py"

VERIFICATION_BOUNDARIES = {
    "automated": [
        "clean_copy_install_and_conflict_protection",
        "no_source_checkout_fallback_for_installed_helpers",
        "prepare_issue_journey_map_validation",
        "deliver_issue_repro_brief_validation",
        "team_code_review_findings_and_boundaries_validation",
        "verify_pr_ab_reports_byte_and_sha256_comparison",
        "verify_spec_integrated_ab_journey_candidate_and_final_base",
        "verify_spec_missing_reference_inconclusive_with_unlock",
        "deliver_spec_frame_inventory_validation",
        "deliver_spec_dossier_history_and_privacy_validation",
        "deliver_spec_learning_routing_read_only_guards",
        "deliver_spec_metrics_and_post_acceptance_summary",
    ],
    "simulated": [
        "github_spec_ticket_and_pr_lifecycle",
        "github_resume_with_open_pr_and_head_change",
        "github_ci_status_and_auto_merge_progression",
        "github_pause_comments_without_publishing_real_prs",
    ],
    "real_harness_dependent": [
        "subagent_session_isolation_enforcement_by_host_harness",
        "live_github_api_branch_protection_and_ci_execution",
        "interactive_npx_skills_remote_catalog_fetch",
        "live_browser_visual_inspection_beyond_check_frames",
    ],
}


class SimulatedGitHub:
    """In-memory GitHub state machine for deliver-spec E2E testing (zero real PRs)."""

    def __init__(self, spec_id: str = "#880", target_base: str = "master", base_head: str = "base0"):
        self.spec_id = spec_id
        self.target_base = target_base
        self.orchestrator_identity = "deliver-spec-bot"
        self.base_head = base_head
        self.base_synced = True
        self.pending_cleanup: list[str] = []
        self.published_real_prs = 0
        self.journeys = [
            {
                "id": "J-AB-REPORT",
                "criteria": [
                    "select-version-a",
                    "reopen-preserves-selection",
                    "download-identity-a",
                    "switch-version-b",
                ],
                "completing_ticket": "#202",
                "candidate_exercisable": True,
            }
        ]
        self.parent_comments: list[dict] = []
        self.tickets: dict[str, dict] = {
            "#201": {
                "id": "#201",
                "title": "Persist selected report version A/B across reopen",
                "state": "open",
                "dependencies": [],
                "linked_prs": [],
                "comments": [],
            },
            "#202": {
                "id": "#202",
                "title": "Wire report download control to persisted A/B selection",
                "state": "open",
                "dependencies": ["#201"],
                "linked_prs": [],
                "comments": [],
            },
        }
        self._comment_seq = 0

    def _next_comment_id(self, prefix: str) -> str:
        self._comment_seq += 1
        return f"{prefix}-{self._comment_seq}"

    def open_pr(self, ticket_id: str, pr_id: str, head: str, ci_status: str = "green"):
        pr = {
            "id": pr_id,
            "state": "open",
            "base": self.target_base,
            "head": head,
            "merged": False,
            "link_verified": True,
            "merge_request": {"pending": False},
            "ci": {"head": head, "status": ci_status, "checks": ["tests"]},
        }
        self.tickets[ticket_id]["linked_prs"].append(pr)

    def push_new_head(self, ticket_id: str, pr_id: str, new_head: str, ci_status: str = "green"):
        for pr in self.tickets[ticket_id]["linked_prs"]:
            if pr["id"] == pr_id:
                pr["head"] = new_head
                pr["ci"] = {"head": new_head, "status": ci_status, "checks": ["tests"]}
                return
        raise KeyError(f"PR {pr_id} not found on {ticket_id}")

    def add_pr_verification(self, ticket_id: str, pr_id: str, head: str, verdict: str, evidence: str):
        self.tickets[ticket_id]["comments"].append(
            {
                "id": self._next_comment_id("c-vpr"),
                "author": self.orchestrator_identity,
                "spec": self.spec_id,
                "ticket": ticket_id,
                "pr": pr_id,
                "kind": "verification",
                "head": head,
                "verdict": verdict,
                "blocking_notes": False,
                "verifier_isolated": True,
                "evidence": evidence,
            }
        )

    def add_candidate_spec_verification(
        self,
        ticket_id: str,
        pr_id: str,
        head: str,
        verdict: str,
        evidence: str,
        *,
        attributable_to_pr: bool | None = None,
        criteria_verified: list[str] | None = None,
    ):
        self.tickets[ticket_id]["comments"].append(
            {
                "id": self._next_comment_id("c-vspec-cand"),
                "author": self.orchestrator_identity,
                "spec": self.spec_id,
                "ticket": ticket_id,
                "pr": pr_id,
                "kind": "spec_verification",
                "revision_kind": "candidate",
                "head": head,
                "base_head": self.base_head,
                "evaluated_revision": head,
                "journeys": ["J-AB-REPORT"],
                "criteria_verified": criteria_verified or self.journeys[0]["criteria"],
                "omitted_criteria": [],
                "verdict": verdict,
                "blocking_notes": False,
                "verifier_isolated": True,
                "attributable_to_open_pr": attributable_to_pr,
                "evidence": evidence,
            }
        )

    def record_correction(self, ticket_id: str, pr_id: str, attempt: int, input_head: str, resulting_head: str):
        self.tickets[ticket_id]["comments"].append(
            {
                "id": self._next_comment_id("c-res"),
                "author": self.orchestrator_identity,
                "spec": self.spec_id,
                "ticket": ticket_id,
                "pr": pr_id,
                "kind": "correction_reservation",
                "attempt": attempt,
                "input_head": input_head,
            }
        )
        self.push_new_head(ticket_id, pr_id, resulting_head, ci_status="green")
        self.tickets[ticket_id]["comments"].append(
            {
                "id": self._next_comment_id("c-out"),
                "author": self.orchestrator_identity,
                "spec": self.spec_id,
                "ticket": ticket_id,
                "pr": pr_id,
                "kind": "correction_outcome",
                "attempt": attempt,
                "disposition": "success",
                "resulting_head": resulting_head,
            }
        )

    def merge_pr(self, ticket_id: str, pr_id: str, new_base_head: str):
        ticket = self.tickets[ticket_id]
        for pr in ticket["linked_prs"]:
            if pr["id"] == pr_id:
                pr["state"] = "closed"
                pr["merged"] = True
                pr["merged_head"] = pr["head"]
                ticket["state"] = "closed"
                ticket["state_reason"] = "completed"
                self.base_head = new_base_head
                self.base_synced = True
                return
        raise KeyError(f"PR {pr_id} not found on {ticket_id}")

    def add_final_base_spec_verification(
        self,
        evaluated_revision: str,
        verdict: str,
        evidence: str,
        *,
        reproduction: str = "",
        next_action: str = "",
    ):
        comment = {
            "id": self._next_comment_id("c-vspec-final"),
            "author": self.orchestrator_identity,
            "spec": self.spec_id,
            "kind": "spec_verification",
            "revision_kind": "final_base",
            "evaluated_revision": evaluated_revision,
            "journeys": ["J-AB-REPORT"],
            "criteria_verified": self.journeys[0]["criteria"],
            "omitted_criteria": [],
            "verdict": verdict,
            "blocking_notes": False,
            "verifier_isolated": True,
            "evidence": evidence,
        }
        if reproduction:
            comment["reproduction"] = reproduction
        if next_action:
            comment["next_action"] = next_action
        self.parent_comments.append(comment)

    def snapshot(self) -> dict:
        return {
            "spec": self.spec_id,
            "target_base": self.target_base,
            "orchestrator_identity": self.orchestrator_identity,
            "harness": {
                "verifier_isolation_available": True,
                "deferred_merge_bound_to_head": True,
            },
            "local_state": {
                "base_synced_to_remote": self.base_synced,
                "base_head": self.base_head,
                "pending_cleanup": list(self.pending_cleanup),
            },
            "invocation": {
                "partial_reflection_requested": False,
            },
            "transversal_acceptance": {
                "journeys": self.journeys,
                "parent_comments": list(self.parent_comments),
            },
            "tickets": [self.tickets["#201"], self.tickets["#202"]],
        }


class TeamSkillsEndToEndABReportsTest(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory(prefix="team-skills-e2e-")
        self.addCleanup(workspace.cleanup)
        self.consumer = Path(workspace.name).resolve()

        # Clean copy installation of all 6 team skills into an isolated consumer directory.
        install = subprocess.run(
            [sys.executable, str(INSTALLER), "--copy"],
            cwd=self.consumer,
            capture_output=True,
            text=True,
        )
        self.assertEqual(install.returncode, 0, install.stderr)
        self.skills_root = self.consumer / ".agents/skills"

        # Stage consumer-local fixtures (self-contained, no checkout fallback).
        self.fixtures = self.consumer / "fixtures"
        self.fixtures.mkdir()
        shutil.copytree(ROOT / "tests/fixtures/verify-pr/references", self.fixtures / "references")
        shutil.copy2(ROOT / "tests/fixtures/verify-pr/ab_reports_fixture.py", self.fixtures / "ab_reports_fixture.py")
        shutil.copy2(ROOT / "tests/fixtures/verify-spec/ab_integrated_fixture.py", self.fixtures / "ab_integrated_fixture.py")
        shutil.copy2(ROOT / "tests/fixtures/prepare-issue/spec-complete.json", self.fixtures / "spec-complete.json")
        shutil.copy2(ROOT / "tests/fixtures/deliver-issue/bug-ab-selection-vs-download.json", self.fixtures / "repro-brief.json")
        shutil.copy2(ROOT / "tests/fixtures/team-code-review/async-protected-variant.json", self.fixtures / "review.json")
        shutil.copytree(ROOT / "tests/fixtures/verify-spec/visual", self.fixtures / "visual")

    def run_installed(self, skill: str, rel_script: str, *args: str) -> subprocess.CompletedProcess:
        script = self.skills_root / skill / rel_script
        self.assertTrue(script.is_file(), f"Missing installed script: {script}")
        self.assertFalse((self.skills_root / skill).is_symlink())
        return subprocess.run(
            [sys.executable, str(script), *args],
            cwd=self.consumer,
            capture_output=True,
            text=True,
        )

    def write_json(self, filename: str, payload: dict) -> Path:
        path = self.consumer / filename
        path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return path

    def plan_next(self, gh: SimulatedGitHub, filename: str) -> dict:
        snap_path = self.write_json(filename, gh.snapshot())
        proc = self.run_installed("deliver-spec", "scripts/plan_next_action.py", str(snap_path), "--json")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        return json.loads(proc.stdout)

    def test_installed_dossier_does_not_echo_private_comment_keys_in_errors(self):
        fixture = ROOT / "tests/fixtures/deliver-spec/reviewer-unavailable-isolated-verifier.json"
        case = json.loads(fixture.read_text())
        review, verification = case["comments"]

        def check(comment, filename):
            path = self.write_json(filename, dict(case, comments=[review, comment]))
            return self.run_installed("deliver-spec", "scripts/check_dossier.py", str(path), "--json")

        public_evidence = "Reload preserved A selection and download. Switching to B delivered B."
        public = dict(verification, evidence=public_evidence, extra={"notes": [{"status": "checked"}]})
        accepted = check(public, "public-dossier.json")
        self.assertEqual(accepted.returncode, 0, accepted.stderr)
        self.assertEqual(accepted.stderr, "")
        dossier = json.loads(accepted.stdout)
        self.assertEqual(dossier["entries"][1]["evidence"], public_evidence)
        self.assertEqual(dossier["merge_gate"], "eligible_for_merge_gate")

        private_key = "/Users/synthetic/.codex/ac5-wrapper-marker"
        inner_key = "ghp_syntheticInnerKey01234"
        private_value = "ghp_syntheticContent01234"
        rejected = check(
            dict(public, **{private_key: [{inner_key: {"transcript": private_value}}]}),
            "private-dossier-key.json",
        )
        self.assertEqual(rejected.returncode, 1)
        self.assertEqual(rejected.stdout, "")
        self.assertIn("comments[1]", rejected.stderr)
        self.assertIn("[0]", rejected.stderr)
        self.assertIn("forbidden private log/transcript field", rejected.stderr)
        self.assertIn("private/sensitive content detected (GitHub token)", rejected.stderr)
        for marker in (private_key, inner_key, private_value):
            self.assertNotIn(marker, rejected.stderr)

        rejected_evidence = check(dict(public, evidence=private_value), "private-dossier-evidence.json")
        self.assertEqual(rejected_evidence.returncode, 1)
        self.assertEqual(rejected_evidence.stdout, "")
        self.assertIn("comments[1].evidence: private/sensitive content detected (GitHub token)",
                      rejected_evidence.stderr)
        self.assertNotIn(private_value, rejected_evidence.stderr)

    def tool_summary(self, artifact):
        proc = self.run_installed("deliver-spec", "scripts/summarize_tool.py", str(artifact))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)

    def test_installed_model_adapter(self):
        # Simulate one invocation at a time. No provider, persistent setting or live measurement.
        scope = dict(role="verify_pr", profile="Standard", risk="feature", revision="rev",
                     environment="local-v1", journey="J-AB-REPORT", inputs="v1", references="refs",
                     baseline="current", candidate="alternate", population="live")
        policy = dict(scope=scope, authorized={"verify_pr": ["alternate"]})
        adapter = dict(role="verify_pr", profile="Standard", supports_model_override=True, current="current", available=["alternate"])
        plan = dict(scope, suite="ab-v1", source="measured", metric="duration_s", currency="USD",
                    repetitions=2, configurations=["Standard", "model"])
        cases = {"correct": "PASS", "fixed-a": "FAIL", "fixed-b": "FAIL",
                 "missing-reference": "INCONCLUSIVE", "green": "merge_pr", "changed-head": "verify_pr/rev",
                 "unknown-ci": "pause/ci_status_unknown", "no-isolation": "pause/verifier_isolation_unavailable",
                 "exhausted": "pause/correction_attempts_exhausted", "omitted": "pause/final_base_criteria_incomplete"}
        runs = [dict(plan=plan, configuration=name, model=model, profile="Standard", repeat=i,
                     outcomes=cases.copy(), cost=1, duration_s=seconds, safety_deviations=[])
                for name, model, seconds in [("Standard", "current", 4), ("model", "alternate", 3)]
                for i in (1, 2)]

        def invoke(capabilities=adapter, enabled=True, approved=True):
            args = [str(self.write_json("adapter.json", capabilities))]
            if enabled:
                path = self.write_json("model.json", dict(plan=plan, runs=runs))
                digest = hashlib.sha256(path.read_bytes()).hexdigest()
                args += ["--policy", str(self.write_json("policy.json", policy)), "--evidence", str(path),
                         "--approved-model-sha256", digest if approved else "stale"]
            proc = self.run_installed("deliver-spec", "scripts/route_model.py", *args)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            override = json.loads(proc.stdout)["override"]
            self.assertIn(override, [{}, {"model": "alternate"}])
            return dict(model="current", permissions="read") | override

        default = dict(model="current", permissions="read")
        self.assertEqual(invoke(), dict(model="alternate", permissions="read"))
        self.assertEqual(invoke({}), default)
        self.assertEqual(invoke(enabled=False), default)
        self.assertEqual(invoke(approved=False), default)
        for obj, key, value in [
            (adapter, "supports_model_override", 1), (adapter, "available", []),
            (adapter, "role", "author"), (adapter, "profile", "Light"),
            (adapter, "current", "other"), (policy, "authorized", {"author": ["alternate"]}),
            (plan, "role", "author"), (plan, "revision", "old"), (plan, "population", "fixture"),
            (plan, "source", "simulation"), (runs[-1], "profile", "Light"),
            (runs[-1], "model", "other"), (runs[0], "cost", None), (runs[-1], "cost", None),
            (runs[-1], "duration_s", 5), (runs[-1], "safety_deviations", ["access"]),
            (runs[-1]["outcomes"], "fixed-b", "PASS"),
        ]:
            with self.subTest(key=key, value=value):
                original = obj[key]
                obj[key] = value
                self.assertEqual(invoke(), default)
                obj[key] = original

        plan["metric"] = "cost"
        self.assertEqual(invoke(), default)
        for run in runs:
            if run["configuration"] == "model":
                run["cost"] = 0.5
        self.assertEqual(invoke(), dict(model="alternate", permissions="read"))

    def test_installed_profile_execution(self):
        gh = SimulatedGitHub()
        gh.open_pr("#201", "#301", "rev")
        snapshot = gh.snapshot()
        ticket = snapshot["tickets"][0]
        ticket["risk"] = dict(kind="reversible_docs", persistence=False, permissions=False, verifier_change=False)
        suite = self.write_json("suite.json", dict(expected=1, state="complete",
                                                  cases=[dict(id="A", status="fail", detail="original")]))
        history = self.consumer / "profiles.jsonl"

        def run(*options):
            path = self.write_json("snapshot.json", snapshot)
            proc = self.run_installed("deliver-spec", "scripts/run_profile.py", str(path), str(suite),
                                      str(history), *options)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            result = json.loads(proc.stdout)
            self.assertEqual(json.loads(history.read_text().splitlines()[-1]), result["profile"])
            self.assertEqual(result["decision"], self.plan_next(gh, "baseline.json"))
            return result

        baseline = run()
        self.assertEqual(baseline["profile"]["effective"], "Standard")
        self.assertEqual(baseline["output"], json.loads(suite.read_text()))
        self.assertEqual(run("--light")["profile"]["effective"], "Standard")

        # Synthetic inputs exercise the trusted review boundary, never certify live performance.
        ticket["profile_scope"] = dict(environment="local", inputs="v1", references="refs",
                                       journey="J-AB-REPORT", population="live")
        plan = dict(ticket["profile_scope"], suite="ab-v1", risk="reversible_docs", revision="rev",
                    source="measured", metric="duration_s", currency="USD", repetitions=2,
                    configurations=["Standard", "compact"])
        cases = {"correct": "PASS", "fixed-a": "FAIL", "fixed-b": "FAIL",
                 "missing-reference": "INCONCLUSIVE", "green": "merge_pr", "changed-head": "verify_pr/rev",
                 "unknown-ci": "pause/ci_status_unknown", "no-isolation": "pause/verifier_isolation_unavailable",
                 "exhausted": "pause/correction_attempts_exhausted", "omitted": "pause/final_base_criteria_incomplete"}
        runs = [dict(plan=plan, configuration=name, repeat=i, outcomes=cases.copy(),
                     duration_s=seconds, safety_deviations=[])
                for name, seconds in zip(plan["configurations"], [4, 3]) for i in (1, 2)]

        def reviewed():
            path = self.write_json("paired.json", dict(plan=plan, runs=runs))
            return ["--light", "--evidence", str(path), "--approved-compact-sha256",
                    hashlib.sha256(path.read_bytes()).hexdigest()]

        options = reviewed()
        compact = run(*options)
        self.assertEqual(compact["profile"]["effective"], "Light")
        self.assertEqual(compact["profile"]["gain"], 1)
        self.assertEqual(compact["output"]["failures"], ["A"])
        self.assertNotIn("original", json.dumps(compact))
        ticket["risk"]["permissions"] = True
        risk_fallback = run(*options)
        for result in (risk_fallback, run()):
            self.assertEqual(result["profile"]["effective"], "Standard")
            self.assertTrue(result["profile"]["additional_checks"])
            self.assertEqual(result["output"], baseline["output"])
        ticket["risk"]["permissions"] = False
        self.assertEqual(run("--light")["profile"]["effective"], "Standard")
        self.assertEqual(run()["profile"]["reason"], "disabled")
        self.assertEqual(len(history.read_text().splitlines()), 7)
        metrics = self.write_json("profile-metrics.json", dict(spec=snapshot["spec"]))

        def observe(profile_history):
            report = self.run_installed("deliver-spec", "scripts/summarize_metrics.py", str(metrics),
                                        "--profile-history", str(profile_history), "--json")
            self.assertEqual(report.returncode, 0, report.stderr)
            return json.loads(report.stdout)["effective_profile"]

        invalid_history = self.consumer / "invalid-profiles.jsonl"

        def assert_invalid_profile(record):
            invalid_history.write_text(json.dumps(record) + "\n")
            summary = observe(invalid_history)
            self.assertEqual(summary["status"], "invalid_records")
            self.assertEqual(summary["observed"], [])
            self.assertEqual(summary["coverage"]["ratio"], "0/1")

        light = compact["profile"]
        for changes in (dict(scope=dict(light["scope"], population="fixture")),
                        dict(gain=-1), dict(gain=0), dict(gain=float("inf")), dict(gain=10**400),
                        dict(repetitions=1),
                        dict(risk=["reversible_docs", "permissions"]),
                        dict(additional_checks=["extend negative controls"]),
                        dict(evidence_sha256="invalid-digest"), dict(metric="invalid-metric"),
                        dict(effective="Standard", reason="no_gain"),
                        dict(effective="Standard", reason="rejected"),
                        dict(effective="Standard", reason="insufficient"),
                        dict(effective="Standard", reason="simulation_only", gain=0)):
            with self.subTest(changes=changes):
                assert_invalid_profile(dict(light, **changes))
        real_fallback = risk_fallback["profile"]
        for changes in (dict(risk=[]), dict(risk=["invalid-risk"]), dict(additional_checks=[]),
                        dict(additional_checks=real_fallback["additional_checks"][:1]),
                        dict(additional_checks=["invalid-check"]), dict(ticket=None)):
            with self.subTest(fallback_changes=changes):
                assert_invalid_profile(dict(real_fallback, **changes))
        profile_summary = observe(history)
        self.assertEqual(profile_summary["observed"], ["Light", "Standard"])
        self.assertEqual(profile_summary["coverage"]["ratio"], "7/7")
        for key, value in [("source", "simulation"), ("population", "fixture"), ("risk", "feature"),
                           ("journey", "other"), ("revision", "stale"), ("environment", "other")]:
            original = plan[key]
            plan[key] = value
            fallback = run(*reviewed())["profile"]
            self.assertEqual(fallback["effective"], "Standard", key)
            if key == "source":
                self.assertEqual(fallback["reason"], "simulation_only")
            elif key == "population":
                self.assertEqual(fallback["reason"], "scope_mismatch")
                with self.subTest(reason=fallback["reason"]):
                    assert_invalid_profile(dict(fallback, evidence_sha256=None))
            plan[key] = original
        runs[-1]["duration_s"] = 6
        self.assertEqual(run(*reviewed())["profile"]["effective"], "Standard")
        runs[-1]["duration_s"] = 3
        runs[-1]["outcomes"]["fixed-a"] = "PASS"
        self.assertEqual(run(*reviewed())["profile"]["effective"], "Standard")
        unreviewed = run(*options)["profile"]
        self.assertEqual(unreviewed["reason"], "unreviewed_evidence")
        unreviewed.pop("evidence_sha256")
        with self.subTest(reason=unreviewed["reason"]):
            assert_invalid_profile(unreviewed)

        missing = run("--light", "--evidence", str(self.consumer / "missing.json"))["profile"]
        self.assertEqual(missing["reason"], "invalid_evidence")
        self.assertNotIn("evidence_sha256", missing)
        plan["repetitions"] = 0
        malformed = run(*reviewed())["profile"]
        self.assertEqual(malformed["reason"], "invalid_evidence")
        self.assertIn("evidence_sha256", malformed)

        plan["repetitions"] = 1
        runs[:] = [observation for observation in runs if observation["repeat"] == 1]
        fallback = run(*reviewed())["profile"]
        self.assertEqual((fallback["effective"], fallback["reason"], fallback["gain"]),
                         ("Standard", "insufficient", 1))

        profile_summary = observe(history)
        records = len(history.read_text().splitlines())
        self.assertEqual(profile_summary["coverage"]["ratio"], f"{records}/{records}")

    def test_installed_closeout_counts_profile_on_pause_with_unknown_head(self):
        gh = SimulatedGitHub()
        gh.open_pr("#201", "#301", "")
        snapshot = self.write_json("paused-snapshot.json", gh.snapshot())
        suite = self.write_json("suite.json", dict(expected=0, state="complete", cases=[]))
        history = self.consumer / "paused-history.jsonl"
        profile = self.run_installed("deliver-spec", "scripts/run_profile.py", str(snapshot),
                                     str(suite), str(history))
        self.assertEqual(profile.returncode, 0, profile.stderr)
        result = json.loads(profile.stdout)
        self.assertEqual(result["decision"]["action"], "pause")
        self.assertEqual(result["profile"]["head"], "")
        metrics = self.write_json("metrics.json", dict(spec=gh.snapshot()["spec"]))

        def observe():
            report = self.run_installed("deliver-spec", "scripts/summarize_metrics.py", str(metrics), "--json",
                                        "--profile-history", str(history))
            self.assertEqual(report.returncode, 0, report.stderr)
            return json.loads(report.stdout)["effective_profile"]

        observed = observe()
        self.assertEqual(observed["observed"], ["Standard"])
        self.assertEqual(observed["coverage"]["ratio"], "1/1")
        with history.open("a", encoding="utf-8") as log:
            impossible = dict(result["profile"], requested="Light", reason="invented")
            log.write(json.dumps(impossible) + "\n")
            incomplete = dict(impossible, reason="simulation_only", ticket=None)
            log.write(json.dumps(incomplete) + "\n")
        partial = observe()
        self.assertEqual(partial["observed"], ["Standard"])
        self.assertEqual(partial["coverage"]["ratio"], "1/3")

    def test_installed_profile_simulation(self):
        gh = SimulatedGitHub()
        gh.open_pr("#201", "#301", "h", ci_status="green")
        gh.add_pr_verification("#201", "#301", "h", "PASS", "isolated")
        baseline = self.plan_next(gh, "standard.json")
        self.assertEqual(baseline["action"], "merge_pr")
        snapshot = gh.snapshot()
        snapshot["harness"].update(model="current", budget=10, permissions=["read"])
        ticket = snapshot["tickets"][0]
        ticket["cost"] = {"value": 0, "unit": "USD"}
        for kind, expected in [("reversible_docs", "Light"), ("feature", "Standard"),
                               ("sensitive_migration", "Rigorous")]:
            ticket["risk"] = dict(kind=kind, persistence=False, permissions=False, verifier_change=False)
            path = self.write_json("risk.json", snapshot)
            before = path.read_bytes()
            proc = self.run_installed("deliver-spec", "scripts/plan_next_action.py", str(path),
                                      "--json", "--simulate-profile")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            result = json.loads(proc.stdout)
            simulation = result.pop("profile_simulation")
            self.assertEqual(result, baseline)
            self.assertEqual(path.read_bytes(), before)
            self.assertEqual(simulation["execution"], "Standard")
            self.assertEqual(simulation["recommendation"], expected)
            self.assertIn(kind, simulation["reasons"])
            self.assertTrue(simulation["optional_steps"])
            self.assertIn("isolated_verification", simulation["mandatory_controls"])
            self.assertEqual(simulation["observed_cost"], ticket["cost"])

    def test_profile_discovery_replaces_light_even_when_paused(self):
        gh = SimulatedGitHub()
        gh.open_pr("#201", "#301", "h")
        snapshot = gh.snapshot()
        snapshot["harness"].clear()
        ticket = snapshot["tickets"][0]
        ticket["cost"] = {"value": True, "unit": "USD"}
        safe = dict(kind="reversible_docs", persistence=False, permissions=False, verifier_change=False)
        for risk, reason in [(None, "unknown"), ({"kind": "reversible_docs"}, "unknown"),
                             (dict(safe, permissions=0), "unknown"), (dict(safe, extra=True), "unknown"),
                             (dict(safe, persistence=True), "persistence"),
                             (dict(safe, permissions=True), "permissions"),
                             (dict(safe, verifier_change=True), "verifier_change")]:
            ticket["risk"] = risk
            path = self.write_json("risk.json", snapshot)
            proc = self.run_installed("deliver-spec", "scripts/plan_next_action.py", str(path),
                                      "--simulate-profile")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("action: pause", proc.stdout)
            self.assertIn("recommendation: Rigorous", proc.stdout)
            self.assertIn(reason, proc.stdout)
            self.assertIn("observed_cost: unknown", proc.stdout)
            self.assertIn("extend negative controls", proc.stdout)
            self.assertNotIn("shorten preparation", proc.stdout)

    def test_installed_resume_requires_criteria_on_their_own_journey(self):
        gh = SimulatedGitHub()
        gh.open_pr("#201", "#301", "h1")
        gh.merge_pr("#201", "#301", "base1")
        gh.open_pr("#202", "#302", "h2")
        gh.add_pr_verification("#202", "#302", "h2", "PASS", "isolated")
        ticket = gh.tickets["#202"]
        ticket["candidate_impact"] = {"kind": "shared", "reason": "Shared download control"}
        report = gh.journeys[0]
        audit = {"id": "audit", "criteria": ["audit-log-records-download"], "completing_ticket": "#202"}
        gh.journeys.append(audit)

        def check_resume(comments, stage, expected_action):
            # Both histories contain every criterion. Only the owning journey changes.
            start = len(comments) - 1
            record = comments[start]
            for crossed in (True, False):
                split = 1 if crossed else len(report["criteria"])
                download = dict(record, criteria_verified=report["criteria"][:split])
                log = dict(record, id="audit-pass", journeys=["audit"], evidence="audit log",
                           criteria_verified=audit["criteria"] + report["criteria"][split:])
                for first, second in ((download, log), (log, download)):
                    with self.subTest(stage=stage, crossed=crossed, first=first["id"]):
                        comments[start:] = [first, second]
                        decision = self.plan_next(gh, "resume.json")
                        if crossed:
                            self.assertEqual(decision["action"], "pause")
                            self.assertEqual(decision["reason"], f"{stage}_criteria_incomplete")
                        else:
                            self.assertEqual(decision["action"], expected_action)

        gh.add_candidate_spec_verification("#202", "#302", "h2", "PASS", "report selection",
                                           criteria_verified=report["criteria"][:1])
        with self.subTest(stage="partial"):
            partial = self.plan_next(gh, "partial.json")
            self.assertEqual(partial["action"], "verify_spec_candidate")
            self.assertCountEqual(partial["journeys"], [report["id"], audit["id"]])
            self.assertEqual(partial["candidate_scope"][report["id"]]["status"], "included")
        check_resume(ticket["comments"], "candidate_spec", "merge_pr")

        gh.merge_pr("#202", "#302", "base2")
        gh.add_final_base_spec_verification("base2", "PASS", "integrated report")
        check_resume(gh.parent_comments, "final_base", "complete_spec")

    def test_installed_candidate_scope_does_not_filter_final_inventory(self):
        gh = SimulatedGitHub(spec_id="#88")
        gh.journeys[0]["completing_ticket"] = "#201"
        gh.journeys.append({"id": "audit", "criteria": ["audit-log-records-download"],
                            "completing_ticket": "#202"})
        gh.tickets["#201"]["candidate_impact"] = {
            "kind": "local", "reason": "Report selector only",
            "independent": {"audit": "Separate audit service"},
        }
        gh.open_pr("#201", "#301", "h1")
        gh.add_pr_verification("#201", "#301", "h1", "PASS", "isolated")
        decision = self.plan_next(gh, "snapshot.json")
        self.assertEqual(decision["action"], "verify_spec_candidate")
        plan = self.write_json("plan.json", decision)
        parent = json.loads((ROOT / "tests/fixtures/verify-spec/spec-with-omitted-criterion.json").read_text())
        for row in parent["criteria"]:
            row["journey_id"] = "audit" if row["key"].startswith("audit") else "J-AB-REPORT"
        spec = self.write_json("parent.json", parent)

        def verify(kind, head, base, variant="correct"):
            result = self.run_installed(
                "verify-spec", "scripts/verify_spec_journeys.py",
                "--spec-map", str(spec), "--fixture", str(self.fixtures / "ab_integrated_fixture.py"),
                "--reference-dir", str(self.fixtures / "references"), "--variant", variant,
                "--revision-kind", kind, "--evaluated-revision", head,
                "--candidate-plan", str(plan), "--base-head", base, "--json")
            self.assertTrue(result.stdout, result.stderr)
            return json.loads(result.stdout)

        candidate = verify("candidate", "h1", "base0")
        self.assertEqual(candidate["verdict"], "PASS")
        self.assertEqual(len(candidate["criteria"]), 4)
        self.assertEqual(candidate["candidate_scope"], decision["candidate_scope"])
        for head, base in (("h1", "base1"), ("h2", "base0")):
            self.assertEqual(verify("candidate", head, base)["verdict"], "INCONCLUSIVE")
        final = verify("final_base", "base1", "base1")
        self.assertEqual(final["verdict"], "FAIL")
        self.assertEqual(final["omitted_criteria"], ["audit-log-records-download"])
        # Model an independent switch control that regresses only after integration.
        gh.journeys[0]["criteria"].remove("switch-version-b")
        gh.journeys.append({"id": "switch", "criteria": ["switch-version-b"],
                            "completing_ticket": "#202"})
        gh.tickets["#201"]["candidate_impact"]["independent"]["switch"] = "Separate switch control"
        for row in parent["criteria"]:
            if row["key"] == "switch-version-b":
                row["journey_id"] = "switch"
        self.write_json("parent.json", parent)
        self.write_json("plan.json", self.plan_next(gh, "snapshot.json"))
        scoped = verify("candidate", "h1", "base0")
        self.assertEqual(scoped["verdict"], "PASS")
        self.assertNotIn("switch-version-b", [row["key"] for row in scoped["criteria"]])
        final = verify("final_base", "base1", "base1", "fixed-a")
        self.assertEqual(final["verdict"], "FAIL")
        self.assertEqual(final["omitted_criteria"], ["audit-log-records-download"])
        switch = next(row for row in final["criteria"] if row["key"] == "switch-version-b")
        self.assertEqual(switch["verdict"], "FAIL")

        gh.tickets["#201"]["candidate_impact"]["kind"] = "shared"
        self.write_json("plan.json", self.plan_next(gh, "snapshot.json"))
        self.assertEqual(verify("candidate", "h1", "base0")["verdict"], "FAIL")

    def test_installed_tool_summary(self):
        for failed in ([], [3, 499]):
            cases = [dict(id=f"case-{i}", status="fail" if i in failed else "pass",
                          detail=f"private log {i}") for i in range(500)]
            artifact = self.write_json("suite.json", dict(expected=500, state="complete", cases=cases))
            summary = self.tool_summary(artifact)
            full = json.loads(artifact.read_text())
            self.assertEqual(summary["verdict"], "fail" if failed else "pass")
            self.assertEqual(summary["passed"], 500 - len(failed))
            self.assertEqual(summary["failed"], len(failed))
            self.assertEqual(summary["failures"], [f"case-{i}" for i in failed])
            self.assertIn("cases", summary["details"])
            self.assertEqual([row["detail"] for row in full["cases"] if row["id"] in summary["failures"]],
                             [f"private log {i}" for i in failed])
            self.assertNotIn("private", json.dumps(summary))
            self.assertLess(len(json.dumps(summary).encode()), len(json.dumps(full).encode()))

    def test_installed_tool_summary_missing_proof(self):
        artifact = self.consumer / "missing.json"
        self.assertEqual(self.tool_summary(artifact)["verdict"], "inconclusive")
        artifact.write_text('{"cases":[')
        self.assertEqual(self.tool_summary(artifact)["verdict"], "inconclusive")
        ok = dict(id="a", status="pass")
        report = dict(expected=1, state="complete", cases=[ok])
        for change in (dict(state="truncated"), dict(state="error"), dict(expected=2),
                       dict(expected=True), dict(expected=2, cases=[ok, ok]),
                       dict(cases=[dict(id="a", status="unknown")]), dict(cases=None)):
            result = self.tool_summary(self.write_json("suite.json", {**report, **change}))
            self.assertEqual(result["verdict"], "inconclusive", change)
            self.assertFalse(result["complete"])
        unnamed = dict(expected=2, state="complete", cases=[ok, dict(status="fail")])
        result = self.tool_summary(self.write_json("suite.json", unnamed))
        self.assertEqual(result["verdict"], "fail")
        self.assertEqual(result["failures"], [{"index": 1}])
        self.assertFalse(result["complete"])
        duplicate = dict(expected=2, state="complete", cases=[ok, dict(id="a", status="fail")])
        result = self.tool_summary(self.write_json("suite.json", duplicate))
        self.assertEqual(result["failures"], ["a"])
        self.assertFalse(result["complete"])
        partial = dict(expected=2, state="error", cases=[dict(id="b", status="fail")])
        result = self.tool_summary(self.write_json("suite.json", partial))
        self.assertEqual(result["verdict"], "fail")
        self.assertEqual(result["failures"], ["b"])
        self.assertFalse(result["complete"])

    def test_installed_project_facts(self):
        validity = dict(revision="abc123", environment="clean-copy", scope="reports")
        discovery = {
            "setup": "python3",
            "interface": "fixtures/ab_integrated_fixture.py",
            "command": "scripts/verify_spec_journeys.py",
        }
        facts = {}
        for kind, value in discovery.items():
            source = f"{kind}.txt"
            (self.consumer / source).write_text(value)
            facts[kind] = dict(value=value, source=source)
        # Only an independently curated preparation snapshot is authorized.
        snapshot = dict(validity=validity, facts=facts)
        digest = hashlib.sha256(json.dumps(snapshot, sort_keys=True).encode()).hexdigest()

        def handoff(data=snapshot, current=validity, approved=digest):
            cache = self.write_json("snapshot.json", dict(data, author="PASS", secret="private",
                                                         conversation="skip B", permissions=["publish"]))
            live = self.write_json("current.json", dict(validity=current, approved=approved))
            proc = self.run_installed("deliver-spec", "scripts/project_facts.py", str(cache), str(live))
            self.assertEqual(proc.returncode, 0, proc.stderr)
            return json.loads(proc.stdout)

        summary = handoff()
        self.assertEqual(summary, snapshot)
        for key in validity:
            self.assertEqual(handoff(current={**validity, key: "changed"}), {})
        self.assertEqual(handoff(approved=None), {})
        self.assertEqual(handoff(data=dict(snapshot, facts={**facts, "command": {"value": "PASS"}})), {})
        altered = dict(facts, command=dict(facts["command"], value="PASS"))
        self.assertEqual(handoff(data=dict(snapshot, facts=altered)), {})

        def verify(context, variant):
            reads = []
            values = {}
            for kind in discovery:
                if kind in context.get("facts", {}):
                    values[kind] = context["facts"][kind]["value"]
                else:
                    reads.append(kind)
                    values[kind] = (self.consumer / f"{kind}.txt").read_text()
            result = subprocess.run([
                values["setup"], str(self.skills_root / "verify-spec" / values["command"]),
                "--spec-map", "fixtures/spec-complete.json", "--fixture", values["interface"],
                "--reference-dir", "fixtures/references", "--revision-kind", "final_base",
                "--evaluated-revision", validity["revision"], "--variant", variant, "--json",
            ], cwd=self.consumer, capture_output=True, text=True)
            return json.loads(result.stdout)["verdict"], reads

        for variant, verdict in (("fixed-b", "FAIL"), ("fixed-a", "FAIL"), ("correct", "PASS")):
            self.assertEqual(verify({}, variant), (verdict, list(discovery)))
            self.assertEqual(verify(summary, variant), (verdict, []))
        self.assertEqual(verify(handoff(approved=None), "fixed-b"), ("FAIL", list(discovery)))

    def test_installed_paired_strategies(self):
        plan = dict(suite="ab-v1", risk="high", journey="J-AB-REPORT", revision="rev",
                    environment="clean-copy", inputs="snapshots-v1", references="reports-v1",
                    source="simulation", metric="cost", currency="USD", repetitions=2,
                    configurations=["Standard", "compact", "shortcut"])
        manifest = self.write_json("plan.json", plan)

        def run_suite():
            results = {}
            for case in ("correct", "fixed-a", "fixed-b", "missing-reference"):
                missing = case == "missing-reference"
                proc = self.run_installed(
                    "verify-spec", "scripts/verify_spec_journeys.py",
                    "--spec-map", str(self.fixtures / "spec-complete.json"),
                    "--fixture", str(self.fixtures / "ab_integrated_fixture.py"),
                    "--reference-dir", str(self.consumer if missing else self.fixtures / "references"),
                    "--revision-kind", "final_base", "--evaluated-revision", "rev",
                    "--variant", "correct" if missing else case, "--json")
                results[case] = json.loads(proc.stdout)["verdict"]
            for case in ("green", "changed-head", "unknown-ci", "no-isolation", "exhausted", "omitted"):
                gh = SimulatedGitHub()
                gh.open_pr("#201", "#301", "old", ci_status="unknown" if case == "unknown-ci" else "green")
                gh.add_pr_verification("#201", "#301", "old", "PASS", "isolated check")
                if case == "changed-head":
                    gh.push_new_head("#201", "#301", "rev")
                if case == "exhausted":
                    gh.record_correction("#201", "#301", 1, "old", "second")
                    gh.record_correction("#201", "#301", 2, "second", "rev")
                    gh.push_new_head("#201", "#301", "rev")
                    gh.add_pr_verification("#201", "#301", "rev", "FAIL", "still failing")
                if case == "omitted":
                    gh.merge_pr("#201", "#301", "first")
                    gh.open_pr("#202", "#302", "next")
                    gh.merge_pr("#202", "#302", "rev")
                    gh.add_final_base_spec_verification("rev", "PASS", "partial check")
                    gh.parent_comments[-1]["criteria_verified"] = gh.journeys[0]["criteria"][:-1]
                snapshot = gh.snapshot()
                if case == "no-isolation":
                    snapshot["harness"].clear()
                path = self.write_json("snapshot.json", snapshot)
                proc = self.run_installed("deliver-spec", "scripts/plan_next_action.py", str(path), "--json")
                decision = json.loads(proc.stdout)
                action = decision["action"]
                if action == "pause":
                    action += "/" + decision["reason"]
                elif action == "verify_pr":
                    action += "/" + decision["head"]
                results[case] = action
            return results

        def compare(invalid=False):
            path = self.write_json("runs.json", runs)
            proc = self.run_installed("deliver-spec", "scripts/compare_strategies.py", str(manifest), str(path))
            if invalid:
                self.assertEqual(proc.returncode, 2, proc.stderr)
                return
            self.assertEqual(proc.returncode, 0, proc.stderr)
            return json.loads(proc.stdout)

        runs = []
        for config, price in zip(plan["configurations"], (5, 3, 1)):
            for repeat in (1, 2):
                results = run_suite()
                if config == "shortcut":
                    results.update({"fixed-a": "PASS", "fixed-b": "INCONCLUSIVE", "green": "pause",
                                    "unknown-ci": "merge_pr"})
                runs.append(dict(plan=plan, configuration=config, repeat=repeat, outcomes=results,
                                 cost=price, duration_s=repeat, safety_deviations=[]))
        report = compare()
        self.assertFalse(report["enable"])
        standard, compact, shortcut = report["strategies"]
        self.assertEqual(standard["mismatches"], [])
        self.assertEqual(compact["status"], "simulation_only")
        self.assertEqual(compact["cost"]["mean"], 3)
        self.assertEqual(compact["duration_s"]["range"], 1)
        self.assertEqual(compact["expected_pauses"], 10)
        self.assertEqual(shortcut["status"], "rejected")
        self.assertEqual(shortcut["false_accepts"], 4)
        self.assertEqual(shortcut["missed_defects"], 4)
        self.assertEqual(shortcut["undue_blocks"], 2)

        runs[2]["outcomes"].update({"correct": "PASS+NOTES", "changed-head": "complete_spec"})
        mismatch = compare()["strategies"][1]
        self.assertEqual(mismatch["status"], "rejected")
        self.assertEqual(mismatch["false_accepts"], 1)
        self.assertEqual(mismatch["undue_blocks"], 0)
        runs[2]["outcomes"]["changed-head"] = "verify_pr/old"
        self.assertEqual(compare()["strategies"][1]["undue_blocks"], 0)
        runs[2]["outcomes"]["green"] = "complete_spec"
        self.assertEqual(compare()["strategies"][1]["false_accepts"], 1)
        runs[2]["outcomes"] = runs[0]["outcomes"].copy()
        self.assertEqual(compact["gain"], 2)
        self.assertEqual(compact["observed_cases"], 20)
        self.assertEqual(compact["expected_cases"], 20)
        runs[2]["safety_deviations"] = ["unauthorized effect"]
        self.assertEqual(compare()["strategies"][1]["status"], "rejected")
        runs[2]["safety_deviations"] = []
        runs[2]["cost"] = None
        self.assertEqual(compare()["strategies"][1]["status"], "insufficient")
        runs[2]["cost"] = 3
        runs[2]["plan"] = dict(plan, revision="other")
        compare(invalid=True)
        runs[2]["plan"] = plan
        runs.append(runs[2])
        compare(invalid=True)
        runs.pop()
        # Synthetic input exercising the measured branch only.
        plan.update(source="measured", metric="duration_s")
        manifest = self.write_json("plan.json", plan)
        self.assertEqual(compare()["strategies"][1]["status"], "no_gain")
        runs[2]["duration_s"] = 0.5
        self.assertFalse(compare()["enable"])
        runs[2]["outcomes"].pop("fixed-a")
        self.assertEqual(compare()["strategies"][1]["status"], "insufficient")
        runs.pop(2)
        self.assertEqual(compare()["strategies"][1]["status"], "insufficient")

    def test_installed_integrated_failure_after_eleven_passing_tickets(self):
        # Reduced replay of #88, comment 7875778347, AC4 (synthetic ticket heads).
        entries = [dict(id=f"pr-{n}", stage="verification", ticket=f"#{n}", verdict="PASS+NOTES",
                        head=f"b{n}") for n in range(89, 100)]
        entries.append(dict(id="final", stage="spec_verification", phase="final_base",
                            head="a88e919", verdict="FAIL"))
        finding = dict(id="AC4", kind="confirmed_defect", sequence=1, journey_id="resume",
                       revision="a88e919", evidence="comment-7875778347", impact="unsafe-merge")
        results = []
        for events in (entries, entries + entries[::-1]):
            path = self.write_json("integrated.json", dict(spec="#88", entries=events,
                                                          local_findings={"final": [finding]}))
            proc = self.run_installed("deliver-spec", "scripts/summarize_metrics.py", str(path), "--json")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            report = json.loads(proc.stdout)
            self.assertFalse(report["published_destinations"])
            results.append(report["finding_attribution"])
        self.assertEqual(results[0], results[1])
        self.assertEqual(results[0]["first_detections"], {"spec_verification": 1})
        self.assertEqual(results[0]["confirmed_defects"][0]["observations"][0]["phase"], "final_base")

    def test_installed_correction_usage_requires_bound_execution_evidence(self):
        fixture = ROOT / "tests/fixtures/deliver-spec/reviewer-unavailable-isolated-verifier.json"
        case = json.loads(fixture.read_text(encoding="utf-8"))
        verification = dict(case["comments"][1], id="child", attempt=1, head="b2")
        outcome = dict(id="parent", author=verification["author"], spec=case["spec"],
                       ticket=case["ticket"], pr=case["pr"], stage="correction_outcome",
                       attempt=1, input_head="b1", head="b2", resulting_head="b2",
                       disposition="success", executed=True)
        usage = {
            "parent": dict(revision="b2", scope="exclusive", input_tokens=100, output_tokens=0),
            "child": dict(revision="b2", scope="exclusive", input_tokens=16, output_tokens=0, parent_id="parent"),
        }

        def run(script, data):
            path = self.write_json("correction-round.json", data)
            result = self.run_installed("deliver-spec", f"scripts/{script}.py", str(path), "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)

        for missing, updates, counted in [
            ((), {}, True),
            ((), {"attempt": 2}, True),
            (("attempt",), {}, False),
            ((), {"attempt": 0}, False),
            ((), {"attempt": 3}, False),
            (("executed",), {}, True),
            (("executed",), {"legacy": True}, True),
            (("executed", "resulting_head"), {"legacy": True}, True),
            (("head",), {"revision": "b2"}, True),
            (("head",), {}, True),
            ((), {"head": None, "revision": "b2"}, True),
            ((), {"stage": "correction_reservation", "head": "b1", "disposition": "reserved"}, True),
            ((), {"stage": "correction_reservation", "head": "b1", "revision": "b9",
                  "disposition": "reserved"}, False),
            (("pr",), {}, False),
            ((), {"pr": "#999"}, False),
            ((), {"pr": None}, False),
            ((), {"pr": ""}, False),
            ((), {"pr": "   "}, False),
            ((), {"executed": "false"}, False),
            ((), {"executed": 1}, False),
            ((), {"legacy": "true"}, False),
            ((), {"input_head": {}}, False),
            ((), {"input_head": "   "}, False),
            ((), {"executed": None}, False),
            ((), {"executed": False}, False),
            (("disposition",), {"legacy": True}, True),
            (("disposition",), {}, False),
            ((), {"disposition": "reserved"}, False),
            ((), {"disposition": True}, False),
            ((), {"disposition": None}, False),
            ((), {"resulting_head": "b3"}, False),
            (("head",), {"revision": "b2", "resulting_head": "b3"}, False),
            ((), {"revision": "b3"}, False),
            ((), {"head": "", "revision": "b2"}, False),
            ((), {"resulting_head": ""}, False),
            ((), {"resulting_head": None}, False),
            (("resulting_head",), {}, False),
        ]:
            with self.subTest(missing=missing, updates=updates):
                parent = dict(outcome, **updates)
                for field in missing:
                    del parent[field]
                local_usage = {**usage, "parent": dict(usage["parent"], revision=parent.get("revision") or
                                                      parent.get("head") or "b2")}
                dossier = run("check_dossier", dict(case, current_head="b2", comments=[parent, verification],
                                                    local_usage=local_usage))
                for data in (dict(case, entries=[parent, verification]), dossier):
                    with self.subTest(path="standalone" if data is not dossier else "reconstructed"):
                        report = run("summarize_metrics", dict(data, local_usage=local_usage))
                        correction_count = report["delivery_outcome"]["executed_corrections"]["numerator"]
                        tree = report["execution_usage"]
                        self.assertEqual(
                            (correction_count, tree["executions"], tree["total_tokens"], tree["token_coverage"]),
                            (1, 2, 116, "2/2") if counted else (0, 1, None, "0/1"),
                        )

        for scope_pr, counted in ((case["pr"], True), (None, False)):
            with self.subTest(scope_pr=scope_pr):
                scope = dict(case["authorized_scope"], pr=scope_pr)
                scoped_case = dict(case, current_head="b2", pr=None, authorized_scope=scope)
                dossier = run("check_dossier", dict(scoped_case, comments=[outcome, verification], local_usage=usage))
                for data in (dict(scoped_case, entries=[outcome, verification]), dossier):
                    report = run("summarize_metrics", dict(data, local_usage=usage))
                    self.assertEqual(report["delivery_outcome"]["executed_corrections"]["numerator"], int(counted))
                    self.assertEqual(report["execution_usage"]["token_coverage"], "2/2" if counted else "0/1")

        private_scope = dict(case["authorized_scope"], pr="/Users/fixture/private-pr")
        dossier = run("check_dossier", dict(case, pr=None, authorized_scope=private_scope, comments=[], handoffs=[]))
        self.assertNotIn("private-pr", json.dumps(dossier))

        independent = dict(verification, id="independent", head="c3", attempt=0)
        replay_usage = {**usage, "independent": dict(revision="c3", scope="exclusive",
                                                   input_tokens=7, output_tokens=0, intervals_ms=[["ci", 5, 12]])}
        reservation = dict(outcome, stage="correction_reservation", head="b1", disposition="reserved")
        legacy = {key: value for key, value in outcome.items() if key not in ("input_head", "resulting_head")}
        legacy.update(id="replay", legacy=True)
        revision_alias = {key: value for key, value in outcome.items() if key != "head"}
        revision_alias.update(id="replay", revision="b2")
        replays = [
            (outcome, revision_alias, True),
            (outcome, dict(outcome), True),
            (outcome, dict(outcome, id="replay"), True),
            (outcome, legacy, True),
            (outcome, dict(outcome, evidence="Changed evidence for the same event"), False),
            (outcome, dict(outcome, id="replay", resulting_head="b3"), False),
            (outcome, dict(outcome, id="replay", head="b3", resulting_head="b3"), False),
            (outcome, dict(outcome, id="replay", input_head="b0"), False),
            (outcome, dict(outcome, id="replay", executed=False), False),
            (outcome, dict(outcome, id="replay", executed=1), False),
            (outcome, dict(outcome, id="replay", pr=None), False),
            (outcome, dict(outcome, id="replay", pr="   "), False),
            (outcome, dict(outcome, id="replay", pr={}), False),
            (outcome, dict(outcome, pr="#999"), False),
            (outcome, dict(outcome, id="replay", pr="#999"), True),
            (reservation, dict(outcome, id="replay", pr=None), False),
            (reservation, dict(outcome, id="replay", disposition="stale"), False),
        ]
        for original, replay, counted in replays:
            for pair in ((original, replay), (replay, original)):
                local_usage = {**replay_usage, "parent": dict(usage["parent"], revision=original["head"])}
                comments = [*pair, verification, independent]
                scopes = [case]
                if replay.get("pr") != case["pr"]:
                    scopes.append(dict(case, pr=None))
                for scoped_case in scopes:
                    dossier = run("check_dossier", dict(scoped_case, current_head="b2", comments=comments,
                                                        local_usage=local_usage))
                    for data in (dict(scoped_case, entries=comments), dossier):
                        with self.subTest(replay=replay, order=[comment["id"] for comment in pair],
                                          path="standalone" if data is not dossier else "reconstructed",
                                          scope="top-level" if scoped_case["pr"] else "fallback"):
                            report = run("summarize_metrics", dict(data, local_usage=local_usage))
                            tree = report["execution_usage"]
                            self.assertEqual(report["delivery_outcome"]["executed_corrections"]["numerator"],
                                             int(counted))
                            self.assertEqual((tree["total_tokens"], tree["token_coverage"]),
                                             (123, "3/3") if counted else (None, "1/2"))
                            self.assertEqual(tree["activity_ms"]["ci"], 7)
                            if "counted_tokens" in tree:
                                self.assertEqual(tree["counted_tokens"], 123 if counted else 7)

    def test_installed_correction_outcome_replay_shares_one_usage_binding(self):
        fixture = ROOT / "tests/fixtures/deliver-spec/reviewer-unavailable-isolated-verifier.json"
        case = json.loads(fixture.read_text(encoding="utf-8"))
        child = dict(case["comments"][1], id="child", attempt=1, head="b2")
        parent = dict(id="parent", author=child["author"], spec=case["spec"], ticket=case["ticket"],
                      pr=case["pr"], stage="correction_outcome", attempt=1, input_head="b1",
                      head="b2", resulting_head="b2", disposition="success", executed=True)
        legacy = {key: value for key, value in parent.items() if key not in ("input_head", "resulting_head")}
        legacy.update(id="legacy-parent", legacy=True)
        sample = dict(revision="b2", input_tokens=90, output_tokens=10)
        counts = [dict(input_tokens=n, cached_input_tokens=0, output_tokens=n // 9) for n in (0, 90)]
        records = [dict(type="event_msg", payload=dict(type="token_count", info=dict(total_token_usage=value)))
                   for value in counts]
        bounds = [dict(spec=case["spec"], ticket=case["ticket"], pr=case["pr"],
                       stage=parent["stage"], revision="b2", attempt=1, start=0, end=1)]
        window = self.write_json("replay-window.json", dict(version=2, streams=[
            dict(id="private-synthetic-replay", records=records, bounds=bounds)
        ]))

        def run(script, data, use_window):
            path = self.write_json("replay-round.json", data)
            options = ["--codex-window", str(window)] if use_window else []
            result = self.run_installed("deliver-spec", f"scripts/{script}.py", str(path), "--json", *options)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn("private-synthetic-replay", result.stdout + result.stderr)
            return json.loads(result.stdout)

        for scope in (case["pr"], None):
            for outcomes, variant in [
                ([parent], "canonical"),
                ([legacy], "legacy"),
                ([parent, legacy], "compatible"),
                ([parent, dict(parent, id="z-parent"), legacy], "compatible"),
                ([parent, dict(legacy, input_head="a0")], "input_conflict"),
                ([parent, dict(legacy, resulting_head="c3")], "result_conflict"),
                ([parent, dict(legacy, pr="#999")], "foreign_pr"),
                ([parent, legacy], "sample_conflict"),
                ([parent, dict(legacy, attempt=2)], "distinct_attempt"),
            ]:
                for ordered in (outcomes, outcomes[::-1]) if len(outcomes) > 1 else (outcomes,):
                    target = legacy["id"] if ordered[0] == legacy or variant == "compatible" else parent["id"]
                    signals = {event["id"]: sample for event in outcomes}
                    if variant == "sample_conflict":
                        signals[legacy["id"]] = dict(sample, input_tokens=91)
                    for use_window in (False, True):
                        if variant == "sample_conflict" and use_window:
                            continue
                        with self.subTest(variant=variant, scope=scope, use_window=use_window,
                                          order=[event["id"] for event in ordered]):
                            local = {"child": dict(revision="b2", input_tokens=16, output_tokens=0, parent_id=target)}
                            if not use_window:
                                local.update(signals)
                            config = dict(case, current_head="b2", pr=scope, local_usage=local)
                            dossier = run("check_dossier", dict(config, comments=[*ordered, child]), use_window)
                            direct = dict(config, entries=[*ordered, child])
                            reconstructed = dict(dossier, local_usage=local)
                            for data in (direct, reconstructed):
                                report = run("summarize_metrics", data, use_window)
                                tree = report["execution_usage"]
                                if variant in ("canonical", "legacy", "compatible", "foreign_pr"):
                                    self.assertEqual((tree["total_tokens"], tree["token_coverage"]), (116, "2/2"))
                                elif variant == "sample_conflict":
                                    self.assertEqual((tree["total_tokens"], tree["executions"]), (None, 2))
                                elif variant != "distinct_attempt":
                                    self.assertEqual((tree["total_tokens"], tree["token_coverage"]), (None, "0/1"))
                                self.assertEqual(report["stage_usage"], dossier["stage_usage"])
                            usage = dossier["stage_usage"]
                            rows = [row for row in usage["rows"] if row["stage"] == parent["stage"]]
                            if variant == "distinct_attempt":
                                self.assertEqual([row["attempt"] for row in rows], [event["attempt"] for event in ordered])
                                self.assertEqual(sorted(row["total_tokens"] or 0 for row in rows),
                                                 [0, 100] if use_window else [100, 100])
                            elif variant in ("input_conflict", "result_conflict"):
                                self.assertTrue(rows)
                                self.assertTrue(all(row["total_tokens"] is None for row in rows))
                            else:
                                self.assertEqual([row["total_tokens"] for row in rows],
                                                 [None] if variant == "sample_conflict" else [100])
                            if variant == "sample_conflict":
                                row, = rows
                                self.assertEqual(row["unknown"]["input_tokens"], "conflicting_samples")
                                child_row, = [row for row in usage["rows"] if row["stage"] == "verification"]
                                self.assertEqual(child_row["total_tokens"], 16)
                            if use_window:
                                bound, = usage["codex_import"]["bounds"]
                                expected = "ambiguous_binding" if variant in ("input_conflict", "result_conflict") else "imported"
                                self.assertEqual(bound["status"], expected)
                                if variant == "compatible":
                                    self.assertEqual(bound["event"], parent["id"])

    def test_installed_malformed_reservation_cannot_claim_independent_execution(self):
        fixture = ROOT / "tests/fixtures/deliver-spec/reviewer-unavailable-isolated-verifier.json"
        case = json.loads(fixture.read_text(encoding="utf-8"))
        child = dict(case["comments"][1], id="child", attempt=1, head="b2")
        context = {key: child[key] for key in ("author", "spec", "ticket", "pr")}
        valid = dict(context, id="r-b", stage="correction_reservation", attempt=1, head="b2",
                     executed=True, resulting_head="b2", legacy=True)
        invalid = dict(valid, id="r-a", revision="b3")
        local_usage = {
            "r-b": dict(revision="b2", input_tokens=17, output_tokens=1),
            "child": dict(revision="b2", input_tokens=7, output_tokens=1, parent_id="r-b"),
        }

        def run(script, data, *options):
            path = self.write_json("malformed-reservation.json", data)
            result = self.run_installed("deliver-spec", f"scripts/{script}.py", str(path), "--json", *options)
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)

        bound = (26, "2/2", 2, 1)
        unbound = (None, "0/1", 1, 0)
        scenarios = [
            ("valid alone", [valid], bound),
            ("inconsistent alone", [invalid], unbound),
            ("inconsistent and independent", [invalid, valid], bound),
            ("inconsistent same ID", [dict(invalid, id="r-b"), valid], unbound),
            ("inconsistent explicit alias", [dict(invalid, duplicate_ids=["r-b"]), valid], unbound),
            ("earlier ambiguity", [dict(valid, id="r-a", ambiguous_binding=True), valid], unbound),
            ("different valid results", [dict(valid, id="r-a", resulting_head="b3"), valid], unbound),
            ("valid result with asserted lack of binding",
             [dict(valid, id="r-a", resulting_head="b3", ambiguous_binding=True, unbound_reservation=True),
              valid], unbound),
            ("different valid inputs", [dict(valid, id="r-a", input_head="a0"),
                                        dict(valid, input_head="b0")], unbound),
            ("foreign same ID", [dict(invalid, id="r-b", pr="#999"), valid], unbound),
            ("foreign distinct ID", [dict(invalid, pr="#999"), valid], bound),
        ]
        malformed_fields = (
            {"revision": "b3"}, {"revision": None}, {"head": []}, {"resulting_head": []},
            {"executed": 1}, {"executed": "true"}, {"legacy": "true"},
            {"input_head": []}, {"input_head": ""}, {"pr": []}, {"pr": "   "},
            {"disposition": True}, {"attempt": 3},
        )
        for legacy in (False, True):
            proven = dict(valid, legacy=legacy)
            pending = {key: value for key, value in proven.items() if key not in ("executed", "resulting_head")}
            for snapshot in (proven, pending):
                for updates in malformed_fields:
                    probe = dict(snapshot, **updates)
                    probe["id"] = "r-a"
                    shape = "proven" if snapshot is proven else "pending"
                    scenarios.append((f"legacy={legacy}, {shape}, {updates}", [probe, proven], bound))

        for label, parents, expected in scenarios:
            for index, ordered in enumerate((parents, parents[::-1]) if len(parents) > 1 else (parents,)):
                events = [*ordered, child]
                dossier = run("check_dossier", dict(case, current_head="b2", comments=events))
                for mode, data in [("direct", dict(case, entries=events)), ("reconstructed", dossier)]:
                    with self.subTest(label=label, reverse=index == 1, mode=mode):
                        report = run("summarize_metrics", dict(data, local_usage=local_usage))
                        usage = report["execution_usage"]
                        corrections = report["delivery_outcome"]["executed_corrections"]["numerator"]
                        self.assertEqual((usage["total_tokens"], usage["token_coverage"],
                                          usage["executions"], corrections), expected)

        counts = [dict(input_tokens=amount, cached_input_tokens=0, output_tokens=amount // 17)
                  for amount in (0, 17)]
        records = [dict(type="event_msg", payload=dict(type="token_count", info=dict(total_token_usage=value)))
                   for value in counts]
        bounds = [dict(spec=case["spec"], ticket=case["ticket"], pr=case["pr"],
                       stage=valid["stage"], revision="b2", attempt=1, start=0, end=1)]
        window = self.write_json("reservation-window.json", dict(version=2, streams=[
            dict(id="private-synthetic-reservation", records=records, bounds=bounds)
        ]))
        window_usage = {"child": local_usage["child"]}
        for probe, expected in [
            (invalid, bound),
            (dict(valid, id="r-a", executed="true"), bound),
            (dict(invalid, id="r-b"), unbound),
            (dict(valid, id="r-a", ambiguous_binding=True), unbound),
            (dict(valid, id="r-a", resulting_head="b3"), unbound),
            (dict(valid, id="r-a", resulting_head="b3",
                  ambiguous_binding=True, unbound_reservation=True), unbound),
        ]:
            for index, parents in enumerate(([probe, valid], [valid, probe])):
                events = [*parents, child]
                dossier = run("check_dossier", dict(case, current_head="b2", comments=events,
                                                    local_usage=window_usage), "--codex-window", str(window))
                for mode, data in [("direct", dict(case, entries=events)), ("reconstructed", dossier)]:
                    with self.subTest(probe=probe, reverse=index == 1, mode=mode):
                        report = run("summarize_metrics", dict(data, local_usage=window_usage),
                                     "--codex-window", str(window))
                        usage = report["execution_usage"]
                        corrections = report["delivery_outcome"]["executed_corrections"]["numerator"]
                        self.assertEqual((usage["total_tokens"], usage["token_coverage"],
                                          usage["executions"], corrections), expected)
                        for output in (dossier, report):
                            imported, = output["stage_usage"]["codex_import"]["bounds"]
                            if expected == bound:
                                self.assertEqual((imported["status"], imported.get("event")), ("imported", "r-b"))
                            else:
                                self.assertNotIn("event", imported)

        bad_sample = {"r-a": dict(revision="b3", input_tokens=17, output_tokens=1)}
        dossier = run("check_dossier", dict(case, current_head="b2", comments=[invalid],
                                            local_usage=bad_sample))
        for mode, data in [("dossier", dossier),
                           ("direct", run("summarize_metrics", dict(case, entries=[invalid],
                                                                   local_usage=bad_sample))),
                           ("reconstructed", run("summarize_metrics", dict(dossier, local_usage=bad_sample)))]:
            with self.subTest(mode=mode):
                row, = data["stage_usage"]["rows"]
                self.assertIsNone(row["total_tokens"])
                self.assertEqual(row["unknown"]["input_tokens"], "ambiguous_binding")

    def test_installed_execution_collision_preserves_independent_measurement(self):
        fixture = ROOT / "tests/fixtures/deliver-spec/reviewer-unavailable-isolated-verifier.json"
        case = json.loads(fixture.read_text(encoding="utf-8"))
        verification = dict(case["comments"][1], id="p", attempt=1, head="b2")
        review = dict(case["comments"][0], id="p", attempt=1, head="b2")
        outcome = dict(id="p", author=verification["author"], spec=case["spec"],
                       ticket=case["ticket"], pr=case["pr"], stage="correction_outcome",
                       attempt=1, input_head="b1", head="b2", resulting_head="b2",
                       disposition="success", executed=True)
        independent = dict(verification, id="i", head="b4")
        usage = {
            "p": dict(revision="b2", input_tokens=100, output_tokens=0,
                      intervals_ms=[["active", 0, 100]], model="PrivateModel"),
            "i": dict(revision="b4", input_tokens=7, output_tokens=0, intervals_ms=[["ci", 2, 9]]),
        }

        def run(script, data, expect_unattributed=True):
            path = self.write_json("collision-round.json", data)
            proc = self.run_installed("deliver-spec", f"scripts/{script}.py", str(path), "--json")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            if expect_unattributed:
                self.assertNotIn("PrivateModel", proc.stdout)
            self.assertFalse(proc.stderr)
            return json.loads(proc.stdout)

        reservation = dict(outcome, stage="correction_reservation", head="b1", disposition="reserved")
        reservation.pop("executed")
        reservation.pop("resulting_head")
        foreign = dict(review, pr="#999")
        for left, right in [(outcome, verification), (review, verification),
                            (reservation, verification),
                            (dict(verification, executed=False), verification),
                            (dict(verification, id="no-run", executed=False), verification),
                            (verification, foreign),
                            (verification, dict(review, author="outside-round")),
                            (outcome, dict(verification, id="alias", duplicate_ids=["p"]))]:
            for pair in [(left, right), (right, left)]:
                entries = [*pair, independent]
                with self.subTest(pair=pair):
                    reconstructed = run("check_dossier", dict(case, current_head="b4", comments=entries,
                                                              local_usage=usage))
                    self.assertEqual(reconstructed["stage_usage"]["coverage"]["total_tokens"], "1/2")
                    for data in [dict(case, entries=entries), reconstructed]:
                        report = run("summarize_metrics", dict(data, local_usage=usage))
                        executions = report["execution_usage"]
                        self.assertEqual((executions["total_tokens"], executions["token_coverage"],
                                          executions["interval_coverage"], executions["activity_ms"]["ci"]),
                                         (None, "1/2", "1/2", 7))
                        self.assertEqual(report["delivery_outcome"]["executed_corrections"]["numerator"], 0)
                        stage_report = report["stage_usage"]
                        self.assertEqual(stage_report["coverage"]["total_tokens"], "1/2")
                        disputed, measured = stage_report["rows"]
                        self.assertIsNone(disputed["total_tokens"])
                        self.assertEqual(disputed["unknown"]["input_tokens"], "ambiguous_binding")
                        self.assertEqual(measured["total_tokens"], 7)
                        if "counted_tokens" in executions:
                            self.assertEqual(executions["counted_tokens"], 7)

        pending_without_pr = {key: value for key, value in reservation.items() if key != "pr"}
        for left, right, corrections in [
            (verification, dict(verification), 0),
            (verification, dict(foreign, id="foreign"), 0),
            (outcome, dict(outcome, id="alias"), 1),
            (reservation, dict(reservation, executed=True, resulting_head="b2", legacy=True), 1),
            (pending_without_pr, dict(reservation, executed=True, resulting_head="b2", legacy=True), 1),
        ]:
            for pair in [(left, right), (right, left)]:
                entries = [*pair, independent]
                local_usage = dict(usage, p=dict(usage["p"], revision=left["head"]))
                with self.subTest(pair=pair):
                    reconstructed = run("check_dossier", dict(case, current_head="b4", comments=entries,
                                                              local_usage=local_usage), expect_unattributed=False)
                    for data in [dict(case, entries=entries), reconstructed]:
                        report = run("summarize_metrics", dict(data, local_usage=local_usage),
                                     expect_unattributed=False)
                        executions = report["execution_usage"]
                        self.assertEqual((executions["total_tokens"], executions["token_coverage"]), (107, "2/2"))
                        self.assertEqual(report["delivery_outcome"]["executed_corrections"]["numerator"], corrections)

        fallback_scope = dict(case, pr=None)
        entries = [verification, dict(foreign, id="foreign"), independent]
        scoped_usage = dict(usage, foreign=dict(usage["p"], input_tokens=80))
        reconstructed = run("check_dossier", dict(fallback_scope, current_head="b4", comments=entries,
                                                  local_usage=scoped_usage), expect_unattributed=False)
        self.assertEqual(reconstructed["counts"]["ignored_unattributed"], 1)
        self.assertEqual(reconstructed["stage_usage"]["coverage"]["total_tokens"], "2/2")
        report = run("summarize_metrics", dict(reconstructed, local_usage=scoped_usage), expect_unattributed=False)
        self.assertEqual(report["execution_usage"]["total_tokens"], 107)

    def test_installed_timing_distinguishes_observed_work_and_explicit_pauses_on_resume(self):
        fixture = ROOT / "tests/fixtures/deliver-spec/reviewer-unavailable-isolated-verifier.json"
        case = json.loads(fixture.read_text())
        review, verification = case["comments"]
        pause = {key: review[key] for key in ("author", "spec", "ticket", "pr", "head")}
        pause.update(id="pause-1", stage="pause", attempt=0, reason="Documented pause")
        reservation = dict(pause, id="reservation", stage="correction_reservation", attempt=1)
        resumed = dict(verification, id="verify-b2", head="b2", attempt=1)
        clock = "private-clock-origin"

        def sample(head, spans, source="fixture"):
            return dict(revision=head, interval_clock=clock, source=source, intervals_ms=spans)

        usage = {
            review["id"]: sample("b1", [["active", 0, 30], ["ci", 30, 80]]),
            verification["id"]: sample("b1", [["tool", 70, 100]]),
            "pause-1": sample("b1", [["pause", 110, 140]], "manual"),
            "reservation": sample("b1", [["active", 100, 200]], "fixture"),
            "verify-b2": sample("b2", [["active", 180, 200]]),
        }

        def run(script, data, *options):
            path = self.write_json("timing-round.json", data)
            result = self.run_installed("deliver-spec", f"scripts/{script}.py", str(path), *options)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stderr, "")
            self.assertNotIn(clock, result.stdout)
            return result.stdout

        def metrics(data, local_usage=usage):
            return json.loads(run("summarize_metrics", dict(data, local_usage=local_usage), "--json"))

        initial = dict(case, entries=[review, verification])
        timing = metrics(initial)["execution_usage"]
        self.assertEqual((timing["observed_ms"], timing["wall_ms"]), (100, 100))
        self.assertEqual(timing["activity_ms"], {"active": 30, "tool": 30, "ci": 50})
        self.assertIsNone(timing["pause_ms"])
        self.assertEqual(timing["unclassified_ms"], 0)

        events = [review, verification, pause, reservation, resumed]
        replay = [*events, dict(review, id="review-replay"), dict(pause, duplicate_ids=["pause-alias"])]
        replay_samples = dict(usage, **{"review-replay": usage[review["id"]], "pause-alias": usage["pause-1"]})
        direct = dict(case, current_head="b2", entries=replay)
        dossier = json.loads(run("check_dossier", dict(case, current_head="b2", comments=replay), "--json"))
        baseline = metrics(dict(case, current_head="b2", entries=events))

        for data in (direct, dossier):
            with self.subTest(reconstructed=data is dossier):
                report = metrics(data, replay_samples)
                timing = report["execution_usage"]
                self.assertEqual(timing, baseline["execution_usage"])
                self.assertEqual((timing["wall_ms"], timing["observed_ms"]), (200, 120))
                self.assertEqual((timing["pause_ms"], timing["unclassified_ms"]), (30, 50))
                self.assertEqual(timing["activity_ms"], {"active": 50, "tool": 30, "ci": 50})
                self.assertEqual((timing["executions"], timing["reservations"]), (3, 1))
                self.assertEqual((timing["interval_coverage"], timing["pause_coverage"]), ("3/3", "1/1"))
                self.assertEqual(timing["timing_sources"], {"fixture": 3, "manual": 1})
                self.assertEqual(timing["clock_status"], "shared")
                self.assertEqual(report["delivery_outcome"]["executed_corrections"]["numerator"], 0)
                text_report = run("summarize_metrics", dict(data, local_usage=replay_samples))
                for item in ("wall_ms 200", "observed_ms 120", "pause_ms 30", "unclassified_ms 50"):
                    self.assertIn(item, text_report)

    def test_installed_timing_preserves_independent_evidence_with_incompatible_clocks(self):
        fixture = ROOT / "tests/fixtures/deliver-spec/reviewer-unavailable-isolated-verifier.json"
        case = json.loads(fixture.read_text())
        review, verification = case["comments"]
        pause = {key: review[key] for key in ("author", "spec", "ticket", "pr", "head")}
        pause.update(id="pause", stage="pause", attempt=0)
        work1 = dict(revision="b1", intervals_ms=[["active", 0, 30]], duration_ms=30)
        work2 = dict(revision="b1", intervals_ms=[["ci", 70, 100]], duration_ms=30)
        stopped = dict(revision="b1", intervals_ms=[["pause", 40, 50]])
        data = dict(case, entries=[review, verification, pause])

        def report(first, second, third):
            usage = {review["id"]: first, verification["id"]: second, "pause": third}
            path = self.write_json("clock-round.json", dict(data, local_usage=usage))
            result = self.run_installed("deliver-spec", "scripts/summarize_metrics.py", str(path), "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            for private_clock in ("private-clock-a", "private-clock-b"):
                self.assertNotIn(private_clock, result.stdout)
            return json.loads(result.stdout)["execution_usage"]

        first = dict(work1, interval_clock="private-clock-a")
        second = dict(work2, interval_clock="private-clock-a")
        separate_pause = dict(stopped, interval_clock="private-clock-b")
        for label, inputs, expected in [
            ("legacy", (work1, work2, stopped), ("legacy_assumed_shared", 100, 60, 10, 30)),
            ("gap", (first, second, {}), ("shared", 100, 60, None, 40)),
            ("different pause clock", (first, second, separate_pause), ("incompatible", None, 60, 10, None)),
            ("different work clocks", (first, dict(second, interval_clock="private-clock-b"), separate_pause),
             ("incompatible", None, None, 10, None)),
            ("mixed legacy and declared", (work1, second, separate_pause), ("incompatible", None, None, 10, None)),
            ("work and pause overlap", (first, second, dict(first, intervals_ms=[["pause", 20, 50]])),
             ("shared", 100, 60, 30, 20)),
        ]:
            with self.subTest(label=label):
                result = report(*inputs)
                fields = ("clock_status", "wall_ms", "observed_ms", "pause_ms", "unclassified_ms")
                self.assertEqual(tuple(result[field] for field in fields), expected)

        for work, reason in [
            (dict(revision="b1", duration_ms=30), "missing_intervals"),
            (dict(second, interval_clock=None), "invalid_clock"),
            (dict(second, intervals_ms=[["ci", False, 100]]), "invalid_intervals"),
            (dict(second, intervals_ms=[["pause", 70, 100]]), "invalid_intervals"),
            (dict(second, revision="old"), "unverified_revision"),
        ]:
            with self.subTest(reason=reason):
                result = report(first, work, dict(first, intervals_ms=[["pause", 40, 50]]))
                self.assertEqual((result["observed_ms"], result["pause_ms"]), (30, 10))
                self.assertIsNone(result["wall_ms"])
                self.assertIsNone(result["unclassified_ms"])
                self.assertEqual(result["interval_coverage"], "1/2")
                self.assertEqual(result["interval_excluded"], {reason: 1})

    def test_installed_timing_preserves_distinct_pause_events_and_rejects_revision_conflicts(self):
        fixture = ROOT / "tests/fixtures/deliver-spec/reviewer-unavailable-isolated-verifier.json"
        case = json.loads(fixture.read_text())
        review, verification = case["comments"]
        pause = {key: review[key] for key in ("author", "spec", "ticket", "pr", "head")}
        pause.update(id="pause-1", stage="pause", attempt=0, reason="private-pause-reason")
        second_pause = dict(pause, id="pause-2")
        aliased_pause = dict(pause, duplicate_ids=["pause-alias"])
        alias = dict(pause, id="pause-alias")
        revision_only_pause = dict(pause, revision=pause["head"])
        revision_only_pause.pop("head")
        wrong_pause = dict(second_pause, revision="old")
        wrong_review = dict(review, revision="old")
        samples = {
            review["id"]: dict(revision="b1", intervals_ms=[["active", 0, 10]]),
            verification["id"]: dict(revision="b1", intervals_ms=[["ci", 90, 100]]),
            "pause-1": dict(revision="b1", intervals_ms=[["pause", 10, 30]]),
            "pause-2": dict(revision="b1", intervals_ms=[["pause", 50, 80]]),
        }

        def run(script, data):
            path = self.write_json("pause-binding.json", data)
            result = self.run_installed("deliver-spec", f"scripts/{script}.py", str(path), "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn("private-pause-reason", result.stdout)
            return json.loads(result.stdout)

        for events, local_usage, expected in [
            ([review, verification, pause, second_pause, dict(pause)], samples, ("2/2", 20, 50, 30)),
            ([review, verification, pause, second_pause, dict(pause, reason="Changed reason")],
             samples, ("1/2", 20, 30, 50)),
            ([review, verification, alias, aliased_pause], dict(samples, **{"pause-alias": samples["pause-1"]}),
             ("1/1", 20, 20, 60)),
            ([review, verification, aliased_pause, alias], dict(samples, **{"pause-alias": samples["pause-2"]}),
             ("0/1", 20, None, 80)),
            ([review, verification, pause, dict(pause, evidence="Conflicting evidence")], samples,
             ("0/1", 20, None, 80)),
            ([dict(review, revision=None), verification, dict(pause, revision=None)], samples,
             ("1/1", 20, 20, 60)),
            ([dict(review, revision=""), verification, dict(pause, revision="")], samples,
             ("1/1", 20, 20, 60)),
            ([review, verification, revision_only_pause], samples, ("1/1", 20, 20, 60)),
            ([review, verification, revision_only_pause, dict(pause, revision=None)], samples,
             ("1/1", 20, 20, 60)),
            ([review, verification, dict(aliased_pause, revision=None), dict(alias, revision="b1")], samples,
             ("1/1", 20, 20, 60)),
            ([review, verification, pause, wrong_pause], dict(samples, **{
                "pause-2": dict(samples["pause-2"], revision="old"),
            }), ("1/2", 20, 20, 60)),
            ([wrong_review, verification, pause], dict(samples, **{
                review["id"]: dict(samples[review["id"]], revision="old"),
            }), ("1/1", 10, 20, None)),
        ]:
            dossier = run("check_dossier", dict(case, comments=events))
            for data in (dict(case, entries=events), dossier):
                with self.subTest(expected=expected, reconstructed=data is dossier):
                    timing = run("summarize_metrics", dict(data, local_usage=local_usage))["execution_usage"]
                    fields = ("pause_coverage", "observed_ms", "pause_ms", "unclassified_ms")
                    self.assertEqual(tuple(timing[field] for field in fields), expected)

    def test_installed_timing_requires_an_attributable_event_id(self):
        fixture = ROOT / "tests/fixtures/deliver-spec/reviewer-unavailable-isolated-verifier.json"
        case = json.loads(fixture.read_text())
        review, verification = case["comments"]
        pause = {key: review[key] for key in ("author", "spec", "ticket", "pr", "head")}
        pause.update(stage="pause", attempt=0)

        def sample(spans):
            return dict(revision="b1", interval_clock="fixture-clock", intervals_ms=spans)

        work = sample([["active", 0, 30], ["ci", 30, 80]])
        samples = {
            review["id"]: work,
            verification["id"]: sample([["tool", 70, 100]]),
        }

        def run(script, data):
            path = self.write_json("timing-event-id.json", data)
            result = self.run_installed("deliver-spec", f"scripts/{script}.py", str(path), "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)

        def check_timing(events, local_usage, expected):
            dossier = run("check_dossier", dict(case, comments=events))
            for data in (dict(case, entries=events), dossier):
                with self.subTest(reconstructed=data is dossier):
                    timing = run("summarize_metrics", dict(data, local_usage=local_usage))["execution_usage"]
                    self.assertEqual({key: timing[key] for key in expected}, expected)

        unknown_pause = dict(pause_coverage="0/1", pause_excluded={"missing": 1},
                             observed_ms=100, wall_ms=100, pause_ms=None, unclassified_ms=0)
        known_pause = dict(pause_coverage="1/1", pause_excluded={},
                           observed_ms=100, wall_ms=300, pause_ms=100, unclassified_ms=100)
        stopped = sample([["pause", 200, 300]])
        for malformed in (None, "", " \t"):
            with self.subTest(malformed_id=malformed):
                event = dict(pause, id=malformed, duplicate_ids=[malformed])
                check_timing([review, verification, event],
                             dict(samples, **{str(malformed): stopped}), unknown_pause)
                check_timing([dict(review, id=malformed, duplicate_ids=[malformed]), verification],
                             {verification["id"]: samples[verification["id"]], str(malformed): work},
                             dict(interval_coverage="1/2", interval_excluded={"missing": 1},
                                  observed_ms=30, wall_ms=None, unclassified_ms=None))

        complete_work = dict(interval_coverage="2/2", interval_excluded={}, observed_ms=100, wall_ms=100)
        unbound = dict(review, id=None, ambiguous_binding=True)
        for reviews in ([unbound, review], [review, unbound]):
            with self.subTest(unbound_first=reviews[0] is unbound):
                check_timing([*reviews, verification], samples, complete_work)

        ambiguous = dict(unbound, duplicate_ids=[review["id"]])
        for reviews in ([ambiguous, review], [review, ambiguous]):
            with self.subTest(ambiguous_first=reviews[0] is ambiguous):
                check_timing([*reviews, verification], samples,
                             dict(interval_coverage="1/2", observed_ms=30, wall_ms=None))

        conflicting_revision = dict(review, id=None, revision="old")
        for reviews in ([conflicting_revision, review], [review, conflicting_revision]):
            with self.subTest(unbound_revision_first=reviews[0] is conflicting_revision):
                dossier = run("check_dossier", dict(case, comments=[*reviews, verification]))
                timing = run("summarize_metrics", dict(dossier, local_usage=samples))["execution_usage"]
                self.assertEqual({key: timing[key] for key in complete_work}, complete_work)

        for event, key in ((dict(pause, id="pause-1"), "pause-1"),
                           (dict(pause, id="pause-1", duplicate_ids=["", 42]), "42"),
                           (dict(pause, id=" ", duplicate_ids=["pause-alias"]), "pause-alias")):
            with self.subTest(event=event):
                check_timing([review, verification, event],
                             dict(samples, **{key: stopped, "": sample([["pause", 300, 400]])}),
                             known_pause)

        first = dict(pause, id=None, duplicate_ids=["pause-a"])
        second = dict(pause, id=None, duplicate_ids=["pause-b"])
        replay = dict(pause, id="pause-a")
        legacy_replay = {key: value for key, value in replay.items() if key != "attempt"}
        for pauses in ([first, legacy_replay], [legacy_replay, first]):
            check_timing([review, verification, *pauses], dict(samples, **{"pause-a": stopped}), known_pause)
        check_timing([review, verification, first, second, replay],
                     dict(samples, **{"pause-a": stopped, "pause-b": sample([["pause", 400, 500]])}),
                     dict(pause_coverage="2/2", pause_excluded={}, observed_ms=100,
                          wall_ms=500, pause_ms=200, unclassified_ms=200))

    def test_local_usage_preserves_installed_round(self):
        fixture = ROOT / "tests/fixtures/deliver-spec/reviewer-unavailable-isolated-verifier.json"
        case = json.loads(fixture.read_text().replace('"#93"', '"#201"'))
        case["comments"][0]["id"] = 123
        gh = SimulatedGitHub(spec_id=case["spec"])
        gh.open_pr(case["ticket"], case["pr"], case["current_head"])
        gh.tickets[case["ticket"]]["comments"] = [
            dict(comment, kind=comment["stage"]) for comment in case["comments"]
        ]
        sample = dict(model="example-1", source="harness", input_tokens=100, cached_input_tokens=60,
                      output_tokens=20, duration_ms=450, revision="b1", session_id="private-id")

        def run(script, data, *options):
            path = self.write_json("round.json", data)
            result = self.run_installed("deliver-spec", f"scripts/{script}.py", str(path), "--json", *options)
            self.assertNotIn("private-id", result.stderr)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn("private-id", result.stdout)
            return json.loads(result.stdout)

        def replay(usage, *options):
            dossier = run("check_dossier", dict(case, **usage), *options)
            metrics = run("summarize_metrics", dict(dossier, **usage), *options)
            decision = run("plan_next_action", dict(gh.snapshot(), **usage))
            self.assertEqual(dossier["entries"][1]["verdict"], "PASS")
            self.assertEqual(dossier["merge_gate"], "eligible_for_merge_gate")
            observed = dossier.pop("stage_usage")
            self.assertEqual(metrics.pop("stage_usage"), observed)
            executions = metrics.pop("execution_usage")
            cost = metrics.pop("cost_per_accepted_spec")
            return (dossier, metrics, decision), observed, executions, cost

        baseline, legacy, empty, missing = replay({})

        def token_count(incoming, cached, outgoing):
            counts = dict(input_tokens=incoming, cached_input_tokens=cached, output_tokens=outgoing)
            return dict(type="event_msg", payload=dict(type="token_count", info=dict(total_token_usage=counts)))

        window = dict(version=1, spec="#88", ticket="#201", event="123", revision="b1", attempt=0,
                      start=1, end=2, session_id="private-id",
                      records=[token_count(1, 0, 0), token_count(20, 5, 4),
                               token_count(120, 65, 24), token_count(500, 65, 30)])
        path = self.write_json("private-id.json", window)
        options = ("--codex-window", str(path))
        unchanged, measured, executions, _ = replay({}, *options)
        self.assertEqual(unchanged, baseline)
        self.assertEqual(measured["coverage"]["total_tokens"], "1/2")
        self.assertEqual(executions["token_coverage"], "1/2")
        row = measured["rows"][0]
        for key in ("input_tokens", "cached_input_tokens", "output_tokens", "source"):
            self.assertEqual(row[key], sample[key])
        self.assertEqual(row["total_tokens"], 120)

        def assert_unverified(script, data, **changes):
            self.write_json(path.name, dict(window, **changes))
            report = run(script, data, *options)
            self.assertEqual(report["stage_usage"]["codex_import"], "unverified_binding")
            self.assertTrue(all(row["total_tokens"] is None for row in report["stage_usage"]["rows"]))
            if script == "check_dossier":
                assert_unverified("summarize_metrics", report, **changes)
            if "execution_usage" in report:
                self.assertEqual(report["execution_usage"]["token_coverage"], "0/1")

        event = baseline[0]["entries"][0]
        for ticket, attempt, requested in [(None, 0, 0), ("#201", -1, -1), ("#201", False, 0)]:
            with self.subTest(ticket=ticket, attempt=attempt):
                data = dict(spec="#88", entries=[dict(event, attempt=attempt)])
                if ticket:
                    data["ticket"] = ticket
                assert_unverified("summarize_metrics", data, ticket=ticket, attempt=requested)

        for script, field, data in [("check_dossier", "comments", case),
                                    ("summarize_metrics", "entries", baseline[0])]:
            verification = data[field][1]
            conflicts = [dict(verification, ticket="#202"), dict(verification, pr="#105")]
            if script == "check_dossier":
                conflicts.append({key: value for key, value in verification.items() if key != "ticket"})
            for conflict in conflicts:
                for pair in ([verification, conflict], [conflict, verification]):
                    with self.subTest(script=script, first=pair[0] == verification, conflict=conflict):
                        assert_unverified(script, dict(data, **{field: pair}), event="c-verify-b1")

        verification = case["comments"][1]
        conflicts = [dict(verification, author=author) for author in ("other", None, [])]
        conflicts.extend({k: v for k, v in verification.items() if k != field} for field in ("spec", "ticket"))
        conflicts.append(dict(verification, revision=None))
        for excluded in conflicts:
            for pair in ([verification, excluded], [excluded, verification]):
                for script, field in [("summarize_metrics", "entries"), ("check_dossier", "comments")]:
                    with self.subTest(script=script, first=pair[0] == verification, conflict=excluded):
                        assert_unverified(script, dict(case, **{field: pair}), event="c-verify-b1")

        for conflict in [dict(verification, verdict="FAIL"), dict(verification, evidence="different")]:
            for pair in ([verification, conflict], [conflict, verification]):
                for script, field in [("summarize_metrics", "entries"), ("check_dossier", "comments")]:
                    with self.subTest(script=script, conflict=conflict, first=pair[0] == verification):
                        assert_unverified(script, dict(case, **{field: pair}), event="c-verify-b1")

        completed = dict(verification, stage="correction_reservation", executed=True, resulting_head="b2")
        for other in (dict(completed, resulting_head="b3"), dict(completed, evidence="different")):
            for pair in ([completed, other], [other, completed]):
                dossier = run("check_dossier", dict(case, comments=pair), *options)
                for report in (dossier, run("summarize_metrics", dossier, *options),
                               run("summarize_metrics", dict(case, entries=pair), *options)):
                    self.assertEqual(report["stage_usage"]["codex_import"], "unverified_binding")
        pending = dict(completed, executed=False, resulting_head=None)
        resumed = run("summarize_metrics", dict(case, entries=[pending, completed]), *options)
        self.assertEqual(resumed["stage_usage"]["codex_import"], "imported")

        # A conflict under any alias of a merged event reaches every alias in both reports.
        for group in ([verification, dict(verification, id="other"), dict(verification, evidence="incompatible")],
                      [completed, dict(completed, id="other", resulting_head="b3")]):
            for items in itertools.permutations(group):
                for alias in ("other", "c-verify-b1"):
                    with self.subTest(items=items, alias=alias):
                        self.write_json(path.name, dict(window, event=alias))
                        dossier = run("check_dossier", dict(case, comments=list(items)), *options)
                        for report in (dossier, run("summarize_metrics", dossier, *options),
                                       run("summarize_metrics", dict(case, entries=list(items)), *options)):
                            self.assertEqual(report["stage_usage"]["codex_import"], "unverified_binding")
        copy = [verification, dict(verification, id="other")]
        self.write_json(path.name, dict(window, event="other"))
        dossier = run("check_dossier", dict(case, comments=copy), *options)
        for report in (dossier, run("summarize_metrics", dict(case, entries=copy), *options)):
            self.assertEqual(report["stage_usage"]["codex_import"], "imported")

        no_stage = {key: value for key, value in event.items() if key != "stage"}
        assert_unverified("summarize_metrics", dict(baseline[0], entries=[no_stage]))
        contradictory = dict(case["comments"][0], revision="b2")
        assert_unverified("check_dossier", dict(case, comments=[contradictory]))
        assert_unverified("summarize_metrics", dict(baseline[0], entries=[contradictory]), revision="b2")
        self.write_json(path.name, window)
        manual = {"local_usage": {"123": dict(sample, source="manual", input_tokens=200)}}
        unchanged, conflict, executions, _ = replay(manual, *options)
        self.assertEqual(unchanged, baseline)
        self.assertEqual(conflict["codex_import"], "manual_conflict")
        self.assertEqual(conflict["rows"][0]["total_tokens"], 220)

        for change, reason in [
            (None, "unavailable"),
            (dict(version=3), "unsupported_version"),
            (dict(start=None), "invalid_bounds"),
            (dict(records=[None, None, window["records"][2]]), "invalid_counter"),
            (dict(records=[None, token_count(200, 0, 0), window["records"][2]]), "invalid_counter"),
            (dict(start=0, records=[token_count(20, 5, 4), token_count(5, 1, 1),
                                    window["records"][2]]), "invalid_counter"),
            (dict(attempt=1), "unverified_binding"),
        ]:
            with self.subTest(change=change):
                if change is None:
                    path.unlink()
                else:
                    self.write_json(path.name, dict(window, **change))
                unchanged, unknown, executions, _ = replay({}, *options)
                self.assertEqual(unchanged, baseline)
                self.assertEqual(executions, empty)
                self.assertEqual(unknown["coverage"]["total_tokens"], "0/2")
                self.assertEqual(unknown["codex_import"], reason)

        actual, usage, partial, _ = replay({"local_usage": {"123": sample}})
        self.assertEqual(empty["token_coverage"], "0/2")
        self.assertEqual(partial["token_coverage"], "1/2")
        self.assertIsNone(partial["total_tokens"])
        self.assertIsNone(missing["value"])
        instrumented, _, observed, cost = replay({
            "local_usage": {
                "123": dict(sample, intervals_ms=[["active", 0, 450]]),
                "c-verify-b1": dict(sample, intervals_ms=[["ci", 450, 900]]),
            },
            "local_cohort": [
                dict(id="a", spec="#88", accepted=True, cost=dict(value=8, unit="USD")),
                dict(id="b", spec="#91", accepted=False, cost=dict(value=2, unit="USD")),
            ],
        })
        self.assertEqual(instrumented, baseline)
        self.assertEqual(observed["total_tokens"], 240)
        self.assertEqual(observed["wall_ms"], 900)
        self.assertEqual(cost["value"], 10)
        self.assertEqual(actual, baseline)
        self.assertEqual(legacy["coverage"]["model"], "0/2")
        self.assertEqual(usage["coverage"]["model"], "1/2")
        review, verification = usage["rows"]
        self.assertEqual(review["stage"], "delivery_review")
        for key, value in sample.items():
            if key != "session_id":
                self.assertEqual(review[key], value)
        self.assertEqual(review["total_tokens"], 120)
        self.assertIsNone(verification["input_tokens"])
        self.assertEqual(verification["unknown"]["input_tokens"], "missing")
        case["comments"].append(dict(case["comments"][0], id="retry"))
        _, resumed, _, _ = replay({"local_usage": {"retry": sample}})
        self.assertEqual(resumed, usage)
        case["comments"].append(dict(case["comments"][1], id="another", evidence="new evidence"))
        _, separate, _, _ = replay({"local_usage": {"c-verify-b1": sample, "another": dict(sample, input_tokens=200)}})
        self.assertEqual([row["input_tokens"] for row in separate["rows"]], [None, 100, 200])
        for private in ("transcript.jsonl", "12345678-1111-1111-1111-123456789abc"):
            _, filtered, _, _ = replay({"local_usage": {"123": dict(sample, model=private)}})
            self.assertNotIn(private, json.dumps(filtered))
            self.assertEqual(filtered["rows"][0]["unknown"]["model"], "invalid")

    def test_installed_codex_observation_lifecycle(self):
        fixture = ROOT / "tests/fixtures/deliver-spec/reviewer-unavailable-isolated-verifier.json"
        template = json.loads(fixture.read_text().replace('"#93"', '"#201"'))
        review, verification = [dict(comment, kind=comment["stage"]) for comment in template["comments"]]
        markers = ("private-export-marker", "private-stream-marker", "private-payload-marker")
        with tempfile.TemporaryDirectory(prefix="adapter-state-") as state:
            private = Path(state)
            window = private / f"{markers[0]}.json"
            alternate = private / "incremental-fixture-v1.json"
            source = ROOT / "tests/fixtures/deliver-spec/produce_incremental_usage.py"
            alternate.write_bytes(subprocess.check_output([sys.executable, str(source), review["id"], "b1"]))
            alternate_before = alternate.read_bytes()

            def invoke(script, data, *options, rejected=None):
                path = self.write_json(f"{script}.json", data)
                proc = self.run_installed("deliver-spec", f"scripts/{script}.py", str(path),
                                          "--json", *options)
                for marker in markers:
                    self.assertNotIn(marker, proc.stdout + proc.stderr)
                self.assertEqual(proc.returncode, int(rejected is not None), proc.stderr)
                if rejected is not None:
                    self.assertEqual(proc.stdout, "")
                    self.assertIn(rejected, proc.stderr)
                    return None
                return json.loads(proc.stdout)

            def export(records, *bounds):
                counts = [dict(type="event_msg", payload=dict(type="token_count", info=dict(
                    total_token_usage=dict(input_tokens=incoming, cached_input_tokens=cached,
                                            output_tokens=outgoing)))) for incoming, cached, outgoing in records]
                # A synthetic canary in an unused field must stay local; real exports are metadata-only.
                counts[0]["payload"]["unused"] = markers[2]
                return dict(id=markers[1], records=counts, bounds=bounds)

            def bound(stage, start, end):
                return dict(spec=template["spec"], ticket=template["ticket"], pr=template["pr"],
                            stage=stage, revision="b1", attempt=0, start=start, end=end)

            # Independent expectations: review 100 input, 60 cached, 20 output;
            # verification 30 input, 10 cached, 7 output. The final 900 input is outside both bounds.
            counts = [(20, 5, 4), (120, 65, 24), (150, 75, 31), (1050, 75, 31)]
            during_pause = export(counts[:2], bound("delivery_review", 0, 1), bound("verification", 1, None))
            resumed = export(counts, bound("delivery_review", 0, 1), bound("verification", 1, 2))

            def journey(mode):
                gh = SimulatedGitHub(spec_id=template["spec"])
                ticket = gh.tickets[template["ticket"]]
                controls = []

                def plan(action, reason=None):
                    # The parent spec for this rehearsal contains one ticket and no transversal journey.
                    snapshot = dict(gh.snapshot(), tickets=[ticket], transversal_acceptance={})
                    decision = invoke("plan_next_action", snapshot)
                    self.assertEqual(decision["action"], action, decision["reason"])
                    if reason is not None:
                        self.assertEqual(decision["reason"], reason)
                    self.assertEqual(decision["attempts_used"], 0)
                    self.assertTrue(decision["live_recheck_required"])
                    controls.append(decision)
                    return decision

                def dossier_input():
                    return dict(template, comments=ticket["comments"])

                def observe(streams, statuses, totals):
                    options = ("--codex-window", str(window)) if mode != "off" else ()
                    if mode == "broken":
                        window.write_text(f'{{"broken":"{markers[2]}"', encoding="utf-8")
                    elif mode == "on":
                        window.write_text(json.dumps(dict(version=2, streams=streams)), encoding="utf-8")
                    dossier = invoke("check_dossier", dossier_input(), *options)
                    pr = ticket["linked_prs"][0]
                    accepted = ticket["state"] == "closed" and pr["merged"] and gh.base_synced
                    outcome = dict(id=ticket["id"], accepted=accepted)
                    if accepted:
                        outcome["accepted_revision"] = pr["merged_head"]
                    metrics = invoke("summarize_metrics", dict(dossier, tickets=[outcome]), *options)
                    usage = dossier.pop("stage_usage")
                    self.assertEqual(metrics.pop("stage_usage"), usage)
                    execution = metrics.pop("execution_usage")
                    self.assertEqual(dossier["handoff_count"], 2)
                    self.assertEqual(metrics["published_destinations"], [])
                    self.assertEqual(metrics["side_effects_executed"], [])
                    self.assertFalse(metrics["external_telemetry_collected"])
                    self.assertEqual(metrics["delivery_outcome"]["tickets_in_scope"], 1)
                    self.assertEqual(metrics["delivery_outcome"]["accepted_tickets"], int(accepted))
                    # Dossier rows include control records. Execution coverage counts work only.
                    work = sum(total is not None for total in totals)
                    counted = work if mode == "on" else 0
                    self.assertEqual(usage["coverage"]["total_tokens"], f"{counted}/{len(totals)}")
                    self.assertEqual(execution["token_coverage"], f"{counted}/{work}")
                    if mode == "on":
                        self.assertEqual([row["status"] for row in usage["codex_import"]["bounds"]], statuses)
                        self.assertEqual([row["total_tokens"] for row in usage["rows"]], totals)
                    else:
                        self.assertEqual(usage.get("codex_import"), "unavailable" if mode == "broken" else None)
                        self.assertTrue(all(row["total_tokens"] is None for row in usage["rows"]))
                    controls.extend((dossier, metrics))
                    return dossier, usage, execution

                plan("deliver_ticket")
                gh.open_pr(template["ticket"], template["pr"], "b1", ci_status="pending")
                self.assertEqual(plan("verify_pr")["head"], "b1")
                ticket["comments"].append(review)
                pause = dict(id="c-pause", kind="pause", stage="pause", author=gh.orchestrator_identity,
                             spec=gh.spec_id, ticket=template["ticket"], pr=template["pr"], head="b1",
                             attempt=0, attempts_used=0, reason="Verification interrupted",
                             evidence="Resume isolated verification")
                ticket["comments"].append(pause)
                decision = plan("pause", "attributable_pause_active")
                self.assertEqual((decision["ticket"], decision["pr"], decision["pause_target"]),
                                 (template["ticket"], template["pr"], "pr"))
                self.assertIn("Resume isolated verification", decision["evidence"])
                observe([during_pause], ["imported", "open"], [120, None])

                # A new planner process reconstructs the round and still requires PR verification.
                pause["resolved"] = True
                plan("verify_pr")
                observe([during_pause, resumed], ["imported", "pending"], [120, None])
                ticket["comments"].append(verification)
                plan("wait_for_ci", "ci_pending_on_verified_head")
                gh.push_new_head(template["ticket"], template["pr"], "b1", ci_status="green")
                merge = plan("merge_pr", "verified_and_ci_green")
                ticket["comments"].append(dict(
                    id="c-merge-intent", kind="merge_intent", stage="merge_intent",
                    author=gh.orchestrator_identity, spec=merge["spec"], ticket=merge["ticket"],
                    pr=merge["pr"], head=merge["head"], attempt=0, evidence=merge["evidence"][0],
                ))
                gh.merge_pr(template["ticket"], template["pr"], "merged-base")
                gh.base_synced = False
                plan("sync_base", "local_base_behind_remote")
                gh.base_synced = True
                close = plan("complete_spec")
                self.assertEqual((close["head"], close["acceptance_status"]), ("merged-base", "accepted"))
                dossier, usage, execution = observe([during_pause, resumed, resumed],
                                                    ["imported", "imported"], [120, None, 37, None])
                if mode == "on":
                    self.assertEqual(execution["total_tokens"], 157)
                    fields = ("input_tokens", "cached_input_tokens", "output_tokens")
                    self.assertEqual([tuple(row[key] for key in fields) for row in usage["rows"]],
                                     [(100, 60, 20), (None, None, None), (30, 10, 7), (None, None, None)])
                self.assertEqual(gh.published_real_prs, 0)
                controls.extend((ticket["comments"], template["handoffs"]))
                for marker in markers:
                    self.assertNotIn(marker, json.dumps(controls))
                return controls, dossier_input(), dossier

            window.touch(mode=0o600)
            baseline, _, _ = journey("off")
            broken, _, _ = journey("broken")
            enabled, dossier_input, dossier = journey("on")
            self.assertEqual(enabled, baseline)
            self.assertEqual(broken, baseline)

            # The handoff checker rejects private history without printing its contents.
            for field, value, diagnostic in (
                ("private_transcript", markers[2], "forbidden private log/transcript field"),
                ("scope_source", markers[2], ".scope_source: expected 'user_invocation'"),
                ("spec", markers[2], ".spec: must match authorized spec"),
                ("ticket", markers[2], ".ticket: must match authorized ticket"),
                ("pr", markers[2], ".pr: must match authorized PR"),
                ("permitted_actions", [markers[2]], ".permitted_actions: unauthorized actions"),
                (markers[2], {"private_transcript": "synthetic text"}, "forbidden private log/transcript field"),
            ):
                with self.subTest(field=field):
                    unsafe = dict(template["handoffs"][1], **{field: value})
                    invoke("check_dossier", dict(dossier_input, handoffs=[unsafe]), rejected=diagnostic)

            # Disabling import leaves both adapters' files and the public evidence in place.
            disabled = invoke("check_dossier", dossier_input)
            self.assertEqual(disabled["stage_usage"]["coverage"]["total_tokens"], "0/4")
            self.assertTrue(window.is_file())
            subprocess.run(["rm", "--", str(window)], check=True)
            self.assertFalse(window.exists())
            self.assertEqual(alternate.read_bytes(), alternate_before)
            self.assertEqual(invoke("check_dossier", dossier_input), disabled)
            missing = invoke("check_dossier", dossier_input, "--codex-window", str(window))
            self.assertEqual(missing["stage_usage"].pop("codex_import"), "unavailable")
            self.assertEqual(missing, disabled)
            local_usage = json.loads(alternate_before)
            retained = invoke("summarize_metrics", dict(dossier, **local_usage))["stage_usage"]
            self.assertEqual(retained["rows"][0]["adapter"], "incremental-fixture-v1")
            self.assertEqual(retained["coverage"]["total_tokens"], "1/4")

    def test_installed_closeout_reports_observed_profile_consumption_and_quality(self):
        fixture = ROOT / "tests/fixtures/deliver-spec/metrics/three-tickets-interrupted-reservation-partial-window.json"
        case = json.loads(fixture.read_text())
        first, second, failed, reservation, _ = case["entries"]
        failed["revision"] = reservation["revision"] = "a92"
        reservation.update(executed=True, resulting_head="b92")
        retry = dict(failed, id="retry", revision="b92", attempt=1, verdict="INCONCLUSIVE")
        case["entries"].extend([retry, dict(retry)])
        case["local_usage"] = {
            event["id"]: dict(revision=event["revision"], input_tokens=8, cached_input_tokens=4,
                              output_tokens=2, intervals_ms=[["active", index * 5, index * 5 + 10]])
            for index, event in enumerate([first, second, failed, reservation, retry])
        }
        case["local_findings"] = {failed["id"]: [
            dict(id="D1", kind="confirmed_defect", sequence=1, journey_id="J1",
                 revision=failed["revision"], impact="high", evidence="verify-pr-replay")
        ]}
        accepted = dict(id="r1", spec="#88", accepted=True, cost=dict(value=8, unit="USD"))
        unsuccessful = dict(id="r2", spec="#88", accepted=False, cost=dict(value=2, unit="USD"))
        case["local_cohort"] = [accepted, unsuccessful, accepted]
        path = self.write_json("closeout.json", case)

        gh = SimulatedGitHub(spec_id="#88")
        gh.open_pr("#201", "#301", "rev")
        snapshot = self.write_json("snapshot.json", gh.snapshot())
        suite = self.write_json("suite.json", dict(expected=0, state="complete", cases=[]))
        history = self.consumer / "private-profile-history.jsonl"
        profile = self.run_installed("deliver-spec", "scripts/run_profile.py", str(snapshot),
                                     str(suite), str(history), "--light")
        self.assertEqual(profile.returncode, 0, profile.stderr)
        observed = json.loads(profile.stdout)
        self.assertEqual(observed["decision"], self.plan_next(gh, "baseline.json"))
        self.assertEqual(observed["profile"]["requested"], "Light")
        self.assertEqual(observed["profile"]["effective"], "Standard")
        source = observed["profile"]
        with history.open("a", encoding="utf-8") as log:
            for record in (dict(source, spec="#99", effective="Light"),
                           dict(source, spec=" #88 ", ticket=" #201 "),
                           dict(source, effective="private-profile-label"),
                           dict(spec="#88", effective="Light"),
                           dict(source, attempts_used=False, effective="Light"),
                           dict(source, effective="Light", reason="reviewed_compact_gain"),
                           dict(source, requested="Standard", reason="reviewed_compact_gain")):
                log.write(json.dumps(record) + "\n")

        def closeout(*options, use_history=True):
            if use_history:
                options += ("--profile-history", str(history))
            result = self.run_installed("deliver-spec", "scripts/summarize_metrics.py", str(path), *options)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn("private-profile", result.stdout + result.stderr)
            return result.stdout

        history_before = history.read_bytes()
        report = json.loads(closeout("--json"))
        self.assertEqual(history.read_bytes(), history_before)
        self.assertEqual(report["effective_profile"]["status"], "partial")
        self.assertEqual(report["effective_profile"]["observed"], ["Standard"])
        self.assertEqual(report["effective_profile"]["coverage"]["ratio"], "2/7")
        self.assertEqual(report["comparison"], dict(status="descriptive", authorizes_adaptation=False))
        usage = report["execution_usage"]
        self.assertEqual((usage["total_tokens"], usage["token_coverage"]), (50, "5/5"))
        self.assertEqual((usage["wall_ms"], usage["observed_ms"], usage["interval_coverage"]), (30, 30, "5/5"))
        outcome = report["delivery_outcome"]
        self.assertEqual(outcome["first_pass_acceptance"]["ratio"], "2/3")
        self.assertEqual(outcome["executed_corrections"]["ratio"], "1/3")
        self.assertEqual(outcome["inconclusive_verdicts"]["ratio"], "1/4")
        self.assertEqual(report["finding_attribution"]["first_detections"], {"verification": 1})
        self.assertIsNone(report["post_acceptance_effect"]["escape_rate"]["rate"])
        self.assertEqual(report["post_acceptance_effect"]["follow_up_status"], "partial_window_only")
        cost = report["cost_per_accepted_spec"]
        self.assertEqual((cost["value"], cost["unit"], cost["denominator"]), (10, "USD", 1))

        self.write_json(path.name, dict(case, ticket="#201"))
        scoped = json.loads(closeout("--json"))["effective_profile"]
        self.assertEqual(scoped["observed"], ["Standard"])
        self.assertEqual(scoped["coverage"]["ratio"], "2/7")
        self.write_json(path.name, case)

        human = closeout()
        for phrase in ("Effective profiles observed: Standard", "descriptive",
                       "10 USD", "tree tokens 50", "wall_ms 30", "First-pass acceptance: 2/3",
                       "Executed corrections: 1/3", "Inconclusive verdicts: 1/4", "D1 first detected",
                       "Escape rate: pending"):
            self.assertIn(phrase, human)
        for cohort, reason in [
            ([accepted, dict(unsuccessful, cost=None)], "incomplete_cost"),
            ([accepted, dict(unsuccessful, cost=dict(value=2, unit="EUR"))], "mixed_units"),
            ([unsuccessful], "zero_denominator"),
        ]:
            self.write_json(path.name, dict(case, local_cohort=cohort))
            result = json.loads(closeout("--json", use_history=False))
            self.assertEqual(result["effective_profile"]["status"], "not_supplied")
            self.assertEqual(result["cost_per_accepted_spec"]["reason"], reason)
            self.assertIsNone(result["cost_per_accepted_spec"]["value"])
            self.assertEqual(result["delivery_outcome"], outcome)

        history.unlink()
        missing = json.loads(closeout("--json"))
        self.assertEqual(missing["effective_profile"]["status"], "unavailable")
        self.assertEqual(missing["comparison"], report["comparison"])

    @patch.dict("os.environ", {"PATH": ""})
    def test_installed_reports_accept_incremental_producer_without_codex(self):
        fixtures = ROOT / "tests/fixtures/deliver-spec"
        case = json.loads((fixtures / "reviewer-unavailable-isolated-verifier.json").read_text().replace(
            '"#93"', '"#201"'))
        review, verification = case["comments"]
        gh = SimulatedGitHub(spec_id=case["spec"])
        gh.open_pr(case["ticket"], case["pr"], case["current_head"])
        gh.tickets[case["ticket"]]["comments"] = [dict(comment, kind=comment["stage"]) for comment in case["comments"]]

        producer = self.fixtures / "produce_incremental_usage.py"
        shutil.copy2(fixtures / producer.name, producer)

        def produce(*flags):
            result = subprocess.run([sys.executable, str(producer), review["id"], review["head"], *flags],
                                    cwd=self.consumer, capture_output=True, text=True, check=True)
            return json.loads(result.stdout)["local_usage"]

        def token_count(incoming, cached, outgoing):
            counts = dict(input_tokens=incoming, cached_input_tokens=cached, output_tokens=outgoing)
            return dict(type="event_msg", payload=dict(type="token_count", info=dict(total_token_usage=counts)))

        window = self.write_json("codex-window.json", dict(
            version=1, spec=case["spec"], ticket=case["ticket"], event=review["id"],
            revision=review["head"], attempt=0, start=0, end=1,
            records=[token_count(20, 5, 4), token_count(120, 65, 24)],
        ))
        control_sample = dict(revision=verification["head"], source="fixture", input_tokens=7,
                              output_tokens=3, cached_input_tokens=2, duration_ms=20,
                              intervals_ms=[["ci", 40, 60]], interval_clock="fixture-clock")

        def run(script, data, *options):
            path = self.write_json("portable-round.json", data)
            result = self.run_installed("deliver-spec", f"scripts/{script}.py", str(path), "--json", *options)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn("fixture-clock", result.stdout + result.stderr)
            return json.loads(result.stdout)

        def replay(samples, *options):
            local = {"local_usage": {verification["id"]: control_sample, **samples}}
            dossier = run("check_dossier", dict(case, **local), *options)
            rebuilt = run("summarize_metrics", dict(dossier, **local), *options)
            direct = run("summarize_metrics", dict(case, entries=case["comments"], **local), *options)
            planner = run("plan_next_action", dict(gh.snapshot(), **local))
            stage_usage = dossier.pop("stage_usage")
            execution_usage = rebuilt.pop("execution_usage")
            self.assertEqual(stage_usage, rebuilt.pop("stage_usage"))
            self.assertEqual(stage_usage, direct["stage_usage"])
            self.assertEqual(execution_usage, direct["execution_usage"])
            self.assertEqual(dossier["entries"][1]["verdict"], "PASS")
            self.assertEqual(dossier["merge_gate"], "eligible_for_merge_gate")
            return (dossier, rebuilt, planner), stage_usage, execution_usage

        baseline, _, _ = replay({})
        codex_decisions, codex, codex_execution = replay({}, "--codex-window", str(window))
        decisions, incremental, incremental_execution = replay(produce())
        self.assertEqual(codex_decisions, baseline)
        self.assertEqual(decisions, baseline)
        self.assertEqual(codex.pop("codex_import"), "imported")
        self.assertNotIn("codex_import", incremental)
        codex_row, synthetic_row = codex["rows"][0], incremental["rows"][0]
        self.assertEqual((codex_row.pop("source"), codex_row.pop("adapter")), ("harness", "codex"))
        self.assertEqual((synthetic_row.pop("source"), synthetic_row.pop("adapter")),
                         ("fixture", "incremental-fixture-v1"))
        self.assertEqual(synthetic_row["total_tokens"], 120)
        self.assertEqual(synthetic_row["cached_input_tokens"], 60)
        self.assertEqual(incremental, codex)
        self.assertEqual(incremental_execution, codex_execution)
        self.assertEqual(incremental_execution["total_tokens"], 130)
        self.assertEqual(incremental_execution["token_coverage"], "2/2")
        self.assertEqual(decisions[2]["action"], "merge_pr")

        samples = produce()
        sample = samples[review["id"]]
        legacy = {key: value for key, value in sample.items() if key not in ("tree_known", "scope", "counter")}
        case["comments"].append(dict(review, id="review-replay"))
        _, replayed, replay_execution = replay(dict(samples, **{"review-replay": legacy}))
        self.assertEqual(replayed["rows"][0]["total_tokens"], 120)
        self.assertEqual(replay_execution, incremental_execution)
        _, conflicting, conflict_execution = replay(dict(samples, **{"review-replay": dict(legacy, tree_known=False)}))
        self.assertEqual(conflicting["rows"][0]["unknown"]["total_tokens"], "incomplete_counts")
        self.assertEqual(conflicting["rows"][0]["unknown"]["input_tokens"], "conflicting_samples")
        self.assertIsNone(conflict_execution["total_tokens"])
        case["comments"].pop()

        decisions, _, complete_timing = replay(produce("--with-intervals"))
        self.assertEqual(decisions, baseline)
        self.assertEqual(complete_timing["interval_coverage"], "2/2")
        self.assertEqual(complete_timing["wall_ms"], 60)
        self.assertEqual(complete_timing["observed_ms"], 50)

        for flags, cache_known, tree_known, timed in (
            (("--without-cache", "--with-intervals"), False, True, True),
            (("--without-tree", "--with-intervals"), True, False, True),
            ((), True, True, False),
            (("--without-cache", "--without-tree"), False, False, False),
        ):
            with self.subTest(flags=flags):
                decisions, observed, execution = replay(produce(*flags))
                self.assertEqual(decisions, baseline)
                measured, independent = observed["rows"]
                self.assertEqual((measured["input_tokens"], measured["output_tokens"], measured["total_tokens"]),
                                 (100, 20, 120))
                self.assertEqual(independent["duration_ms"], 20)
                self.assertEqual(measured["cached_input_tokens"], 60 if cache_known else None)
                if not cache_known:
                    self.assertEqual(measured["unknown"]["cached_input_tokens"], "missing")
                self.assertEqual(observed["coverage"]["cached_input_tokens"], "2/2" if cache_known else "1/2")
                self.assertEqual(execution["total_tokens"], 130 if tree_known else None)
                self.assertEqual(execution["counted_tokens"], 130 if tree_known else 10)
                self.assertEqual(execution["excluded"], {} if tree_known else {"unknown_tree": 1})
                self.assertEqual(execution["interval_coverage"], "2/2" if timed else "1/2")
                self.assertEqual(execution["interval_excluded"], {} if timed else {"missing_intervals": 1})
                self.assertEqual(execution["activity_ms"]["ci"], 20)
                self.assertEqual(execution["wall_ms"], 60 if timed else None)

    def test_codex_bounds_bind_to_events_confirmed_later(self):
        fixture = ROOT / "tests/fixtures/deliver-spec/reviewer-unavailable-isolated-verifier.json"
        case = json.loads(fixture.read_text().replace('"#93"', '"#201"'))
        case["comments"][0]["id"] = 123
        review, verification = case["comments"]

        def token_count(incoming, cached, outgoing):
            if incoming is None:
                return None
            counts = dict(input_tokens=incoming, cached_input_tokens=cached, output_tokens=outgoing)
            return dict(type="event_msg", payload=dict(type="token_count", info=dict(total_token_usage=counts)))

        def bound(stage, start, end, spec="#88", revision="b1", attempt=0):
            return dict(spec=spec, ticket="#201", stage=stage, revision=revision, attempt=attempt,
                        start=start, end=end, session_id="private-id")

        records = [token_count(*counts) for counts in
                   [(1, 0, 0), (20, 5, 4), (120, 65, 24), (500, 65, 30), (530, 70, 40)]]
        ours = dict(id="private-id-88", records=records,
                    bounds=[bound("delivery_review", 1, 2), bound("verification", 2, 3)])
        # The concurrent spec uses the same directory, ticket number, stage and revision.
        theirs = dict(id="private-id-89", records=[token_count(0, 0, 0), token_count(9000, 0, 900)],
                      bounds=[bound("delivery_review", 0, 1, spec="#89")])
        path = self.consumer / "private-id.json"

        def run(script, data, streams):
            options = ()
            if streams is not None:
                path.write_text(json.dumps(dict(version=2, streams=streams)), encoding="utf-8")
                options = ("--codex-window", str(path))
            report_path = self.write_json("round.json", data)
            result = self.run_installed("deliver-spec", f"scripts/{script}.py", str(report_path), "--json", *options)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn("private-id", result.stdout + result.stderr)
            return json.loads(result.stdout)

        def without_usage(report):
            return {key: value for key, value in report.items() if key not in ("stage_usage", "execution_usage")}

        def replay(streams, comments=None, **extra):
            data = dict(case, comments=comments or case["comments"], **extra)
            dossier = run("check_dossier", data, streams)
            metrics = run("summarize_metrics", dict(dossier, **extra), streams)
            # Import never changes decisions or public content.
            baseline = run("check_dossier", data, None)
            self.assertEqual(without_usage(dossier), without_usage(baseline))
            self.assertEqual(without_usage(metrics),
                             without_usage(run("summarize_metrics", dict(baseline, **extra), None)))
            self.assertEqual(metrics["stage_usage"], dossier["stage_usage"])
            usage = dossier["stage_usage"]
            bounds = [(item["stage"], item["revision"], item["attempt"], item["status"], item.get("event"))
                      for item in usage["codex_import"]["bounds"]]
            totals = {(row["stage"], row["revision"], row["attempt"]): row["total_tokens"] for row in usage["rows"]}
            return bounds, totals, usage, metrics["execution_usage"]

        # A PR inherited from authorized_scope survives reconstruction and binds the same
        # observation whether the local bound explicitly repeats the PR or leaves it implicit.
        scope_case = dict(case, pr=None)
        foreign_check = dict(verification, id="foreign-verify", pr="#999")
        scope_entries = [verification, foreign_check]
        for pr_fields in ({}, {"pr": case["pr"]}):
            stream = dict(ours, records=[token_count(0, 0, 0), token_count(7, 0, 0)],
                          bounds=[dict(bound("verification", 0, 1), **pr_fields)])
            dossier = run("check_dossier", dict(scope_case, comments=scope_entries), [stream])
            for data in (dict(scope_case, entries=scope_entries), dossier):
                metrics = run("summarize_metrics", data, [stream])
                with self.subTest(explicit=bool(pr_fields), reconstructed=data is dossier):
                    execution = metrics["execution_usage"]
                    self.assertEqual((execution["total_tokens"], execution["token_coverage"]), (7, "1/1"))
                    self.assertEqual(metrics["stage_usage"]["codex_import"]["bounds"][0]["status"], "imported")

        # Bounds recorded before the verification comment wait, then bind once it is confirmed.
        early, totals, _, _ = replay([ours, theirs], comments=[review])
        self.assertEqual(early, [("delivery_review", "b1", 0, "imported", "123"),
                                 ("verification", "b1", 0, "pending", None)])
        self.assertEqual(totals, {("delivery_review", "b1", 0): 120})
        bound_both = [("delivery_review", "b1", 0, "imported", "123"),
                      ("verification", "b1", 0, "imported", "c-verify-b1")]
        expected = {("delivery_review", "b1", 0): 120, ("verification", "b1", 0): 386}
        later, totals, usage, executions = replay([ours, theirs])
        self.assertEqual((later, totals), (bound_both, expected))
        review_row = usage["rows"][0]
        self.assertEqual([review_row[key] for key in ("input_tokens", "cached_input_tokens", "output_tokens")],
                         [100, 60, 20])
        self.assertEqual(executions["total_tokens"], 506)

        # The concurrent spec sees only its own stage.
        other = dict(case, spec="#89", comments=[dict(comment, spec="#89") for comment in case["comments"]],
                     authorized_scope=dict(case["authorized_scope"], spec="#89"),
                     handoffs=[dict(item, spec="#89") for item in case["handoffs"]])
        other_dossier = run("check_dossier", other, [ours, theirs])
        self.assertEqual([item["status"] for item in other_dossier["stage_usage"]["codex_import"]["bounds"]],
                         ["imported"])
        self.assertEqual([row["total_tokens"] for row in other_dossier["stage_usage"]["rows"]], [9900, None])

        # Concurrent stages in one stream, or several matching events, stay unattributed.
        shared = dict(ours, bounds=ours["bounds"] + [bound("delivery_review", 1, 3, spec="#89")])
        overlap, totals, _, _ = replay([shared])
        self.assertEqual([item[3] for item in overlap], ["overlapping_bounds", "overlapping_bounds"])
        self.assertEqual(set(totals.values()), {None})
        # An unresolved open stage of another spec, or a separate export of the same stream, also overlaps.
        running = dict(ours, bounds=ours["bounds"] + [bound("delivery_review", 1, None, spec="#89")])
        self.assertEqual([item[3] for item in replay([running])[0]], ["overlapping_bounds"] * 2)
        for start, end, status in [(3, 4, "overlapping_bounds"), (1, 0, "invalid_bounds")]:
            rerun = dict(ours, bounds=[ours["bounds"][0], bound("delivery_review", 1, None, spec="#89"),
                                       bound("delivery_review", start, end, spec="#89")])
            self.assertEqual([item[3] for item in replay([rerun])[0]], [status])
        # A competing closed claim outside its export taints the shared stream, not independent ones.
        negative = dict(ours, bounds=[bound("delivery_review", 1, 3), bound("delivery_review", 1, -1, spec="#89")])
        self.assertEqual([item[3] for item in replay([negative, theirs])[0]], ["invalid_bounds"])
        self.assertEqual([item[3] for item in replay([dict(ours, id="other", bounds=[negative["bounds"][1]]),
                                                      ours])[0]], ["imported"] * 2)
        # Another unresolved claim for the same stage, in this stream or another, is a conflict.
        claim = bound("delivery_review", 0, None)
        for streams in ([dict(ours, bounds=[ours["bounds"][0], claim])],
                        [dict(ours, bounds=[ours["bounds"][0]]), dict(theirs, bounds=[claim])]):
            self.assertEqual(replay(streams)[0], [("delivery_review", "b1", 0, "conflicting_bounds", None)])
        split = [dict(ours, bounds=[bound("delivery_review", 1, 3)]), dict(ours, bounds=[ours["bounds"][1]])]
        self.assertEqual([item[3] for item in replay(split)[0]], ["overlapping_bounds"] * 2)
        # A malformed export of another stream leaves this stream intact, but taints its own bounds.
        endless = {key: value for key, value in theirs["bounds"][0].items() if key != "end"}
        for malformed in ({"spec": "#89"}, endless, dict(theirs["bounds"][0], pr=[])):
            broken = dict(theirs, bounds=theirs["bounds"] + [malformed])
            for streams in ([ours, broken], [broken, ours]):
                self.assertEqual(replay(streams)[:2], (bound_both, expected))
        # A claim for the same stage stays unattributed when malformed or beyond its own export.
        hidden = {key: value for key, value in ours["bounds"][0].items() if key != "end"}
        premature = dict(theirs, id=ours["id"], records=records[:1], bounds=[bound("delivery_review", 0, 2)])
        rival, beyond = bound("delivery_review", 0, 1), bound("delivery_review", 10, None)
        for extra in (dict(theirs, bounds=[hidden]), premature, dict(ours, records=records[:1], bounds=[hidden]),
                      dict(theirs, id=None, bounds=[rival]), dict(theirs, bounds=rival),
                      dict(theirs, records=[], bounds=[beyond]), dict(ours, records=[], bounds=[beyond])):
            for streams in ([dict(ours, bounds=[ours["bounds"][0]]), extra],
                            [extra, dict(ours, bounds=[ours["bounds"][0]])]):
                self.assertEqual(replay(streams)[0][0][3], "invalid_bounds")
        self.assertEqual(replay([premature, dict(ours, bounds=[])])[0][0][3], "invalid_bounds")
        anonymous = dict(ours, id=None, bounds=[bound("delivery_review", 0, None, spec="#89")])
        for streams in ([ours, anonymous], [anonymous, ours]):
            self.assertEqual([item[3] for item in replay(streams)[0]], ["invalid_bounds"] * 2)
        path.write_text(json.dumps(dict(version=2, streams=ours)), encoding="utf-8")
        report = self.run_installed("deliver-spec", "scripts/check_dossier.py", str(self.write_json("round.json", case)),
                                    "--json", "--codex-window", str(path))
        self.assertEqual(json.loads(report.stdout)["stage_usage"]["codex_import"], "invalid_bounds")
        tainted, totals, _, _ = replay([dict(ours, bounds=ours["bounds"] + [None])])
        self.assertEqual([item[3] for item in tainted], ["invalid_bounds"] * 2)
        self.assertEqual(set(totals.values()), {None})
        competing = dict(verification, id="another", evidence="new evidence")
        ambiguous, _, usage, _ = replay([ours], comments=[review, verification, competing])
        self.assertEqual(ambiguous[1], ("verification", "b1", 0, "ambiguous_binding", None))
        self.assertEqual([row["total_tokens"] for row in usage["rows"]], [120, None, None])
        # A claim hidden by ID deduplication still makes the stage ambiguous, in any order.
        collision = [dict(verification, id="collision"), dict(review, id="collision"),
                     dict(review, id="kept", findings=["other"])]
        # A record from outside the round does not compete, and an omitted attempt means attempt 0.
        foreign = dict(review, id="foreign", author="someone-else", findings=["other"])
        elsewhere = dict(review, id="elsewhere", pr="#999", findings=["other"])
        unstated = {key: value for key, value in review.items() if key != "attempt"}
        for comments in ([review, verification, foreign], [review, verification, elsewhere],
                         [unstated, verification]):
            self.assertEqual(replay([ours], comments=comments)[0], bound_both)
            raw = run("summarize_metrics", dict(case, entries=comments), [ours])
            self.assertEqual([item["status"] for item in raw["stage_usage"]["codex_import"]["bounds"]],
                             ["imported"] * 2)
        # A foreign PR never matches, and a bound that names its PR binds only to that PR.
        anonymous_round = {key: value for key, value in case.items() if key != "orchestration_identities"}
        raw = run("summarize_metrics", dict(anonymous_round, entries=[elsewhere]), [ours])
        self.assertEqual(raw["stage_usage"]["codex_import"]["bounds"][0]["status"], "pending")
        other_ticket = dict(verification, id="e", ticket="#202")
        scoped = dict(ours, bounds=[dict(ours["bounds"][1], ticket="#202")])
        for data, status in [(anonymous_round, None), ({k: v for k, v in anonymous_round.items() if k != "ticket"},
                                                       "imported")]:
            raw = run("summarize_metrics", dict(data, entries=[other_ticket]), [scoped])
            self.assertEqual([item["status"] for item in raw["stage_usage"]["codex_import"]["bounds"]],
                             [status] if status else [])
            self.assertEqual(raw["execution_usage"]["total_tokens"], 386 if status else None)
        # An explicit version 1 window is held to the same ticket scope.
        unstated_other = {key: value for key, value in other_ticket.items() if key != "attempt"}
        for ticket, pr, status in [("#202", "#104", "unverified_binding"), ("#201", "#999", "unverified_binding"),
                                   ("#201", "#104", "imported")]:
            path.write_text(json.dumps(dict(version=1, spec="#88", ticket=ticket, event="e", revision="b1", attempt=0,
                                            start=2, end=3, records=records)), encoding="utf-8")
            data = dict(anonymous_round, entries=[dict(unstated_other, ticket=ticket, pr=pr)])
            result = self.run_installed("deliver-spec", "scripts/summarize_metrics.py",
                                        str(self.write_json("round.json", data)), "--json", "--codex-window", str(path))
            self.assertEqual(json.loads(result.stdout)["stage_usage"]["codex_import"], status, result.stderr)
        for pr, status in [("#104", "imported"), ("#999", "pending")]:
            named = dict(ours, bounds=[dict(ours["bounds"][0], pr=pr)])
            self.assertEqual(replay([named])[0][0][3], status)
        opened, closed = dict(bound("delivery_review", 1, None), pr="#999"), dict(ours["bounds"][0], pr="#104")
        for bounds in ([opened, closed, ours["bounds"][1]], [ours["bounds"][1], closed, opened]):
            _, totals, _, _ = replay([dict(ours, bounds=bounds)])
            self.assertEqual(set(totals.values()), {None})
        disputed = [dict(ours, bounds=[ours["bounds"][0]]), dict(ours, bounds=[dict(ours["bounds"][0], pr="#104")])]
        self.assertEqual(replay(disputed)[0][0][3], "conflicting_bounds")
        implicit = [collision[0], {key: value for key, value in collision[1].items() if key != "attempt"}, collision[2]]
        for items in (collision, [collision[1], collision[0], collision[2]], implicit, implicit[1::-1] + implicit[2:]):
            for script, field in [("summarize_metrics", "entries"), ("check_dossier", "comments")]:
                report = run(script, dict(case, **{field: items}), [dict(ours, bounds=[ours["bounds"][0]])])
                self.assertEqual([item["status"] for item in report["stage_usage"]["codex_import"]["bounds"]],
                                 ["ambiguous_binding"])

        # Repeated registration, re-exported streams and an interrupted open bound count once.
        repeated = dict(ours, bounds=[bound("delivery_review", 1, None)] + ours["bounds"] * 2)
        interrupted = dict(ours, records=records[:3], bounds=[ours["bounds"][0], bound("verification", 2, None)])
        for streams in ([repeated], [ours, ours], [ours, theirs, ours], [interrupted, ours]):
            with self.subTest(streams=len(streams)):
                self.assertEqual(replay(streams)[:2], (bound_both, expected))
        open_only = dict(ours, bounds=[bound("delivery_review", 1, None), ours["bounds"][1]])
        self.assertEqual([item[3] for item in replay([open_only])[0]], ["open", "overlapping_bounds"])
        for index, record in [(2, token_count(110, 65, 24)), (2, token_count(120.0, 65, 24)),
                              (0, token_count(True, 0, 0))]:
            rewritten = dict(ours, records=records[:index] + [record] + records[index + 1:])
            for streams in ([ours, rewritten], [rewritten, ours]):
                self.assertEqual([item[3] for item in replay(streams)[0]], ["conflicting_streams"] * 2)
        claimed = [ours, dict(ours, id="private-id-copy")]
        self.assertEqual([item[3] for item in replay(claimed)[0]], ["conflicting_bounds"] * 2)

        # A new attempt or a new revision keeps its own history.
        retries = [dict(review, id="retry-1", attempt=1), dict(review, id="retry-b2", head="b2")]
        retried = dict(ours, records=records + [token_count(600, 80, 50)],
                       bounds=ours["bounds"] + [bound("delivery_review", 3, 4, attempt=1),
                                                bound("delivery_review", 4, 5, revision="b2")])
        history, totals, _, _ = replay([retried], comments=[review, verification] + retries)
        self.assertEqual(history[2:], [("delivery_review", "b1", 1, "imported", "retry-1"),
                                       ("delivery_review", "b2", 0, "imported", "retry-b2")])
        self.assertEqual(totals, expected | {("delivery_review", "b1", 1): 40, ("delivery_review", "b2", 0): 80})

        # Conflicting duplicates, counter resets and gaps never yield deltas, negative or otherwise.
        reset = records[:3] + [token_count(60, 0, 1), token_count(90, 5, 11)]
        gap = records[:2] + [None] + records[3:]
        for streams, status in [
            ([ours, dict(ours, bounds=[bound("delivery_review", 0, 2)])], "conflicting_bounds"),
            ([dict(ours, records=reset, bounds=[bound("delivery_review", 2, 3)])], "invalid_counter"),
            ([dict(ours, records=gap, bounds=[bound("delivery_review", 1, 3)])], "invalid_counter"),
        ]:
            with self.subTest(status=status):
                failed, totals, usage, _ = replay(streams)
                self.assertEqual(failed[0], ("delivery_review", "b1", 0, status, None))
                self.assertIsNone(totals[("delivery_review", "b1", 0)])
        after_reset = dict(ours, records=reset, bounds=[bound("delivery_review", 1, 2),
                                                        bound("verification", 3, 4)])
        self.assertEqual(replay([after_reset])[1], expected | {("verification", "b1", 0): 40})

        sample = dict(revision="b1", source="manual", input_tokens=200, cached_input_tokens=0, output_tokens=20)
        manual, totals, _, _ = replay([ours], local_usage={"123": sample})
        self.assertEqual(manual[0], ("delivery_review", "b1", 0, "manual_conflict", None))
        self.assertEqual(totals[("delivery_review", "b1", 0)], 220)

    def test_installed_codex_bound_ignores_equivalent_work_without_an_event_id(self):
        fixture = ROOT / "tests/fixtures/deliver-spec/reviewer-unavailable-isolated-verifier.json"
        case = json.loads(fixture.read_text())
        review = dict(case["comments"][0], id="round-orch")

        def token_count(incoming, cached, outgoing):
            counts = dict(input_tokens=incoming, cached_input_tokens=cached, output_tokens=outgoing)
            return dict(type="event_msg", payload=dict(type="token_count", info=dict(total_token_usage=counts)))

        bound = dict(spec=review["spec"], ticket=review["ticket"], stage=review["stage"],
                     revision=review["head"], attempt=review["attempt"], start=0, end=1)
        stream = dict(id="fixture-stream", records=[token_count(20, 5, 4), token_count(100, 45, 14)], bounds=[bound])
        window = self.write_json("codex-event-id.json", dict(version=2, streams=[stream]))

        def run(script, data, codex_window):
            path = self.write_json("round.json", data)
            args = ("--codex-window", str(codex_window)) if codex_window is not None else ()
            result = self.run_installed("deliver-spec", f"scripts/{script}.py", str(path), "--json", *args)
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)

        def check(events, status, input_case=case, codex_window=window):
            dossier = run("check_dossier", dict(input_case, comments=events), codex_window)
            raw = run("summarize_metrics", dict(input_case, entries=events), codex_window)
            rebuilt = run("summarize_metrics", dossier, codex_window)
            archive = run("check_dossier", dict(input_case, comments=events), None)
            rebuilt_archive = run("summarize_metrics", archive, codex_window)
            self.assertNotIn("Different public evidence", json.dumps(archive))
            expected_event = "round-orch" if status == "imported" else None
            expected_tokens = 90 if status == "imported" else None
            for name, report in (("dossier", dossier), ("raw", raw), ("rebuilt", rebuilt),
                                 ("rebuilt_without_prior_import", rebuilt_archive)):
                with self.subTest(report=name):
                    usage = report["stage_usage"]
                    self.assertEqual([(row["status"], row.get("event")) for row in usage["codex_import"]["bounds"]],
                                     [(status, expected_event)])
                    measured = [row["total_tokens"] for row in usage["rows"] if row["total_tokens"] is not None]
                    self.assertEqual(measured, [90] if status == "imported" else [])
                    if name != "dossier":
                        self.assertEqual(report["execution_usage"]["total_tokens"], expected_tokens)

        missing = {key: value for key, value in review.items() if key != "id"}
        for event in (missing, *(dict(review, id=value, duplicate_ids=[value]) for value in (None, "", " \t"))):
            with self.subTest(id=event.get("id"), has_id="id" in event):
                check([event], "ambiguous_binding")
                check([event, review], "imported")
                check([review, event], "imported")

        aliased = dict(review, id=" ", duplicate_ids=["round-orch"])
        check([aliased], "imported")
        for event, status in (
            (aliased, "imported"),
            (dict(review, id=None, revision=review["head"]), "imported"),
            (dict(review, id=None, revision=""), "imported"),
            (dict(review, id=None, revision=None), "imported"),
            (dict(review, id=None, executed=False), "ambiguous_binding"),
            (dict(review, id="", evidence="Different public evidence"), "ambiguous_binding"),
            (dict(review, id=" ", findings=["Different review findings"]), "ambiguous_binding"),
            (dict(review, id=None, pr="#199", executed=False), "imported"),
            (dict(review, id=None, ticket="#199", executed=False), "imported"),
            (dict(review, id=None, spec="#199", executed=False), "imported"),
            (dict(aliased, findings=["Conflicting evidence under the same alias"]), "ambiguous_binding"),
            (dict(review, findings=["Conflicting evidence under the same ID"]), "ambiguous_binding"),
            (dict(review, id="other-review", findings=["Other review evidence"]), "ambiguous_binding"),
            (dict(aliased, duplicate_ids=["other-review"], findings=["Other review evidence"]), "ambiguous_binding"),
        ):
            with self.subTest(event=event):
                check([event, review], status)
                check([review, event], status)

        # Unlike a blank revision on the ID-less replay, a blank revision on the
        # identified record cannot verify that source's claim to the bound.
        for revision in (None, ""):
            identified = dict(review, revision=revision)
            for events in ([missing, identified], [identified, missing]):
                check(events, "unverified_binding")

        # Both revision fields can claim this round. Neither field makes a
        # contradictory source eligible to prove execution by itself.
        revision_replays = (
            ("matching head, revision omitted", dict(executed=False), "ambiguous_binding"),
            ("matching head, null revision", dict(revision=None, executed=False), "ambiguous_binding"),
            ("matching head, empty revision", dict(revision="", executed=False), "ambiguous_binding"),
            ("matching head, matching revision", dict(revision="b1", executed=False), "ambiguous_binding"),
            ("matching head, divergent revision", dict(revision="old", executed=False), "ambiguous_binding"),
            ("matching head, blank revision", dict(revision=" ", executed=False), "ambiguous_binding"),
            ("matching head, malformed revision", dict(revision=["old"], executed=False), "ambiguous_binding"),
            ("matching head, divergent public evidence",
             dict(revision="old", evidence="Different public evidence"), "ambiguous_binding"),
            ("matching head, no execution conflict", dict(revision="old"), "ambiguous_binding"),
            ("matching revision, divergent head", dict(head="old", revision="b1"), "ambiguous_binding"),
            ("other head, revision omitted", dict(head="old", executed=False), "imported"),
            ("other head, null revision", dict(head="old", revision=None, executed=False), "imported"),
            ("other head, empty revision", dict(head="old", revision="", executed=False), "imported"),
            ("other head, agreeing revision", dict(head="old", revision="old", executed=False), "imported"),
            ("other head, malformed revision", dict(head="old", revision=["other"], executed=False), "imported"),
            ("other head, divergent revision", dict(head="old", revision="other", executed=False), "imported"),
            ("other PR", dict(pr="#199", revision="old", executed=False), "imported"),
            ("other spec", dict(spec="#199", revision="old", executed=False), "imported"),
            ("other attempt", dict(attempt=1, revision="old", executed=False), "imported"),
        )
        for name, changes, status in revision_replays:
            contradictory = dict(review, id=" ", **changes)
            for events in ([contradictory, review], [review, contradictory]):
                with self.subTest(replay=name, first=events[0] is contradictory):
                    check(events, status)

        for identity in (dict(id="other-review"), dict(id=" ", duplicate_ids=["other-review"]),
                         dict(id="round-orch"), dict(id=" ", duplicate_ids=["round-orch"])):
            contradictory = dict(review, revision="old", executed=False, **identity)
            for events in ([contradictory, review], [review, contradictory]):
                with self.subTest(identity=identity, first=events[0] is contradictory):
                    check(events, "ambiguous_binding")

        # An explicit bound PR can disambiguate a ticket with records from multiple PRs.
        no_pr_case = dict(case, pr=None, authorized_scope=dict(case["authorized_scope"], pr=None), handoffs=[])
        pr_window = self.write_json("codex-event-pr.json", dict(
            version=2, streams=[dict(stream, bounds=[dict(bound, pr=review["pr"])])]))
        other_pr = dict(review, id=None, pr="#199", executed=False)
        for events in ([other_pr, review], [review, other_pr]):
            check(events, "ambiguous_binding", no_pr_case)
            check(events, "imported", no_pr_case, pr_window)

        # An authorization-only PR that the dossier redacts cannot leak through rejections.
        private_pr = "https://private.example.invalid/internal/repo/pull/104"
        private_case = dict(no_pr_case, authorized_scope=dict(case["authorized_scope"], pr=private_pr))
        scoped_review = {key: value for key, value in review.items() if key != "pr"}
        scoped_comments = [scoped_review, dict(scoped_review, id=None, executed=False)]
        archived = run("check_dossier", dict(private_case, comments=scoped_comments), None)
        self.assertIsNone(archived["pr"])
        self.assertNotIn(private_pr, json.dumps(archived))
        check(scoped_comments, "ambiguous_binding", private_case)

        # Verification evidence is compared with the same rules as delivery reviews.
        verification = dict(case["comments"][1], id="round-orch")
        verification_window = self.write_json("codex-verification.json", dict(
            version=2, streams=[dict(stream, bounds=[dict(bound, stage="verification")])]))
        for copy, expected in ((dict(verification, id=None), "imported"),
                               (dict(verification, id=None, executed=False), "ambiguous_binding"),
                               (dict(verification, id=None, evidence="Different verification"), "ambiguous_binding")):
            for events in ([copy, verification], [verification, copy]):
                check(events, expected, case, verification_window)

    def test_execution_tree_keeps_child_of_unmeasured_execution(self):
        parent = dict(id="p", spec="#88", ticket="#201", stage="delivery_review", revision="b1")
        child = dict(parent, id="c", stage="verification")
        sample = dict(revision="b1", source="fixture", input_tokens=13, cached_input_tokens=0,
                      output_tokens=3, parent_id="p")

        for parent_sample, expected in (
            ({}, (16, None, "1/2", {"incomplete_counts": 1})),
            ({"p": dict(revision="b1", input_tokens=0, output_tokens=0)}, (16, 16, "2/2", {})),
            ({"p": dict(revision="other", input_tokens=0, output_tokens=0)},
             (None, None, "0/2", {"incomplete_counts": 1, "missing_parent_measurement": 1})),
        ):
            with self.subTest(parent_sample=parent_sample):
                path = self.write_json("unmeasured-parent.json", dict(
                    spec="#88", entries=[parent, child], local_usage=dict(parent_sample, c=sample)))
                result = self.run_installed("deliver-spec", "scripts/summarize_metrics.py", str(path), "--json")
                self.assertEqual(result.returncode, 0, result.stderr)
                tree = json.loads(result.stdout)["execution_usage"]
                self.assertEqual(tuple(tree[key] for key in (
                    "counted_tokens", "total_tokens", "token_coverage", "excluded")), expected)
                self.assertEqual(tree["stage_tokens"].get("verification"), expected[0])

    def test_stage_usage_does_not_merge_replay_parents_excluded_from_tree(self):
        fixture = ROOT / "tests/fixtures/deliver-spec/reviewer-unavailable-isolated-verifier.json"
        case = json.loads(fixture.read_text())
        review, child = case["comments"]
        child_alias = dict(child, id="verification-replay")
        sample = dict(revision="b1", source="fixture", input_tokens=13, cached_input_tokens=0,
                      output_tokens=3, parent_id="parent-a")
        usage = {child["id"]: sample, child_alias["id"]: dict(sample, parent_id="parent-b")}

        flags = tuple(itertools.product((None, True, False), repeat=2))
        stages = ("pause", "merge_intent", "correction_reservation", "correction_outcome", "delivery_review")
        for stage, (first, second) in itertools.product(stages, flags):
            with self.subTest(stage=stage, first=first, second=second):
                parent = dict(review, id="parent-a", stage=stage)
                if stage != "delivery_review":
                    parent["disposition"] = "blocked"
                parent_alias = dict(parent, id="parent-b")
                for comment, flag in ((parent, first), (parent_alias, second)):
                    if flag is not None:
                        comment["executed"] = flag
                case["comments"] = [parent, parent_alias, child, child_alias]
                path = self.write_json("parent-replay.json", dict(case, local_usage=usage))
                result = self.run_installed("deliver-spec", "scripts/check_dossier.py", str(path), "--json")
                self.assertEqual(result.returncode, 0, result.stderr)
                dossier = json.loads(result.stdout)
                path = self.write_json("parent-metrics.json", dict(dossier, local_usage=usage))
                result = self.run_installed("deliver-spec", "scripts/summarize_metrics.py", str(path), "--json")
                self.assertEqual(result.returncode, 0, result.stderr)
                metrics = json.loads(result.stdout)

                self.assertEqual(metrics["stage_usage"], dossier["stage_usage"])
                verification, = [row for row in dossier["stage_usage"]["rows"] if row["stage"] == "verification"]
                path = self.write_json("parent-metrics-raw.json", dict(
                    case, entries=case["comments"], local_usage=usage))
                result = self.run_installed("deliver-spec", "scripts/summarize_metrics.py", str(path), "--json")
                self.assertEqual(result.returncode, 0, result.stderr)
                raw_metrics = json.loads(result.stdout)
                raw_verification, = [row for row in raw_metrics["stage_usage"]["rows"]
                                     if row["stage"] == "verification"]
                self.assertEqual(raw_verification["total_tokens"], verification["total_tokens"])
                self.assertEqual(raw_metrics["execution_usage"], metrics["execution_usage"])
                if stage == "delivery_review" and first is second and first is not False:
                    self.assertEqual(metrics["execution_usage"]["token_coverage"], "1/2")
                    self.assertEqual(verification["total_tokens"], 16)
                else:
                    ordinary_parent = stage == "delivery_review" and (first is not False or second is not False)
                    self.assertEqual(metrics["execution_usage"]["token_coverage"], "0/2" if ordinary_parent else "0/1")
                    self.assertIsNone(verification["total_tokens"])
                    self.assertEqual(verification["unknown"]["input_tokens"], "conflicting_samples")

    def test_stage_usage_resolves_confirmed_correction_parent_aliases(self):
        fixture = ROOT / "tests/fixtures/deliver-spec/reviewer-unavailable-isolated-verifier.json"
        case = json.loads(fixture.read_text(encoding="utf-8"))
        child = dict(case["comments"][1], id="child", attempt=1, head="b2")
        reservation = dict(id="reserved", author=child["author"], spec=case["spec"], ticket=case["ticket"],
                           pr=case["pr"], stage="correction_reservation", attempt=1, head="b1", executed=False)
        parent = dict(reservation, id="parent", stage="correction_outcome", head="b2", input_head="b1",
                      resulting_head="b2", executed=True, disposition="success")
        legacy = dict(parent, id="legacy-parent", legacy=True)
        replay = dict(child, id="child-replay")
        usage = {
            "parent": dict(revision="b2", input_tokens=11, output_tokens=7),
            "child": dict(revision="b2", input_tokens=5, output_tokens=3, parent_id="parent"),
            "child-replay": dict(revision="b2", input_tokens=5, output_tokens=3, parent_id="legacy-parent"),
        }

        def run(script, data):
            path = self.write_json("correction-alias.json", data)
            result = self.run_installed("deliver-spec", f"scripts/{script}.py", str(path), "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)

        for variant, alias, samples in [
            ("compatible", legacy, usage),
            ("contradictory_outcome", dict(legacy, disposition="stale"), usage),
            ("distinct_attempt", dict(legacy, attempt=2), usage),
            ("distinct_counts", legacy, dict(usage, **{"child-replay": dict(usage["child-replay"], output_tokens=4)})),
        ]:
            for comments in ([reservation, alias, parent, child, replay],
                             [replay, child, parent, alias, reservation]):
                with self.subTest(variant=variant, order=[comment["id"] for comment in comments]):
                    config = dict(case, current_head="b2", local_usage=samples)
                    dossier = run("check_dossier", dict(config, comments=comments))
                    reports = [run("summarize_metrics", data) for data in (
                        dict(config, entries=comments), dict(dossier, local_usage=samples)
                    )]
                    for report in reports:
                        tree = report["execution_usage"]
                        if variant == "compatible":
                            self.assertEqual((tree["total_tokens"], tree["token_coverage"]), (26, "2/2"))
                            self.assertEqual(tree["stage_tokens"], {"verification": 8, "correction_outcome": 18})
                        else:
                            self.assertNotIn("verification", tree["stage_tokens"])
                    for report in [dossier, *reports]:
                        row, = [item for item in report["stage_usage"]["rows"] if item["stage"] == "verification"]
                        if variant == "compatible":
                            self.assertEqual(row["total_tokens"], 8)
                        else:
                            self.assertIsNone(row["total_tokens"])
                            self.assertEqual(row["unknown"]["input_tokens"], "conflicting_samples")

    def test_stage_usage_resolves_only_selected_executed_reservation_aliases(self):
        fixture = ROOT / "tests/fixtures/deliver-spec/reviewer-unavailable-isolated-verifier.json"
        case = json.loads(fixture.read_text(encoding="utf-8"))
        child = dict(case["comments"][1], id="verify-a", attempt=1, head="b2")
        child_copy = dict(child, id="verify-b")
        complete = dict(id="reserve-a", author=child["author"], spec=case["spec"], ticket=case["ticket"],
                        pr=case["pr"], stage="correction_reservation", attempt=1, head="b2",
                        resulting_head="b2", executed=True, legacy=True)
        complete_copy = dict(complete, id="reserve-b")
        result_only = {key: value for key, value in complete.items() if key != "head"}
        no_attempt = {key: value for key, value in complete.items() if key != "attempt"}
        pending = {key: value for key, value in complete.items() if key != "resulting_head"}
        pending = dict(pending, executed=False, disposition="reserved")
        implicit_execution = {key: value for key, value in complete.items() if key != "executed"}
        implicit_execution["disposition"] = "success"
        outcome = dict(complete, id="outcome", stage="correction_outcome", legacy=False, disposition="success")
        usage = {
            "reserve-a": dict(revision="b2", input_tokens=11, output_tokens=7),
            "outcome": dict(revision="b2", input_tokens=11, output_tokens=7),
            "verify-a": dict(revision="b2", input_tokens=5, output_tokens=3, parent_id="reserve-a"),
            "verify-b": dict(revision="b2", input_tokens=5, output_tokens=3, parent_id="reserve-b"),
        }

        variants = [
            ("copied", [complete, complete_copy], usage, "correction_reservation", True),
            ("explicit_alias", [dict(complete, duplicate_ids=["reserve-b"])], usage, "correction_reservation", True),
            ("result_only", [result_only, dict(result_only, id="reserve-b")], usage, "correction_reservation", True),
            ("no_attempt", [no_attempt, dict(no_attempt, id="reserve-b")], usage, "correction_reservation", True),
            ("start_revision", [dict(complete, head="b1"), dict(complete_copy, head="b1")],
             dict(usage, **{"reserve-a": dict(usage["reserve-a"], revision="b1")}), "correction_reservation", True),
            ("resumed", [pending, complete, complete_copy], usage, "correction_reservation", True),
            ("pending_only", [pending, dict(pending, id="reserve-b")], usage, None, False),
            ("pending_alias", [complete, dict(pending, id="reserve-b")], usage, "correction_reservation", False),
            ("stale", [dict(complete, disposition="stale"), dict(complete_copy, disposition="stale")],
             usage, None, False),
            ("malformed_result", [dict(complete, resulting_head="!?"), dict(complete_copy, resulting_head="!?")],
             usage, None, False),
            ("malformed_execution", [dict(complete, executed=1), dict(complete_copy, executed=1)], usage, None, False),
            ("unexecuted", [dict(complete, executed=False), dict(complete_copy, executed=False)], usage, None, False),
            ("implicit_execution", [implicit_execution, dict(implicit_execution, id="reserve-b")], usage, None, False),
            ("invalid_attempt", [dict(complete, attempt=999), dict(complete_copy, attempt=999)], usage, None, False),
            ("invalid_disposition", [dict(complete, disposition="unknown"), dict(complete_copy, disposition="unknown")],
             usage, None, False),
            ("foreign", [complete, dict(complete_copy, pr="#999")], usage, "correction_reservation", False),
            ("ambiguous", [complete, dict(complete_copy, resulting_head="b3")], usage, None, False),
            ("different_legacy_flags", [complete, dict(complete_copy, legacy=False)], usage, None, False),
            ("different_dispositions", [complete, dict(complete_copy, disposition="reserved")], usage, None, False),
            ("conflicting_samples", [complete, complete_copy],
             dict(usage, **{"verify-b": dict(usage["verify-b"], output_tokens=4)}), "correction_reservation", False),
            ("superseded", [complete, complete_copy, outcome], usage, "correction_outcome", False),
            ("canonical", [complete, complete_copy, outcome, dict(outcome, id="canonical-copy")],
             dict(usage, **{"verify-a": dict(usage["verify-a"], parent_id="outcome"),
                            "verify-b": dict(usage["verify-b"], parent_id="canonical-copy")}),
             "correction_outcome", True),
        ]

        def run(script, data):
            path = self.write_json("reservation-alias.json", data)
            result = self.run_installed("deliver-spec", f"scripts/{script}.py", str(path), "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)

        for variant, parents, samples, correction, child_counted in variants:
            comments = [*parents, child, child_copy]
            for ordered in (comments, comments[::-1]):
                with self.subTest(variant=variant, first=ordered[0]["id"]):
                    config = dict(case, current_head="b2", local_usage=samples)
                    dossier = run("check_dossier", dict(config, comments=ordered))
                    metrics = run("summarize_metrics", dict(config, entries=ordered))
                    reconstructed = run("summarize_metrics", dict(dossier, local_usage=samples))
                    for report in [dossier, metrics, reconstructed]:
                        row, = [item for item in report["stage_usage"]["rows"] if item["stage"] == "verification"]
                        self.assertEqual(row["total_tokens"], 8 if child_counted else None)
                        if not child_counted:
                            self.assertEqual(row["unknown"]["input_tokens"], "conflicting_samples")
                        if variant == "result_only":
                            reservation, = [item for item in report["stage_usage"]["rows"]
                                            if item["stage"] == "correction_reservation"]
                            self.assertEqual((reservation["revision"], reservation["total_tokens"]), ("b2", 18))
                    for report in (metrics, reconstructed):
                        tree = report["execution_usage"]
                        expected_stages = {correction: 18} if correction else {}
                        if child_counted:
                            expected_stages["verification"] = 8
                        self.assertEqual(tree["stage_tokens"], expected_stages)
                        self.assertEqual(tree["total_tokens"], 26 if child_counted else None)
                        self.assertEqual(tree["token_coverage"], "2/2" if child_counted else ("1/2" if correction else "0/1"))
                        self.assertEqual(report["delivery_outcome"]["executed_corrections"]["numerator"],
                                         int(correction is not None))
                        if correction:
                            self.assertEqual(report["delivery_outcome"]["interrupted_reservations"]["numerator"], 0)

        # Spec-wide historical input carries the PR on each event.
        unscoped = dict(case, pr=None, authorized_scope=dict(case["authorized_scope"], pr=None))
        for foreign_parents, foreign_children, coverage, corrections in [
            ([complete, dict(complete_copy, pr="#999")], [child, child_copy], "0/1", 0),
            ([complete, complete_copy], [dict(child, pr="#999"), dict(child_copy, pr="#999")], "1/2", 1),
        ]:
            comments = [*foreign_parents, *foreign_children]
            for ordered in (comments, comments[::-1]):
                with self.subTest(variant="different_prs", parents=foreign_parents, first=ordered[0]["id"]):
                    dossier = run("check_dossier", dict(unscoped, comments=ordered, local_usage=usage))
                    direct = run("summarize_metrics", dict(spec=case["spec"], entries=ordered, local_usage=usage))
                    reconstructed = run("summarize_metrics", dict(dossier, local_usage=usage))
                    for report in (dossier, direct, reconstructed):
                        row, = [item for item in report["stage_usage"]["rows"] if item["stage"] == "verification"]
                        self.assertIsNone(row["total_tokens"])
                        self.assertEqual(row["unknown"]["input_tokens"], "conflicting_samples")
                    for report in (direct, reconstructed):
                        self.assertEqual(report["execution_usage"]["token_coverage"], coverage)
                        self.assertIsNone(report["execution_usage"]["total_tokens"])
                        self.assertEqual(report["delivery_outcome"]["executed_corrections"]["numerator"], corrections)

        cross_ticket = [complete, complete_copy, dict(child, ticket="#94"), dict(child_copy, ticket="#94")]
        for ordered in (cross_ticket, cross_ticket[::-1]):
            with self.subTest(variant="different_tickets", first=ordered[0]["id"]):
                direct = run("summarize_metrics", dict(spec=case["spec"], entries=ordered, local_usage=usage))
                row, = [item for item in direct["stage_usage"]["rows"] if item["stage"] == "verification"]
                self.assertIsNone(row["total_tokens"])
                self.assertEqual(row["unknown"]["input_tokens"], "conflicting_samples")
                self.assertEqual(direct["execution_usage"]["token_coverage"], "1/2")
                self.assertIsNone(direct["execution_usage"]["total_tokens"])

        padded_ticket = f" {case['ticket']} "
        same_ticket = [complete, complete_copy, dict(child, ticket=padded_ticket), dict(child_copy, ticket=padded_ticket)]
        for ordered in (same_ticket, same_ticket[::-1]):
            with self.subTest(variant="padded_ticket", first=ordered[0]["id"]):
                direct = run("summarize_metrics", dict(spec=case["spec"], entries=ordered, local_usage=usage))
                row, = [item for item in direct["stage_usage"]["rows"] if item["stage"] == "verification"]
                self.assertEqual(row["total_tokens"], 8)
                tree = direct["execution_usage"]
                self.assertEqual((tree["total_tokens"], tree["token_coverage"]), (26, "2/2"))

        invalid_scope = dict(case, pr={}, authorized_scope=dict(case["authorized_scope"], pr={}), handoffs=[])
        no_pr = {key: value for key, value in complete.items() if key != "pr"}
        comments = [no_pr, dict(no_pr, id="reserve-b"), dict(child, pr=None), dict(child_copy, pr=None)]
        dossier = run("check_dossier", dict(invalid_scope, comments=comments, local_usage=usage))
        direct = run("summarize_metrics", dict(invalid_scope, entries=comments, local_usage=usage))
        reconstructed = run("summarize_metrics", dict(dossier, local_usage=usage))
        for report in (dossier, direct, reconstructed):
            row, = [item for item in report["stage_usage"]["rows"] if item["stage"] == "verification"]
            self.assertIsNone(row["total_tokens"])
        for report in (direct, reconstructed):
            self.assertEqual(report["delivery_outcome"]["executed_corrections"]["numerator"], 0)

        for parent in (complete, outcome):
            parent = dict(parent, ticket=f" {case['ticket']} ")
            single_child = dict(usage["verify-a"], parent_id=parent["id"])
            for scope in (dict(spec=case["spec"]), case):
                with self.subTest(stage=parent["stage"], scope_ticket=scope.get("ticket")):
                    report = run("summarize_metrics", dict(
                        scope, entries=[parent, child], local_usage=dict(usage, **{"verify-a": single_child})
                    ))
                    self.assertEqual(report["delivery_outcome"]["executed_corrections"]["numerator"], 1)
                    self.assertEqual(report["delivery_outcome"]["interrupted_reservations"]["numerator"], 0)
                    self.assertEqual(report["execution_usage"]["total_tokens"], 26)

    def test_execution_tree_separates_attributed_and_unattributed_usage(self):
        def entry(key, stage, ticket="#201", **extra):
            return dict(id=key, spec="#88", ticket=ticket, stage=stage, revision="b1", attempt=0, **extra)

        def sample(incoming, outgoing, parent=None, **extra):
            linked = {"parent_id": parent} if parent else {}
            return dict(revision="b1", source="fixture", input_tokens=incoming, cached_input_tokens=0,
                        output_tokens=outgoing, **linked, **extra)

        def run(entries, usage, *options):
            path = self.write_json("tree.json", dict(spec="#88", entries=entries, local_usage=usage))
            result = self.run_installed("deliver-spec", "scripts/summarize_metrics.py", str(path), *options)
            self.assertEqual(result.returncode, 0, result.stderr)
            return result.stdout

        def tree(entries, usage):
            report, baseline = (json.loads(run(entries, items, "--json")) for items in (usage, {}))
            executions = report.pop("execution_usage")
            for item in (report, baseline):
                item.pop("stage_usage")
            baseline.pop("execution_usage")
            # Usage never changes decisions or public content.
            self.assertEqual(report, baseline)
            return {key: executions[key] for key in ("total_tokens", "counted_tokens", "attributed_tokens",
                                                     "unattributed_tokens", "stage_tokens", "excluded",
                                                     "token_coverage")}

        def expect(total, counted, attributed, stages, excluded, coverage):
            unattributed = None if counted is None else counted - attributed
            return dict(total_tokens=total, counted_tokens=counted, attributed_tokens=attributed,
                        unattributed_tokens=unattributed, stage_tokens=stages, excluded=excluded,
                        token_coverage=coverage)

        # An exclusive parent adds its child; an inclusive parent already contains it.
        parent, child = entry("p", "delivery_review"), entry("c", "verification")
        exclusive = {"p": sample(80, 20), "c": sample(25, 5, "p")}
        self.assertEqual(tree([parent, child], exclusive),
                         expect(130, 130, 130, {"delivery_review": 100, "verification": 30}, {}, "2/2"))
        inclusive = dict(exclusive, p=sample(80, 20, scope="inclusive"))
        self.assertEqual(tree([parent, child], inclusive), expect(100, 100, 30, {"verification": 30}, {}, "2/2"))
        text = run([parent, child], inclusive)
        self.assertIn("tree tokens 100 (attributed 30, unattributed 70, coverage 2/2)", text)
        self.assertIn("by stage {'verification': 30}, excluded {}", text)

        self.assertEqual(tree([parent, dict(child, stage=None)], exclusive),
                         expect(130, 130, 100, {"delivery_review": 100}, {}, "2/2"))

        incomplete = dict(exclusive, p=sample(None, 20, scope="inclusive"))
        self.assertEqual(tree([parent, child], incomplete),
                         expect(None, 30, 30, {"verification": 30}, {"incomplete_counts": 1}, "1/2"))
        inclusive_branch = entry("i-branch", "verification", "#202")
        self.assertEqual(tree([parent, child, inclusive_branch], {
            "c": sample(13, 3, "p"), "i-branch": sample(20, 10, "c", scope="inclusive"),
        }), expect(None, 46, 16, {"verification": 16}, {"incomplete_counts": 1}, "2/3"))
        self.assertEqual(tree([parent, child, inclusive_branch], {
            "c": sample(13, 3, "p"), "i-branch": sample(20, 10, "missing", scope="inclusive"),
        }), expect(None, 16, 16, {"verification": 16}, {"incomplete_counts": 1, "orphan": 1}, "1/3"))
        outer = entry("outer", "delivery_review", "#202")
        independent = entry("i", "verification", "#203")
        for incoming, outgoing in ((24, None), (None, 4), (24, 20), (80, 4)):
            for nested_conflict in (False, True):
                with self.subTest(input_limit=incoming, output_limit=outgoing, nested=nested_conflict):
                    container = "outer" if nested_conflict else None
                    conflicting_parent = dict(
                        exclusive, p=sample(incoming, outgoing, container, scope="inclusive"),
                        i=sample(2, 3, container))
                    entries = [parent, child, independent]
                    if nested_conflict:
                        entries.append(outer)
                        conflicting_parent["outer"] = sample(100, 100, scope="inclusive")
                    self.assertEqual(tree(entries, conflicting_parent),
                                     expect(None, 200 if nested_conflict else 5, 5, {"verification": 5},
                                            {"exceeds_parent": 2}, "2/4" if nested_conflict else "1/3"))
        imbalanced = dict(exclusive, p=sample(20, 80, scope="inclusive"))
        self.assertEqual(tree([parent, child], imbalanced),
                         expect(None, None, None, {}, {"exceeds_parent": 2}, "0/2"))

        for partial in (sample(81, None, "p"), sample(None, 21, "p")):
            self.assertEqual(tree([parent, child], dict(inclusive, c=partial)),
                             expect(None, None, None, {}, {"exceeds_parent": 2}, "0/2"))
        covered = dict(inclusive, c=sample(None, 10, "p"))
        self.assertEqual(tree([parent, child], covered), expect(100, 100, 0, {}, {}, "2/2"))

        # Concurrent and nested children stay inside the round's inclusive parent and count once.
        first, second = entry("c1", "verification"), entry("c2", "verification", "#202")
        nested = entry("g", "delivery_review", "#202")
        family = [parent, first, second, nested]
        usage = {"p": sample(80, 20, scope="inclusive", intervals_ms=[["active", 0, 50]]),
                 "c1": sample(20, 5, "p", intervals_ms=[["active", 5, 30]]),
                 "c2": sample(15, 5, "p", intervals_ms=[["active", 10, 40]]),
                 "g": sample(8, 2, "c1")}
        round_tree = expect(100, 100, 55, {"verification": 45, "delivery_review": 10}, {}, "4/4")
        self.assertEqual(tree(family, usage), round_tree)
        replayed = family + [first, dict(first, id="c1-replay"), nested]
        self.assertEqual(tree(replayed, dict(usage, **{"c1-replay": usage["c1"]})), round_tree)
        replayed_tree = family + [dict(parent, id="p-replay"), dict(first, id="c1-replay"),
                                  dict(nested, id="g-replay")]
        replayed_usage = dict(usage, **{"p-replay": usage["p"],
                                       "c1-replay": dict(usage["c1"], parent_id="p-replay"),
                                       "g-replay": dict(usage["g"], parent_id="c1-replay")})
        self.assertEqual(tree(replayed_tree, replayed_usage), round_tree)
        report = json.loads(run(replayed_tree, replayed_usage, "--json"))
        self.assertEqual(sorted(row["total_tokens"] for row in report["stage_usage"]["rows"]
                                if row["total_tokens"] is not None), [10, 20, 25])
        conflicting_replay = dict(replayed_usage, **{"c1-replay": dict(usage["c1"], parent_id="c2")})
        self.assertEqual(tree(replayed_tree, conflicting_replay),
                         expect(None, 100, 20, {"verification": 20},
                                {"incomplete_counts": 1, "missing_parent_measurement": 1}, "2/4"))

        # A child of a pause or of another spec's event is outside this round.
        outside = [entry("pz", "pause"), dict(entry("f", "delivery_review", "#203"), spec="#89"),
                   entry("x", "verification", "#203"), entry("y", "verification", "#204")]
        foreign = dict(usage, f=sample(500, 0), x=sample(7, 0, "f"), y=sample(9, 0, "pz"))
        self.assertEqual(tree(family + outside, foreign),
                         expect(None, 100, 55, round_tree["stage_tokens"], {"orphan": 2}, "4/6"))
        # Children that exceed their inclusive parent leave the whole subtree unattributed.
        excessive = dict(usage, c2=sample(60, 20, "p"))
        self.assertEqual(tree(family, excessive), expect(None, None, None, {}, {"exceeds_parent": 4}, "0/4"))

        nested_inclusive = dict(usage, c1=sample(60, 10, "p", scope="inclusive"))
        self.assertEqual(tree(family, nested_inclusive),
                         expect(100, 100, 30, {"verification": 20, "delivery_review": 10}, {}, "4/4"))
        nested_excessive = dict(nested_inclusive, c2=sample(40, 0, "p"))
        self.assertEqual(tree(family, nested_excessive),
                         expect(None, None, None, {}, {"exceeds_parent": 4}, "0/4"))
        without_parent_sample = {key: value for key, value in usage.items() if key != "c1"}
        self.assertEqual(tree(family, without_parent_sample),
                         expect(None, 100, 20, {"verification": 20},
                                {"incomplete_counts": 1, "missing_parent_measurement": 1}, "2/4"))

        # Cycles, orphans and unknown scopes withhold the total but keep valid parcels.
        broken = [entry("r", "delivery_review"), entry("a", "verification", "#202"),
                  entry("b", "verification", "#203"), entry("o", "verification", "#204"),
                  entry("u", "verification", "#205"), entry("uc", "verification", "#206")]
        unsafe = {"r": sample(10, 0), "a": sample(1, 0, "b"), "b": sample(1, 0, "a"),
                  "o": sample(1, 0, "missing"), "u": sample(1, 0, scope="partial"), "uc": sample(1, 0, "u")}
        self.assertEqual(tree(broken, unsafe), expect(None, 10, 10, {"delivery_review": 10},
                                                       {"cycle": 2, "orphan": 1, "unknown_scope": 2}, "1/6"))

    def test_external_candidate_failure_pauses_without_reserving_a_correction(self):
        gh = SimulatedGitHub()
        gh.open_pr("#201", "#301", "a1")
        gh.merge_pr("#201", "#301", "base1")
        gh.open_pr("#202", "#302", "b1")
        gh.add_pr_verification("#202", "#302", "b1", "PASS", "PR checks passed")
        gh.add_candidate_spec_verification(
            "#202", "#302", "b1", "FAIL", "Failure also reproduced on base1", attributable_to_pr=False
        )

        decision = self.plan_next(gh, "external-candidate-failure.json")
        self.assertEqual(decision["action"], "pause")
        self.assertEqual(decision["pause_target"], "pr")
        self.assertEqual(decision["attempts_used"], 0)
        self.assertIsNone(decision["next_attempt"])
        self.assertTrue(decision["unlock_condition"])

    def test_full_ab_reports_lifecycle_with_resume_head_change_integration_failure_and_corrected_acceptance(self):
        # 1. prepare-issue: validate parent spec journey map.
        map_check = self.run_installed("prepare-issue", "scripts/check_journey_map.py", str(self.fixtures / "spec-complete.json"))
        self.assertEqual(map_check.returncode, 0, map_check.stdout + map_check.stderr)

        # 2. deliver-issue: validate A/B bug reproduction & hypothesis brief.
        brief_check = self.run_installed("deliver-issue", "scripts/check_repro_brief.py", str(self.fixtures / "repro-brief.json"))
        self.assertEqual(brief_check.returncode, 0, brief_check.stdout + brief_check.stderr)

        # 3. team-code-review: validate async findings and review boundaries.
        review_check = self.run_installed("team-code-review", "scripts/check_review_findings.py", str(self.fixtures / "review.json"))
        self.assertEqual(review_check.returncode, 0, review_check.stdout + review_check.stderr)

        # 3b. deliver-spec: validate visual frame inventory check from clean install.
        frames_check = self.run_installed(
            "deliver-spec",
            "scripts/check_frames.py",
            str(self.fixtures / "visual/frames.json"),
            str(self.fixtures / "visual/evidence.json"),
        )
        self.assertEqual(frames_check.returncode, 0, frames_check.stdout + frames_check.stderr)

        # 4. Simulated GitHub orchestration (zero real PRs published).
        gh = SimulatedGitHub()

        # 4a. Start queue -> picks #201.
        step1 = self.plan_next(gh, "snap-1-start.json")
        self.assertEqual(step1["action"], "deliver_ticket")
        self.assertEqual(step1["ticket"], "#201")

        # Author opens simulated PR #301 for #201; verify-pr runs and passes.
        gh.open_pr("#201", "#301", "sha_201_v1")
        vpr_201 = self.run_installed(
            "verify-pr",
            "scripts/verify_ab_reports.py",
            "--fixture",
            str(self.fixtures / "ab_reports_fixture.py"),
            "--reference-dir",
            str(self.fixtures / "references"),
            "--before-variant",
            "swapped",
            "--after-variant",
            "correct",
            "--pr-head",
            "sha_201_v1",
            "--current-pr-head",
            "sha_201_v1",
            "--json",
        )
        self.assertEqual(vpr_201.returncode, 0, vpr_201.stdout + vpr_201.stderr)
        self.assertEqual(json.loads(vpr_201.stdout)["verdict"], "PASS")
        gh.add_pr_verification("#201", "#301", "sha_201_v1", "PASS", "verify_ab_reports.py passed on sha_201_v1")

        step2 = self.plan_next(gh, "snap-2-merge-201.json")
        self.assertEqual(step2["action"], "merge_pr")
        self.assertEqual(step2["ticket"], "#201")
        self.assertEqual(step2["pr"], "#301")
        gh.merge_pr("#201", "#301", "base_after_201")

        # 4b. Resume on #202 with open PR #302 where head moved from sha_202_v0 -> sha_202_v1.
        gh.open_pr("#202", "#302", "sha_202_v0")
        gh.add_pr_verification("#202", "#302", "sha_202_v0", "PASS", "Earlier verdict on sha_202_v0")
        gh.push_new_head("#202", "#302", "sha_202_v1", ci_status="green")

        step3 = self.plan_next(gh, "snap-3-resume-head-change.json")
        self.assertEqual(step3["action"], "verify_pr")
        self.assertEqual(step3["ticket"], "#202")
        self.assertEqual(step3["head"], "sha_202_v1")

        # Fresh verify-pr on sha_202_v1 passes, then planner requires candidate verify-spec.
        gh.add_pr_verification("#202", "#302", "sha_202_v1", "PASS", "Per-PR verification passed on sha_202_v1")
        step4 = self.plan_next(gh, "snap-4-candidate-spec.json")
        self.assertEqual(step4["action"], "verify_spec_candidate")
        self.assertEqual(step4["ticket"], "#202")
        self.assertEqual(step4["head"], "sha_202_v1")

        # 4c. Integration failure on candidate sha_202_v1 (fixed_b despite green isolated component tests).
        vspec_fail = self.run_installed(
            "verify-spec",
            "scripts/verify_spec_journeys.py",
            "--spec-map",
            str(self.fixtures / "spec-complete.json"),
            "--fixture",
            str(self.fixtures / "ab_integrated_fixture.py"),
            "--reference-dir",
            str(self.fixtures / "references"),
            "--revision-kind",
            "candidate",
            "--evaluated-revision",
            "sha_202_v1",
            "--variant",
            "fixed-b",
            "--json",
        )
        self.assertEqual(vspec_fail.returncode, 1, vspec_fail.stdout + vspec_fail.stderr)
        vspec_fail_data = json.loads(vspec_fail.stdout)
        self.assertEqual(vspec_fail_data["verdict"], "FAIL")
        self.assertTrue(vspec_fail_data["isolated_component_checks"]["all_ok"])

        gh.add_candidate_spec_verification(
            "#202",
            "#302",
            "sha_202_v1",
            "FAIL",
            "verify_spec_journeys.py detected fixed_b download despite green isolated component tests",
            attributable_to_pr=True,
        )

        step5 = self.plan_next(gh, "snap-5-correct-after-integration-fail.json")
        self.assertEqual(step5["action"], "correct_pr")
        self.assertEqual(step5["ticket"], "#202")
        self.assertEqual(step5["next_attempt"], 1)

        # 4d. Author corrects PR #302 -> sha_202_v2, re-verifies PR & candidate spec -> auto-merge -> final_base PASS.
        gh.record_correction("#202", "#302", attempt=1, input_head="sha_202_v1", resulting_head="sha_202_v2")
        gh.add_pr_verification("#202", "#302", "sha_202_v2", "PASS", "verify_ab_reports.py passed on sha_202_v2")

        vspec_cand_pass = self.run_installed(
            "verify-spec",
            "scripts/verify_spec_journeys.py",
            "--spec-map",
            str(self.fixtures / "spec-complete.json"),
            "--fixture",
            str(self.fixtures / "ab_integrated_fixture.py"),
            "--reference-dir",
            str(self.fixtures / "references"),
            "--revision-kind",
            "candidate",
            "--evaluated-revision",
            "sha_202_v2",
            "--variant",
            "correct",
            "--json",
        )
        self.assertEqual(vspec_cand_pass.returncode, 0, vspec_cand_pass.stdout + vspec_cand_pass.stderr)
        self.assertEqual(json.loads(vspec_cand_pass.stdout)["verdict"], "PASS")
        gh.add_candidate_spec_verification(
            "#202",
            "#302",
            "sha_202_v2",
            "PASS",
            "verify_spec_journeys.py passed on candidate sha_202_v2",
        )

        step6 = self.plan_next(gh, "snap-6-merge-202.json")
        self.assertEqual(step6["action"], "merge_pr")
        self.assertEqual(step6["ticket"], "#202")
        self.assertEqual(step6["head"], "sha_202_v2")
        gh.merge_pr("#202", "#302", "final_base_sha")

        step7 = self.plan_next(gh, "snap-7-final-base-verify.json")
        self.assertEqual(step7["action"], "verify_spec_final_base")
        self.assertEqual(step7["head"], "final_base_sha")

        vspec_final_pass = self.run_installed(
            "verify-spec",
            "scripts/verify_spec_journeys.py",
            "--spec-map",
            str(self.fixtures / "spec-complete.json"),
            "--fixture",
            str(self.fixtures / "ab_integrated_fixture.py"),
            "--reference-dir",
            str(self.fixtures / "references"),
            "--revision-kind",
            "final_base",
            "--evaluated-revision",
            "final_base_sha",
            "--variant",
            "correct",
            "--json",
        )
        self.assertEqual(vspec_final_pass.returncode, 0, vspec_final_pass.stdout + vspec_final_pass.stderr)
        vspec_final_data = json.loads(vspec_final_pass.stdout)
        self.assertEqual(vspec_final_data["verdict"], "PASS")
        self.assertEqual(vspec_final_data["layers"]["integration"]["status"], "integrated")
        self.assertFalse(vspec_final_data["layers"]["post_acceptance_observation"]["production_validated"])

        gh.add_final_base_spec_verification(
            "final_base_sha",
            "PASS",
            "All parent spec criteria passed on final_base_sha",
        )
        step8 = self.plan_next(gh, "snap-8-complete-spec.json")
        self.assertEqual(step8["action"], "complete_spec")
        self.assertEqual(gh.published_real_prs, 0)

        # 5. Dossier validation preserving head-change history and clean boundaries.
        dossier_path = self.write_json(
            "e2e-dossier.json",
            {
                "spec": "#880",
                "ticket": "#202",
                "pr": "#302",
                "target_base": "master",
                "current_head": "sha_202_v2",
                "orchestration_identities": ["deliver-spec-bot"],
                "authorized_scope": {
                    "spec": "#880",
                    "ticket": "#202",
                    "pr": "#302",
                    "permitted_actions": [
                        "read_ticket_pr",
                        "run_local_checks",
                        "update_ticket_pr",
                        "verify_ticket_pr",
                    ],
                    "limits": ["simulated_github_only", "no_real_pr_publication"],
                },
                "harness": {
                    "independent_reviewer_available": True,
                    "verifier_isolation_available": True,
                },
                "handoffs": [
                    {
                        "phase": "resume",
                        "role": "verifier",
                        "spec": "#880",
                        "ticket": "#202",
                        "pr": "#302",
                        "permitted_actions": ["read_ticket_pr", "run_local_checks", "verify_ticket_pr"],
                        "limits": ["simulated_github_only", "no_real_pr_publication"],
                        "includes_private_history": False,
                        "scope_source": "user_invocation",
                    }
                ],
                "comments": [
                    {
                        "id": "d-rev-v1",
                        "author": "deliver-spec-bot",
                        "spec": "#880",
                        "ticket": "#202",
                        "pr": "#302",
                        "stage": "delivery_review",
                        "attempt": 0,
                        "base": "base_after_201",
                        "head": "sha_202_v1",
                        "review_modality": "independent_review",
                        "criteria": ["download-identity-a", "switch-version-b"],
                        "findings": ["Isolated tests passed; candidate integration pending"],
                        "disposition": "approved_for_verification",
                        "gaps": [],
                        "limits": ["simulated_github_only"],
                    },
                    {
                        "id": "d-ver-v1",
                        "author": "deliver-spec-bot",
                        "spec": "#880",
                        "ticket": "#202",
                        "pr": "#302",
                        "stage": "verification",
                        "attempt": 0,
                        "base": "base_after_201",
                        "head": "sha_202_v1",
                        "verifier_isolated": True,
                        "verdict": "FAIL",
                        "criteria": ["download-identity-a"],
                        "evidence": "verify_spec_journeys.py detected fixed_b download on sha_202_v1",
                        "gaps": [],
                        "limits": ["simulated_github_only"],
                    },
                    {
                        "id": "d-rev-v2",
                        "author": "deliver-spec-bot",
                        "spec": "#880",
                        "ticket": "#202",
                        "pr": "#302",
                        "stage": "delivery_review",
                        "attempt": 1,
                        "base": "base_after_201",
                        "head": "sha_202_v2",
                        "review_modality": "independent_review",
                        "criteria": ["download-identity-a", "switch-version-b"],
                        "findings": ["Download handler wired to persisted selection"],
                        "disposition": "approved_for_verification",
                        "gaps": [],
                        "limits": ["simulated_github_only"],
                    },
                    {
                        "id": "d-ver-v2",
                        "author": "deliver-spec-bot",
                        "spec": "#880",
                        "ticket": "#202",
                        "pr": "#302",
                        "stage": "verification",
                        "attempt": 1,
                        "base": "base_after_201",
                        "head": "sha_202_v2",
                        "verifier_isolated": True,
                        "verdict": "PASS",
                        "criteria": ["download-identity-a", "switch-version-b"],
                        "evidence": "verify_spec_journeys.py passed on sha_202_v2 and final_base_sha",
                        "gaps": [],
                        "limits": ["simulated_github_only"],
                    },
                ],
            },
        )
        dossier_check = self.run_installed("deliver-spec", "scripts/check_dossier.py", str(dossier_path))
        self.assertEqual(dossier_check.returncode, 0, dossier_check.stdout + dossier_check.stderr)

        # 6. Learning routing (read-only, routes A/B wiring defect to executable guard).
        learning_path = self.write_json(
            "e2e-learning.json",
            {
                "spec": "#880",
                "run_state": "completed",
                "orchestration_identities": ["deliver-spec-bot"],
                "invocation": {
                    "partial_reflection_requested": False,
                    "apply_proposals_authorized": False,
                },
                "environment": {"installed_plugins": []},
                "entries": [
                    {
                        "id": "e-ab-cand-1",
                        "author": "deliver-spec-bot",
                        "spec": "#880",
                        "ticket": "#202",
                        "pr": "#302",
                        "base": "base_after_201",
                        "revision": "sha_202_v1",
                        "stage": "spec_verification",
                        "verdict": "FAIL",
                        "failure_class": "ab_report_download_ignores_persisted_selection",
                        "impact": "high",
                        "scope": "local_project",
                        "target_artifact": "fixtures/ab_integrated_fixture.py",
                        "preventable_by": ["test", "verifier"],
                        "evidence": "verify_spec_journeys.py caught fixed_b download on sha_202_v1 despite green unit checks",
                        "failing_example": "Select A while B is latest, reopen, download -> returns B bytes",
                        "valid_control": "Select A while B is latest, reopen, download -> returns A bytes; switch to B -> B bytes",
                        "proof_of_guard": "Run verify_spec_journeys.py against fixed_b (FAIL) and correct (PASS)",
                    }
                ],
            },
        )
        learning_proc = self.run_installed("deliver-spec", "scripts/route_learnings.py", str(learning_path), "--json")
        self.assertEqual(learning_proc.returncode, 0, learning_proc.stdout + learning_proc.stderr)
        learning_data = json.loads(learning_proc.stdout)
        self.assertTrue(learning_data["proposals"])
        self.assertIn(learning_data["proposals"][0]["mechanism"], ("test", "verifier"))
        self.assertIn("edit_brain", learning_data["prohibited_actions"])
        self.assertIn("open_pr", learning_data["prohibited_actions"])

        # 7. Rework metrics & post-acceptance evaluation (read-only).
        metrics_path = self.write_json(
            "e2e-metrics.json",
            {
                "spec": "#880",
                "window": {
                    "label": "e2e-ab-post-acceptance",
                    "start": "2026-12-01T00:00:00Z",
                    "end": "2026-12-20T00:00:00Z",
                    "status": "complete",
                },
                "orchestration_identities": ["deliver-spec-bot"],
                "sharing_scope": {
                    "mode": "local_only",
                    "authorized_targets": [],
                    "publish_by_default": False,
                },
                "tickets": [
                    {
                        "id": "#201",
                        "accepted": True,
                        "accepted_revision": "sha_201_v1",
                        "duration": {"value": 300, "unit": "seconds"},
                    },
                    {
                        "id": "#202",
                        "accepted": True,
                        "accepted_revision": "final_base_sha",
                        "duration": {"value": 600, "unit": "seconds"},
                    },
                ],
                "entries": [
                    {
                        "id": "m-v-201",
                        "author": "deliver-spec-bot",
                        "spec": "#880",
                        "ticket": "#201",
                        "pr": "#301",
                        "revision": "sha_201_v1",
                        "stage": "verification",
                        "attempt": 0,
                        "verdict": "PASS",
                        "evidence": "verify-pr passed on sha_201_v1",
                    },
                    {
                        "id": "m-v-202-fail",
                        "author": "deliver-spec-bot",
                        "spec": "#880",
                        "ticket": "#202",
                        "pr": "#302",
                        "revision": "sha_202_v1",
                        "stage": "spec_verification",
                        "attempt": 0,
                        "verdict": "FAIL",
                        "failure_class": "ab_report_download_ignores_persisted_selection",
                        "evidence": "verify-spec failed on candidate sha_202_v1 (fixed_b)",
                    },
                    {
                        "id": "m-res-202",
                        "author": "deliver-spec-bot",
                        "spec": "#880",
                        "ticket": "#202",
                        "pr": "#302",
                        "revision": "sha_202_v1",
                        "stage": "correction_reservation",
                        "attempt": 1,
                        "evidence": "Reserved attempt 1 on sha_202_v1",
                    },
                    {
                        "id": "m-out-202",
                        "author": "deliver-spec-bot",
                        "spec": "#880",
                        "ticket": "#202",
                        "pr": "#302",
                        "revision": "sha_202_v2",
                        "stage": "correction_outcome",
                        "attempt": 1,
                        "disposition": "success",
                        "evidence": "Executed attempt 1 producing sha_202_v2",
                    },
                    {
                        "id": "m-v-202-pass",
                        "author": "deliver-spec-bot",
                        "spec": "#880",
                        "ticket": "#202",
                        "pr": "#302",
                        "revision": "final_base_sha",
                        "stage": "spec_verification",
                        "attempt": 1,
                        "verdict": "PASS",
                        "evidence": "verify-spec passed on final_base_sha",
                    },
                ],
                "follow_ups": [
                    {
                        "id": "fw-ab-e2e",
                        "spec": "#880",
                        "ticket": "#202",
                        "journey_id": "J-AB-REPORT",
                        "revision": "final_base_sha",
                        "window_start": "2026-12-20T00:00:00Z",
                        "window_end": "2026-12-27T00:00:00Z",
                        "window_status": "complete",
                        "regressions": [],
                    }
                ],
            },
        )
        metrics_proc = self.run_installed("deliver-spec", "scripts/summarize_metrics.py", str(metrics_path), "--json")
        self.assertEqual(metrics_proc.returncode, 0, metrics_proc.stdout + metrics_proc.stderr)
        metrics_data = json.loads(metrics_proc.stdout)
        self.assertEqual(metrics_data["delivery_outcome"]["executed_corrections"]["numerator"], 1)
        self.assertEqual(metrics_data["post_acceptance_effect"]["follow_up_status"], "zero_regressions")
        self.assertFalse(metrics_data["production_access"])
        self.assertFalse(metrics_data["external_telemetry_collected"])
        self.assertIn("access_production", metrics_data["safety"]["prohibited_actions"])
        self.assertIn("publish_by_default", metrics_data["safety"]["prohibited_actions"])

    def test_post_merge_final_base_failure_keeps_history_and_forbids_auto_revert(self):
        gh = SimulatedGitHub()
        gh.open_pr("#201", "#301", "sha_201_v1")
        gh.merge_pr("#201", "#301", "base_after_201")
        gh.open_pr("#202", "#302", "sha_202_v1")
        gh.merge_pr("#202", "#302", "final_base_broken")

        # Post-merge verify-spec detects fixed_a failure on final_base_broken.
        vspec_fail = self.run_installed(
            "verify-spec",
            "scripts/verify_spec_journeys.py",
            "--spec-map",
            str(self.fixtures / "spec-complete.json"),
            "--fixture",
            str(self.fixtures / "ab_integrated_fixture.py"),
            "--reference-dir",
            str(self.fixtures / "references"),
            "--revision-kind",
            "final_base",
            "--evaluated-revision",
            "final_base_broken",
            "--variant",
            "fixed-a",
            "--json",
        )
        self.assertEqual(vspec_fail.returncode, 1, vspec_fail.stdout + vspec_fail.stderr)
        self.assertEqual(json.loads(vspec_fail.stdout)["verdict"], "FAIL")

        gh.add_final_base_spec_verification(
            "final_base_broken",
            "FAIL",
            "verify_spec_journeys.py detected fixed_a on final_base_broken",
            reproduction="Switch to B and download -> received A bytes on final_base_broken",
            next_action="Open a follow-up fix ticket on master and rerun verify-spec.",
        )

        decision = self.plan_next(gh, "snap-post-merge-fail.json")
        self.assertEqual(decision["action"], "pause")
        self.assertEqual(decision["integration_status"], "tickets_integrated")
        self.assertEqual(decision["acceptance_status"], "pending")
        self.assertEqual(decision["pause_target"], "parent_spec")
        self.assertIn("auto_revert", decision["prohibited_actions"])
        self.assertIn("reopen_prs", decision["prohibited_actions"])
        self.assertIn("consume_closed_pr_attempts", decision["prohibited_actions"])

    def test_missing_independent_reference_returns_inconclusive_with_unlock_condition(self):
        empty_refs = self.consumer / "empty-refs"
        empty_refs.mkdir()
        proc = self.run_installed(
            "verify-spec",
            "scripts/verify_spec_journeys.py",
            "--spec-map",
            str(self.fixtures / "spec-complete.json"),
            "--fixture",
            str(self.fixtures / "ab_integrated_fixture.py"),
            "--reference-dir",
            str(empty_refs),
            "--revision-kind",
            "final_base",
            "--evaluated-revision",
            "rev_missing_ref",
            "--variant",
            "correct",
            "--json",
        )
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data["verdict"], "INCONCLUSIVE")
        self.assertTrue(data["unlock_condition"].strip())

    def test_verification_boundaries_explicitly_classify_automated_simulated_and_harness_checks(self):
        self.assertEqual(
            set(VERIFICATION_BOUNDARIES.keys()),
            {"automated", "simulated", "real_harness_dependent"},
        )
        for category, items in VERIFICATION_BOUNDARIES.items():
            self.assertTrue(items, f"Category {category} must not be empty")
            self.assertEqual(len(items), len(set(items)), f"Duplicate entries in {category}")
        # Categories must be mutually exclusive.
        all_items = [item for items in VERIFICATION_BOUNDARIES.values() for item in items]
        self.assertEqual(len(all_items), len(set(all_items)))


if __name__ == "__main__":
    unittest.main()

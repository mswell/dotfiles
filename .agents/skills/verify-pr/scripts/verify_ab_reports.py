#!/usr/bin/env python3
"""Independently verify the offline A/B report fixture without inheriting author expectations."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile


def _detect_workspace_root() -> Path:
    parents = Path(__file__).absolute().parents
    return parents[4] if len(parents) > 4 else Path.cwd()


ROOT = _detect_workspace_root()
DEFAULT_FIXTURE = ROOT / "tests/fixtures/verify-pr/ab_reports_fixture.py"
DEFAULT_REFERENCE_DIR = ROOT / "tests/fixtures/verify-pr/references"


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def load_independent_references(reference_dir: Path):
    ref_a_path = reference_dir / "report-a.txt"
    ref_b_path = reference_dir / "report-b.txt"
    missing = [str(p) for p in (ref_a_path, ref_b_path) if not p.is_file()]
    if missing:
        return None, (
            f"missing independent reference file(s): {', '.join(missing)}",
            "Provide readable independent reference files report-a.txt and report-b.txt.",
        )

    bytes_a = ref_a_path.read_bytes()
    bytes_b = ref_b_path.read_bytes()
    if not bytes_a or not bytes_b:
        return None, (
            "independent reference files must be non-empty",
            "Populate report-a.txt and report-b.txt with distinct non-empty report payloads.",
        )
    if bytes_a == bytes_b:
        return None, (
            "independent references for A and B are not distinct",
            "Ensure report-a.txt and report-b.txt have distinct byte contents before verification.",
        )

    return {
        "A": {
            "path": str(ref_a_path),
            "bytes": bytes_a,
            "size": len(bytes_a),
            "sha256": sha256_hex(bytes_a),
        },
        "B": {
            "path": str(ref_b_path),
            "bytes": bytes_b,
            "size": len(bytes_b),
            "sha256": sha256_hex(bytes_b),
        },
    }, None


def run_fixture_command(fixture: Path, state_file: Path, variant: str, *cmd_args):
    proc = subprocess.run(
        [sys.executable, str(fixture), "--state-file", str(state_file), "--variant", variant, *cmd_args],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"fixture command {' '.join(cmd_args)} failed ({proc.returncode}): {proc.stderr.strip()}")
    return json.loads(proc.stdout)


def classify_bytes(observed: bytes, references: dict) -> str:
    if observed == references["A"]["bytes"]:
        return "A"
    if observed == references["B"]["bytes"]:
        return "B"
    return "unknown"


def exercise_variant(fixture: Path, variant: str, references: dict) -> dict:
    with tempfile.TemporaryDirectory(prefix="verify-pr-ab-") as tmpdir:
        root = Path(tmpdir)
        state_file = root / "client-state.json"

        # Step 1: select A while B is latest, reopen client (new process), and download via real control.
        run_fixture_command(fixture, state_file, variant, "select", "A")
        status_a = run_fixture_command(fixture, state_file, variant, "status")
        out_a = root / "download-a.txt"
        meta_a = run_fixture_command(fixture, state_file, variant, "download", "--output", str(out_a))
        bytes_a = out_a.read_bytes()
        matched_a = classify_bytes(bytes_a, references)

        # Step 2: switch to B, reopen client (new process), and download via real control.
        run_fixture_command(fixture, state_file, variant, "select", "B")
        status_b = run_fixture_command(fixture, state_file, variant, "status")
        out_b = root / "download-b.txt"
        meta_b = run_fixture_command(fixture, state_file, variant, "download", "--output", str(out_b))
        bytes_b = out_b.read_bytes()
        matched_b = classify_bytes(bytes_b, references)

    select_a = {
        "selected_after_reopen": status_a["selected"],
        "filename": meta_a["filename"],
        "url": meta_a["url"],
        "status": meta_a["status"],
        "size": meta_a["size"],
        "expected_sha256": references["A"]["sha256"],
        "observed_sha256": sha256_hex(bytes_a),
        "matched_reference": matched_a,
        "ok": status_a["selected"] == "A" and matched_a == "A",
    }
    select_b = {
        "selected_after_reopen": status_b["selected"],
        "filename": meta_b["filename"],
        "url": meta_b["url"],
        "status": meta_b["status"],
        "size": meta_b["size"],
        "expected_sha256": references["B"]["sha256"],
        "observed_sha256": sha256_hex(bytes_b),
        "matched_reference": matched_b,
        "ok": status_b["selected"] == "B" and matched_b == "B",
    }
    return {
        "variant": variant,
        "select_a": select_a,
        "select_b": select_b,
        "ok": select_a["ok"] and select_b["ok"],
    }


def serialize_references(references: dict) -> dict:
    return {
        key: {
            "path": value["path"],
            "size": value["size"],
            "sha256": value["sha256"],
        }
        for key, value in references.items()
    }


def emit(payload: dict, as_json: bool) -> int:
    if as_json:
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        print(f"verdict: {payload['verdict']}")
        print(f"verdict_valid: {payload['verdict_valid']}")
        if payload.get("stale"):
            print("stale: true")
        revs = payload["revisions"]
        print(
            "revisions: "
            f"target={revs['target_branch']} merge_base={revs['merge_base']} "
            f"base_tip={revs['base_tip']} pr_head={revs['pr_head']} "
            f"current_pr_head={revs['current_pr_head']}"
        )
        print(f"integration: {payload['integration']['status']}")
        if payload.get("reason"):
            print(f"reason: {payload['reason']}")
        if payload.get("unlock_condition"):
            print(f"unlock_condition: {payload['unlock_condition']}")
        for note in payload.get("notes", []):
            print(f"note: {note}")

    verdict = payload["verdict"]
    if verdict in ("PASS", "PASS+NOTES"):
        return 0
    if verdict == "FAIL":
        return 1
    return 2


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, default=DEFAULT_FIXTURE)
    parser.add_argument("--reference-dir", type=Path, default=DEFAULT_REFERENCE_DIR)
    parser.add_argument("--before-variant", choices=("swapped", "correct"), default="swapped")
    parser.add_argument("--after-variant", choices=("swapped", "correct"), default="correct")
    parser.add_argument("--candidate-variant", choices=("swapped", "correct"), default=None)
    parser.add_argument("--target-branch", default="master")
    parser.add_argument("--merge-base", default="merge-base")
    parser.add_argument("--base-tip", default="merge-base")
    parser.add_argument("--pr-head", default="pr-head")
    parser.add_argument("--current-pr-head", default=None)
    parser.add_argument("--current-base-tip", default=None)
    parser.add_argument("--integration-required", action="store_true")
    parser.add_argument("--nonblocking-note", action="append", default=[])
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    current_pr_head = args.current_pr_head or args.pr_head
    current_base_tip = args.current_base_tip or args.base_tip
    base_advanced = args.base_tip != args.merge_base
    revisions = {
        "target_branch": args.target_branch,
        "merge_base": args.merge_base,
        "base_tip": args.base_tip,
        "current_base_tip": current_base_tip,
        "pr_head": args.pr_head,
        "current_pr_head": current_pr_head,
        "base_advanced": base_advanced,
    }
    scenario = (
        "Select version A while B is latest, reopen client, download through real control "
        "(expect reference A bytes/SHA-256), then switch to B, reopen, and download (expect reference B)."
    )

    if current_pr_head != args.pr_head:
        return emit(
            {
                "verdict": "INCONCLUSIVE",
                "verdict_valid": False,
                "stale": True,
                "scenario": scenario,
                "revisions": revisions,
                "integration": {"status": "stale_revision"},
                "reason": (
                    f"PR head moved from assessed revision {args.pr_head} "
                    f"to {current_pr_head}; previous verdict is invalidated."
                ),
                "unlock_condition": f"Re-run verification against current PR head {current_pr_head}.",
                "notes": list(args.nonblocking_note),
            },
            args.json,
        )

    if args.candidate_variant is not None and current_base_tip != args.base_tip:
        return emit(
            {
                "verdict": "INCONCLUSIVE",
                "verdict_valid": False,
                "stale": True,
                "scenario": scenario,
                "revisions": revisions,
                "integration": {"status": "stale_revision"},
                "reason": (
                    f"Target base tip moved from assessed revision {args.base_tip} "
                    f"to {current_base_tip} after candidate integration; previous verdict is invalidated."
                ),
                "unlock_condition": (
                    f"Re-run isolated candidate integration combining {args.pr_head} "
                    f"with current base tip {current_base_tip}."
                ),
                "notes": list(args.nonblocking_note),
            },
            args.json,
        )

    if not args.fixture.is_file():
        return emit(
            {
                "verdict": "INCONCLUSIVE",
                "verdict_valid": True,
                "stale": False,
                "scenario": scenario,
                "revisions": revisions,
                "integration": {"status": "not_run"},
                "reason": f"fixture not found: {args.fixture}",
                "unlock_condition": "Provide the executable offline fixture or run the equivalent manual procedure.",
                "notes": list(args.nonblocking_note),
            },
            args.json,
        )

    references, ref_error = load_independent_references(args.reference_dir)
    if ref_error is not None:
        reason, unlock = ref_error
        return emit(
            {
                "verdict": "INCONCLUSIVE",
                "verdict_valid": True,
                "stale": False,
                "scenario": scenario,
                "revisions": revisions,
                "integration": {"status": "not_run"},
                "reason": reason,
                "unlock_condition": unlock,
                "notes": list(args.nonblocking_note),
            },
            args.json,
        )

    try:
        before = exercise_variant(args.fixture, args.before_variant, references)
        after = exercise_variant(args.fixture, args.after_variant, references)
        candidate = None
        if base_advanced and args.candidate_variant is not None:
            candidate = exercise_variant(args.fixture, args.candidate_variant, references)
    except (RuntimeError, ValueError, OSError, KeyError, json.JSONDecodeError) as exc:
        return emit(
            {
                "verdict": "INCONCLUSIVE",
                "verdict_valid": True,
                "stale": False,
                "scenario": scenario,
                "revisions": revisions,
                "references": serialize_references(references),
                "integration": {"status": "execution_error"},
                "reason": str(exc),
                "unlock_condition": "Fix fixture execution environment or run the equivalent manual procedure.",
                "notes": list(args.nonblocking_note),
            },
            args.json,
        )

    notes = list(args.nonblocking_note)
    if not base_advanced:
        integration = {"status": "aligned_with_base", "checked": True}
    elif candidate is not None:
        integration = {
            "status": "candidate_verified" if candidate["ok"] else "candidate_failed",
            "checked": True,
            "result": candidate,
        }
    else:
        integration = {"status": "candidate_unavailable", "checked": False}

    verdict = "PASS"
    reason = "PR head delivers independently verified bytes for A and B."
    unlock_condition = ""

    if not after["ok"]:
        verdict = "FAIL"
        reason = (
            f"PR head failed independent byte verification: "
            f"select_a matched={after['select_a']['matched_reference']} (expected A), "
            f"select_b matched={after['select_b']['matched_reference']} (expected B)."
        )
    elif base_advanced and candidate is not None and not candidate["ok"]:
        verdict = "FAIL"
        reason = (
            f"Isolated candidate integration against advanced base {args.base_tip} failed: "
            f"select_a matched={candidate['select_a']['matched_reference']} (expected A), "
            f"select_b matched={candidate['select_b']['matched_reference']} (expected B)."
        )
    elif base_advanced and candidate is None and args.integration_required:
        verdict = "INCONCLUSIVE"
        reason = (
            f"Target branch {args.target_branch} advanced to {args.base_tip} beyond merge-base {args.merge_base}, "
            "and isolated candidate integration was not checked."
        )
        unlock_condition = f"Run an isolated candidate integration check combining {args.pr_head} with {args.base_tip}."
    else:
        if base_advanced and candidate is None:
            notes.append(
                f"Target branch {args.target_branch} advanced to {args.base_tip} beyond merge-base {args.merge_base}; "
                "isolated candidate integration was not available."
            )
        if notes:
            verdict = "PASS+NOTES"
            reason = "Acceptance holds on assessed revisions with non-blocking observations."

    return emit(
        {
            "verdict": verdict,
            "verdict_valid": True,
            "stale": False,
            "scenario": scenario,
            "revisions": revisions,
            "references": serialize_references(references),
            "before": before,
            "after": after,
            "integration": integration,
            "reason": reason,
            "unlock_condition": unlock_condition,
            "notes": notes,
        },
        args.json,
    )


if __name__ == "__main__":
    sys.exit(main())

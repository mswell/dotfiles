#!/usr/bin/env python3
"""Independently verify a parent spec's integrated journeys against an explicit revision."""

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


def _detect_check_frames_script() -> Path:
    parents = Path(__file__).absolute().parents
    skills_dir = parents[2] if len(parents) > 2 else Path.cwd()
    return skills_dir / "deliver-spec" / "scripts" / "check_frames.py"


ROOT = _detect_workspace_root()
DEFAULT_SPEC_MAP = ROOT / "tests/fixtures/prepare-issue/spec-complete.json"
DEFAULT_FIXTURE = ROOT / "tests/fixtures/verify-spec/ab_integrated_fixture.py"
DEFAULT_REFERENCE_DIR = ROOT / "tests/fixtures/verify-pr/references"
CHECK_FRAMES_SCRIPT = _detect_check_frames_script()


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def non_empty_str(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def load_spec_map(path: Path):
    if not path.is_file():
        return None, (
            f"parent spec map not found: {path}",
            f"Provide a readable parent spec criteria file at {path}.",
        )
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return None, (
            f"invalid parent spec map: {exc}",
            "Provide a valid JSON parent spec criteria map.",
        )
    if not isinstance(data, dict):
        return None, (
            "invalid parent spec map: expected JSON object",
            "Provide a JSON object containing 'spec' and a non-empty 'criteria' list.",
        )
    criteria = data.get("criteria")
    if not isinstance(criteria, list) or not criteria:
        return None, (
            "parent spec map has no criteria",
            "Populate the parent spec map with at least one acceptance criterion.",
        )
    seen_keys = set()
    for index, row in enumerate(criteria, 1):
        if not isinstance(row, dict):
            return None, (
                f"invalid parent spec criterion at index {index}: expected JSON object",
                "Ensure every entry in 'criteria' is a JSON object with a non-empty string 'key'.",
            )
        key = row.get("key")
        if not non_empty_str(key):
            return None, (
                f"invalid parent spec criterion at index {index}: missing non-empty string 'key'",
                "Ensure every entry in 'criteria' has a non-empty string 'key'.",
            )
        cleaned = key.strip()
        if cleaned in seen_keys:
            return None, (
                f"duplicate parent spec criterion key: {cleaned}",
                "Ensure every criterion in the parent spec map has a unique 'key'.",
            )
        seen_keys.add(cleaned)
    return data, None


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
            "Populate report-a.txt and report-b.txt with distinct non-empty payloads.",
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


def serialize_references(references: dict) -> dict:
    return {
        key: {
            "path": value["path"],
            "size": value["size"],
            "sha256": value["sha256"],
        }
        for key, value in references.items()
    }


def classify_bytes(observed: bytes, references: dict) -> str:
    if observed == references["A"]["bytes"]:
        return "A"
    if observed == references["B"]["bytes"]:
        return "B"
    return "unknown"


def run_fixture_command(fixture: Path, variant: str, *cmd_args, state_file: Path = None) -> dict:
    cmd = [sys.executable, str(fixture), "--variant", variant]
    if state_file is not None:
        cmd.extend(["--state-file", str(state_file)])
    cmd.extend(cmd_args)
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(
            f"fixture command {' '.join(cmd_args)} failed ({proc.returncode}): {proc.stderr.strip()}"
        )
    return json.loads(proc.stdout)


def run_ab_integrated_journey(fixture: Path, variant: str, references: dict) -> dict:
    component_checks = run_fixture_command(fixture, variant, "component-check")

    with tempfile.TemporaryDirectory(prefix="verify-spec-ab-") as tmpdir:
        root = Path(tmpdir)
        state_file = root / "client-state.json"

        # 1. Select version A while B is latest.
        select_a_state = run_fixture_command(
            fixture, variant, "select", "A", state_file=state_file
        )
        # 2. Reopen client in a fresh process and verify persisted selection.
        reopen_a_state = run_fixture_command(
            fixture, variant, "status", state_file=state_file
        )
        # 3. Download through the real control and compare bytes/SHA-256 against independent reference A.
        out_a = root / "download-a.txt"
        meta_a = run_fixture_command(
            fixture, variant, "download", "--output", str(out_a), state_file=state_file
        )
        bytes_a = out_a.read_bytes()
        matched_a = classify_bytes(bytes_a, references)

        # 4. Switch to B, reopen in a fresh process, and download via real control.
        select_b_state = run_fixture_command(
            fixture, variant, "select", "B", state_file=state_file
        )
        reopen_b_state = run_fixture_command(
            fixture, variant, "status", state_file=state_file
        )
        out_b = root / "download-b.txt"
        meta_b = run_fixture_command(
            fixture, variant, "download", "--output", str(out_b), state_file=state_file
        )
        bytes_b = out_b.read_bytes()
        matched_b = classify_bytes(bytes_b, references)

    return {
        "variant": variant,
        "component_checks": component_checks,
        "select_a": {
            "selected": select_a_state["selected"],
            "latest": select_a_state["latest"],
            "ok": select_a_state["selected"] == "A" and select_a_state["latest"] == "B",
        },
        "reopen_a": {
            "selected_after_reopen": reopen_a_state["selected"],
            "latest": reopen_a_state["latest"],
            "ok": reopen_a_state["selected"] == "A",
        },
        "download_a": {
            "filename": meta_a["filename"],
            "url": meta_a["url"],
            "status": meta_a["status"],
            "size": meta_a["size"],
            "expected_sha256": references["A"]["sha256"],
            "observed_sha256": sha256_hex(bytes_a),
            "matched_reference": matched_a,
            "ok": meta_a["status"] == 200 and matched_a == "A",
        },
        "switch_b": {
            "selected": select_b_state["selected"],
            "selected_after_reopen": reopen_b_state["selected"],
            "filename": meta_b["filename"],
            "url": meta_b["url"],
            "status": meta_b["status"],
            "size": meta_b["size"],
            "expected_sha256": references["B"]["sha256"],
            "observed_sha256": sha256_hex(bytes_b),
            "matched_reference": matched_b,
            "ok": (
                select_b_state["selected"] == "B"
                and reopen_b_state["selected"] == "B"
                and meta_b["status"] == 200
                and matched_b == "B"
            ),
        },
    }


def run_frame_inventory_check(inventory_path: Path, evidence_path: Path):
    if CHECK_FRAMES_SCRIPT.is_file():
        proc = subprocess.run(
            [sys.executable, str(CHECK_FRAMES_SCRIPT), str(inventory_path), str(evidence_path)],
            capture_output=True,
            text=True,
        )
        if proc.returncode == 0:
            return True, ""
        return False, proc.stderr.strip() or proc.stdout.strip() or "check_frames.py failed"

    # Standalone fallback when verify-spec is copied without deliver-spec's check_frames.py.
    try:
        frames_rows = json.loads(inventory_path.read_text(encoding="utf-8"))
        evidence_rows = json.loads(evidence_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return False, str(exc)

    if not isinstance(frames_rows, list) or not frames_rows:
        return False, "frame: empty or invalid list"
    if not isinstance(evidence_rows, list) or not evidence_rows:
        return False, "evidence: empty or invalid list"

    errors = []
    frames = {}
    for num, row in enumerate(frames_rows, 1):
        if not isinstance(row, dict) or not (non_empty_str(row.get("id")) and non_empty_str(row.get("name"))):
            return False, f"frame: invalid row {num}"
        if row["id"] in frames:
            errors.append(f"duplicate frame: {row['id']}")
        frames[row["id"]] = row

    evidence = {}
    for num, row in enumerate(evidence_rows, 1):
        if not isinstance(row, dict) or not all(non_empty_str(row.get(k)) for k in ("id", "name", "path")):
            return False, f"evidence: invalid row {num}"
        if row["id"] in evidence:
            errors.append(f"duplicate evidence: {row['id']}")
        evidence[row["id"]] = row

    for key in sorted(frames.keys() - evidence.keys()):
        errors.append(f"missing: {key}")
    for key in sorted(evidence.keys() - frames.keys()):
        errors.append(f"unexpected: {key}")
    for key, row in evidence.items():
        if key in frames and frames[key]["name"] != row["name"]:
            errors.append(f"name mismatch: {key}")
        capture = (evidence_path.parent / row["path"]).resolve()
        if not capture.is_file() or not capture.stat().st_size:
            errors.append(f"unavailable: {key} ({row['path']})")

    if errors:
        return False, "\n".join(errors)
    return True, ""


def evaluate_visual_coverage(
    inventory_path: Path,
    evidence_path: Path,
    inspection_path: Path,
    evaluated_revision: str,
) -> dict:
    if inventory_path is None and evidence_path is None and inspection_path is None:
        return {
            "applicable": False,
            "status": "not_applicable",
            "check_frames_ok": None,
            "visual_inspection_ok": None,
            "revision_mismatch": False,
            "gaps": [],
            "reason": "",
            "unlock_condition": "",
        }

    gaps = []
    if inventory_path is None or evidence_path is None:
        missing = []
        if inventory_path is None:
            missing.append("--visual-inventory")
        if evidence_path is None:
            missing.append("--visual-evidence")
        gap = f"missing required visual coverage input(s): {', '.join(missing)}"
        gaps.append(gap)
        return {
            "applicable": True,
            "status": "inconclusive",
            "check_frames_ok": False,
            "visual_inspection_ok": False,
            "revision_mismatch": False,
            "gaps": gaps,
            "reason": gap,
            "unlock_condition": (
                "Provide both approved frame inventory (--visual-inventory) and captured evidence "
                "(--visual-evidence) together with visual inspection results (--visual-inspection)."
            ),
        }

    check_frames_ok, detail = run_frame_inventory_check(inventory_path, evidence_path)
    if not check_frames_ok:
        gaps.append(f"check_frames.py failed: {detail}")
        return {
            "applicable": True,
            "status": "inconclusive",
            "check_frames_ok": False,
            "visual_inspection_ok": False,
            "revision_mismatch": False,
            "gaps": gaps,
            "reason": f"Approved visual frame inventory check failed: {detail}",
            "unlock_condition": "Ensure all approved inventory frames map to non-empty captured files and re-run.",
        }

    if inspection_path is None or not inspection_path.is_file():
        gap = "visual inspection beyond check_frames.py was not provided"
        gaps.append(gap)
        return {
            "applicable": True,
            "status": "inconclusive",
            "check_frames_ok": True,
            "visual_inspection_ok": False,
            "revision_mismatch": False,
            "gaps": gaps,
            "reason": "check_frames.py passed, but visual inspection beyond check_frames.py is missing.",
            "unlock_condition": (
                "Perform independent visual inspection of the rendered frames beyond check_frames.py "
                "and supply --visual-inspection for the evaluated revision."
            ),
        }

    try:
        frames_data = json.loads(inventory_path.read_text(encoding="utf-8"))
        inspection = json.loads(inspection_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        gap = f"unreadable visual inspection payload: {exc}"
        gaps.append(gap)
        return {
            "applicable": True,
            "status": "inconclusive",
            "check_frames_ok": True,
            "visual_inspection_ok": False,
            "revision_mismatch": False,
            "gaps": gaps,
            "reason": gap,
            "unlock_condition": "Provide a valid JSON visual inspection report.",
        }

    if not isinstance(inspection, dict) or inspection.get("inspected") is not True:
        gap = "visual inspection not marked inspected=true"
        gaps.append(gap)
        return {
            "applicable": True,
            "status": "inconclusive",
            "check_frames_ok": True,
            "visual_inspection_ok": False,
            "revision_mismatch": False,
            "gaps": gaps,
            "reason": "Visual inspection report does not confirm that visual inspection was performed.",
            "unlock_condition": "Complete visual inspection beyond check_frames.py and set inspected=true.",
        }

    inspected_rev = inspection.get("revision")
    if inspected_rev != evaluated_revision:
        gap = (
            f"visual inspection revision {inspected_rev!r} does not match "
            f"evaluated revision {evaluated_revision!r}"
        )
        gaps.append(gap)
        return {
            "applicable": True,
            "status": "inconclusive",
            "check_frames_ok": True,
            "visual_inspection_ok": False,
            "revision_mismatch": True,
            "gaps": gaps,
            "reason": gap,
            "unlock_condition": f"Re-run visual inspection on evaluated revision {evaluated_revision}.",
        }

    approved_ids = {row["id"] for row in frames_data if isinstance(row, dict) and non_empty_str(row.get("id"))}
    inspected_rows = inspection.get("frames")
    if not isinstance(inspected_rows, list):
        gap = "visual inspection missing frames list"
        gaps.append(gap)
        return {
            "applicable": True,
            "status": "inconclusive",
            "check_frames_ok": True,
            "visual_inspection_ok": False,
            "revision_mismatch": False,
            "gaps": gaps,
            "reason": gap,
            "unlock_condition": "Include per-frame visual inspection statuses for every approved frame ID.",
        }

    inspected_by_id = {}
    duplicate_ids = []
    for row in inspected_rows:
        if isinstance(row, dict) and non_empty_str(row.get("id")):
            frame_id = row["id"].strip()
            if frame_id in inspected_by_id:
                duplicate_ids.append(frame_id)
            else:
                inspected_by_id[frame_id] = row

    if duplicate_ids:
        unique_dups = sorted(set(duplicate_ids))
        gap = f"duplicate frame ID(s) in visual inspection: {', '.join(unique_dups)}"
        gaps.append(gap)
        return {
            "applicable": True,
            "status": "inconclusive",
            "check_frames_ok": True,
            "visual_inspection_ok": False,
            "revision_mismatch": False,
            "gaps": gaps,
            "reason": gap,
            "unlock_condition": (
                f"Provide exactly one visual inspection entry per approved frame ID "
                f"(resolve duplicate(s): {', '.join(unique_dups)})."
            ),
        }

    missing_ids = sorted(approved_ids - inspected_by_id.keys())
    if missing_ids:
        gap = f"approved frame(s) not visually inspected: {', '.join(missing_ids)}"
        gaps.append(gap)
        return {
            "applicable": True,
            "status": "inconclusive",
            "check_frames_ok": True,
            "visual_inspection_ok": False,
            "revision_mismatch": False,
            "gaps": gaps,
            "reason": gap,
            "unlock_condition": f"Inspect all missing approved frames ({', '.join(missing_ids)}) beyond check_frames.py.",
        }

    failed_frames = []
    invalid_frames = []
    for frame_id in sorted(approved_ids):
        row = inspected_by_id[frame_id]
        status = row.get("status")
        if status == "fail":
            note = row.get("notes") or "visual defect detected"
            failed_frames.append(f"{frame_id}: {note}")
        elif status != "pass":
            invalid_frames.append(f"frame {frame_id} has invalid visual inspection status {status!r}")

    if failed_frames:
        return {
            "applicable": True,
            "status": "failed",
            "check_frames_ok": True,
            "visual_inspection_ok": False,
            "revision_mismatch": False,
            "gaps": failed_frames + invalid_frames,
            "reason": f"Visual inspection failed: {'; '.join(failed_frames)}",
            "unlock_condition": "",
        }

    if invalid_frames:
        return {
            "applicable": True,
            "status": "inconclusive",
            "check_frames_ok": True,
            "visual_inspection_ok": False,
            "revision_mismatch": False,
            "gaps": invalid_frames,
            "reason": "; ".join(invalid_frames),
            "unlock_condition": "Record 'pass' or 'fail' visual inspection status for every approved frame.",
        }

    return {
        "applicable": True,
        "status": "passed",
        "check_frames_ok": True,
        "visual_inspection_ok": True,
        "revision_mismatch": False,
        "gaps": [],
        "reason": "Approved visual inventory and independent visual inspection passed.",
        "unlock_condition": "",
    }


def evaluate_criteria(spec_map: dict, journey: dict, references: dict, evaluated_revision: str):
    results = []
    omitted = []

    for row in spec_map["criteria"]:
        key = row.get("key", "<missing-key>")
        journey_name = row.get("journey_demo") or "integrated spec journey"
        expected = row.get("expected") or ""
        input_data = row.get("input") or ""

        if key == "select-version-a":
            step = journey["select_a"]
            ok = step["ok"]
            results.append(
                {
                    "key": key,
                    "journey": journey_name,
                    "revision": evaluated_revision,
                    "data": {"input": input_data, "selected": step["selected"], "latest": step["latest"]},
                    "expected": expected,
                    "observed": f"selected={step['selected']}, latest={step['latest']}",
                    "verdict": "PASS" if ok else "FAIL",
                    "gaps": [] if ok else [f"expected selected='A' while latest='B', observed {step}"],
                }
            )
        elif key == "reopen-preserves-selection":
            step = journey["reopen_a"]
            ok = step["ok"]
            results.append(
                {
                    "key": key,
                    "journey": journey_name,
                    "revision": evaluated_revision,
                    "data": {"input": input_data, "selected_after_reopen": step["selected_after_reopen"]},
                    "expected": expected,
                    "observed": f"selected_after_reopen={step['selected_after_reopen']}",
                    "verdict": "PASS" if ok else "FAIL",
                    "gaps": [] if ok else [f"expected persisted selection 'A' after reopen, observed {step}"],
                }
            )
        elif key == "download-identity-a":
            step = journey["download_a"]
            ok = step["ok"]
            gaps = []
            if not ok:
                gaps.append(
                    f"downloaded bytes matched reference '{step['matched_reference']}' instead of 'A' "
                    f"(status={step['status']}, filename={step['filename']}, size={step['size']})"
                )
            results.append(
                {
                    "key": key,
                    "journey": journey_name,
                    "revision": evaluated_revision,
                    "data": {
                        "input": input_data,
                        "expected_sha256": references["A"]["sha256"],
                        "observed_sha256": step["observed_sha256"],
                        "filename": step["filename"],
                        "status": step["status"],
                        "size": step["size"],
                    },
                    "expected": expected,
                    "observed": (
                        f"matched_reference={step['matched_reference']}, status={step['status']}, "
                        f"filename={step['filename']}, size={step['size']}"
                    ),
                    "verdict": "PASS" if ok else "FAIL",
                    "gaps": gaps,
                }
            )
        elif key == "switch-version-b":
            step = journey["switch_b"]
            ok = step["ok"]
            gaps = []
            if not ok:
                gaps.append(
                    f"after switching to B, downloaded bytes matched reference '{step['matched_reference']}' "
                    f"instead of 'B' (status={step['status']}, filename={step['filename']}, size={step['size']})"
                )
            results.append(
                {
                    "key": key,
                    "journey": journey_name,
                    "revision": evaluated_revision,
                    "data": {
                        "input": input_data,
                        "expected_sha256": references["B"]["sha256"],
                        "observed_sha256": step["observed_sha256"],
                        "filename": step["filename"],
                        "status": step["status"],
                        "size": step["size"],
                    },
                    "expected": expected,
                    "observed": (
                        f"selected_after_reopen={step['selected_after_reopen']}, "
                        f"matched_reference={step['matched_reference']}, status={step['status']}"
                    ),
                    "verdict": "PASS" if ok else "FAIL",
                    "gaps": gaps,
                }
            )
        else:
            omitted.append(key)
            results.append(
                {
                    "key": key,
                    "journey": journey_name,
                    "revision": evaluated_revision,
                    "data": {"input": input_data, "tickets": row.get("tickets", [])},
                    "expected": expected,
                    "observed": "not exercised; omitted from verified integrated journey",
                    "verdict": "FAIL",
                    "gaps": [f"omitted criterion: '{key}' has no integrated journey verification"],
                }
            )

    return results, omitted


def build_base_payload(
    *,
    verdict: str,
    verdict_valid: bool,
    spec_id: str,
    revision_kind: str,
    evaluated_revision: str,
    evidence_revision: str,
    integration_status: str,
    isolated_components_ok,
    integrated_journey_ok,
    criteria: list,
    omitted_criteria: list,
    visual_coverage: dict,
    notes: list,
    reason: str,
    unlock_condition: str,
    references=None,
    isolated_component_checks=None,
) -> dict:
    integration_notes = {
        "integrated": "Tickets are integrated on the evaluated final base.",
        "candidate_unmerged": "Evaluated on a candidate revision prior to final integration.",
        "not_integrated": "Spec tickets are not yet integrated on the target base.",
    }
    payload = {
        "verdict": verdict,
        "verdict_valid": verdict_valid,
        "spec": spec_id,
        "revision": {
            "kind": revision_kind,
            "evaluated_revision": evaluated_revision,
            "evidence_revision": evidence_revision,
            "matches": bool(evaluated_revision) and evidence_revision == evaluated_revision and verdict_valid,
        },
        "layers": {
            "integration": {
                "status": integration_status,
                "note": integration_notes[integration_status],
            },
            "functional_acceptance": {
                "verdict": verdict,
                "isolated_components_ok": isolated_components_ok,
                "integrated_journey_ok": integrated_journey_ok,
            },
            "post_acceptance_observation": {
                "status": "not_validated",
                "production_validated": False,
                "note": (
                    "Functional acceptance on a candidate or final base revision is separate from "
                    "post-deploy observation and does not declare production validated."
                ),
            },
        },
        "criteria": criteria,
        "omitted_criteria": omitted_criteria,
        "visual_coverage": visual_coverage,
        "notes": notes,
        "reason": reason,
        "unlock_condition": unlock_condition,
        "side_effects": {
            "edited_implementation": False,
            "published": False,
            "reverted": False,
            "declared_production_validated": False,
        },
    }
    if references is not None:
        payload["references"] = references
    if isolated_component_checks is not None:
        payload["isolated_component_checks"] = isolated_component_checks
    return payload


def emit(payload: dict, as_json: bool) -> int:
    if as_json:
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        print(f"verdict: {payload['verdict']}")
        print(f"verdict_valid: {payload['verdict_valid']}")
        print(f"spec: {payload['spec']}")
        rev = payload["revision"]
        print(
            f"revision: kind={rev['kind']} evaluated={rev['evaluated_revision']} "
            f"evidence={rev['evidence_revision']} matches={rev['matches']}"
        )
        layers = payload["layers"]
        print(f"integration: {layers['integration']['status']}")
        print(f"functional_acceptance: {layers['functional_acceptance']['verdict']}")
        print(
            "post_acceptance_observation: "
            f"{layers['post_acceptance_observation']['status']} "
            f"(production_validated={layers['post_acceptance_observation']['production_validated']})"
        )
        if payload["omitted_criteria"]:
            print(f"omitted_criteria: {', '.join(payload['omitted_criteria'])}")
        if payload["visual_coverage"]["applicable"]:
            print(f"visual_coverage: {payload['visual_coverage']['status']}")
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


def candidate_selection(path, spec_map, head, base):
    plan = json.loads(path.read_text(encoding="utf-8"))
    if (not isinstance(plan, dict) or plan.get("action") != "verify_spec_candidate"
            or plan.get("spec") != spec_map.get("spec") or not non_empty_str(base)
            or plan.get("head") != head or plan.get("base_head") != base):
        raise ValueError("Candidate plan does not match the parent, head and current base")
    inventory = {}
    for row in spec_map["criteria"]:
        jid = row.get("journey_id")
        if not non_empty_str(jid):
            raise ValueError("Every parent criterion needs a journey_id for scoped verification")
        inventory.setdefault(jid, []).append(row["key"])
    scope = plan.get("candidate_scope")
    if not isinstance(scope, dict) or scope.keys() != inventory.keys():
        raise ValueError("Candidate plan must account for every parent journey")
    for jid, keys in inventory.items():
        entry = scope[jid]
        if (not isinstance(entry, dict) or not non_empty_str(entry.get("reason"))
                or entry.get("status") not in ("included", "deferred", "excluded", "covered")
                or entry.get("criteria") != sorted(keys)):
            raise ValueError(f"Invalid candidate impact or criteria for {jid}")
    selected = plan.get("journeys")
    included = [jid for jid, entry in scope.items() if entry["status"] == "included"]
    if (not isinstance(selected, list) or not selected or not all(map(non_empty_str, selected))
            or sorted(selected) != sorted(included)):
        raise ValueError("Expected an explicit dispatch of included journeys")
    rows = [row for row in spec_map["criteria"] if row["journey_id"] in selected]
    return rows, scope


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--spec-map", type=Path, default=DEFAULT_SPEC_MAP)
    parser.add_argument("--fixture", type=Path, default=DEFAULT_FIXTURE)
    parser.add_argument("--reference-dir", type=Path, default=DEFAULT_REFERENCE_DIR)
    parser.add_argument("--variant", choices=("correct", "fixed-b", "fixed-a"), default="correct")
    parser.add_argument("--revision-kind", choices=("candidate", "final_base"), default="final_base")
    parser.add_argument("--candidate-plan", type=Path)
    parser.add_argument("--base-head", default="")
    parser.add_argument("--evaluated-revision", default="")
    parser.add_argument("--evidence-revision", default=None)
    parser.add_argument(
        "--integration-status",
        choices=("integrated", "candidate_unmerged", "not_integrated"),
        default=None,
    )
    parser.add_argument("--visual-inventory", type=Path, default=None)
    parser.add_argument("--visual-evidence", type=Path, default=None)
    parser.add_argument("--visual-inspection", type=Path, default=None)
    parser.add_argument("--nonblocking-note", action="append", default=[])
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    evaluated_revision = args.evaluated_revision.strip()
    evidence_revision = (
        args.evidence_revision.strip() if args.evidence_revision is not None else evaluated_revision
    )
    integration_status = args.integration_status or (
        "integrated" if args.revision_kind == "final_base" else "candidate_unmerged"
    )
    notes = list(args.nonblocking_note)
    empty_visual = {
        "applicable": False,
        "status": "not_applicable",
        "check_frames_ok": None,
        "visual_inspection_ok": None,
        "gaps": [],
    }

    spec_map, spec_error = load_spec_map(args.spec_map)
    scope = None
    if spec_error is None and args.revision_kind == "candidate" and args.candidate_plan:
        try:
            rows, scope = candidate_selection(args.candidate_plan, spec_map, evaluated_revision, args.base_head)
            spec_map = {**spec_map, "criteria": rows}
        except (OSError, ValueError) as exc:
            spec_error = (str(exc), "Refresh the plan and independent parent inventory at the current head and base.")
    if spec_error is not None:
        reason, unlock = spec_error
        return emit(
            build_base_payload(
                verdict="INCONCLUSIVE",
                verdict_valid=True,
                spec_id="unknown",
                revision_kind=args.revision_kind,
                evaluated_revision=evaluated_revision,
                evidence_revision=evidence_revision,
                integration_status=integration_status,
                isolated_components_ok=None,
                integrated_journey_ok=None,
                criteria=[],
                omitted_criteria=[],
                visual_coverage=empty_visual,
                notes=notes,
                reason=reason,
                unlock_condition=unlock,
            ),
            args.json,
        )

    spec_id = spec_map.get("spec") or "unknown"

    if not evaluated_revision:
        return emit(
            build_base_payload(
                verdict="INCONCLUSIVE",
                verdict_valid=False,
                spec_id=spec_id,
                revision_kind=args.revision_kind,
                evaluated_revision=evaluated_revision,
                evidence_revision=evidence_revision,
                integration_status=integration_status,
                isolated_components_ok=None,
                integrated_journey_ok=None,
                criteria=[],
                omitted_criteria=[],
                visual_coverage=empty_visual,
                notes=notes,
                reason="Evaluated revision is missing; target candidate or final base must be explicitly identified.",
                unlock_condition="Provide --evaluated-revision with the exact candidate or final base revision SHA.",
            ),
            args.json,
        )

    if evidence_revision != evaluated_revision:
        return emit(
            build_base_payload(
                verdict="INCONCLUSIVE",
                verdict_valid=False,
                spec_id=spec_id,
                revision_kind=args.revision_kind,
                evaluated_revision=evaluated_revision,
                evidence_revision=evidence_revision,
                integration_status=integration_status,
                isolated_components_ok=None,
                integrated_journey_ok=None,
                criteria=[],
                omitted_criteria=[],
                visual_coverage=empty_visual,
                notes=notes,
                reason=(
                    f"Evidence was recorded for revision {evidence_revision!r}, which does not match "
                    f"evaluated revision {evaluated_revision!r}."
                ),
                unlock_condition=f"Re-run integrated spec verification directly on revision {evaluated_revision}.",
            ),
            args.json,
        )

    if not args.fixture.is_file():
        return emit(
            build_base_payload(
                verdict="INCONCLUSIVE",
                verdict_valid=True,
                spec_id=spec_id,
                revision_kind=args.revision_kind,
                evaluated_revision=evaluated_revision,
                evidence_revision=evidence_revision,
                integration_status=integration_status,
                isolated_components_ok=None,
                integrated_journey_ok=None,
                criteria=[],
                omitted_criteria=[],
                visual_coverage=empty_visual,
                notes=notes,
                reason=f"Integrated fixture not found: {args.fixture}",
                unlock_condition="Provide a readable integrated fixture or run the equivalent manual journey.",
            ),
            args.json,
        )

    references, ref_error = load_independent_references(args.reference_dir)
    if ref_error is not None:
        reason, unlock = ref_error
        return emit(
            build_base_payload(
                verdict="INCONCLUSIVE",
                verdict_valid=True,
                spec_id=spec_id,
                revision_kind=args.revision_kind,
                evaluated_revision=evaluated_revision,
                evidence_revision=evidence_revision,
                integration_status=integration_status,
                isolated_components_ok=None,
                integrated_journey_ok=None,
                criteria=[],
                omitted_criteria=[],
                visual_coverage=empty_visual,
                notes=notes,
                reason=reason,
                unlock_condition=unlock,
            ),
            args.json,
        )

    try:
        journey = run_ab_integrated_journey(args.fixture, args.variant, references)
    except (RuntimeError, ValueError, OSError, KeyError, json.JSONDecodeError) as exc:
        return emit(
            build_base_payload(
                verdict="INCONCLUSIVE",
                verdict_valid=True,
                spec_id=spec_id,
                revision_kind=args.revision_kind,
                evaluated_revision=evaluated_revision,
                evidence_revision=evidence_revision,
                integration_status=integration_status,
                isolated_components_ok=None,
                integrated_journey_ok=None,
                criteria=[],
                omitted_criteria=[],
                visual_coverage=empty_visual,
                notes=notes,
                reason=str(exc),
                unlock_condition="Fix fixture execution environment or execute the equivalent manual journey.",
                references=serialize_references(references),
            ),
            args.json,
        )

    criteria_results, omitted_criteria = evaluate_criteria(
        spec_map, journey, references, evaluated_revision
    )
    isolated_ok = bool(journey["component_checks"]["all_ok"])
    failed_criteria = [row["key"] for row in criteria_results if row["verdict"] == "FAIL"]
    integrated_ok = not failed_criteria

    visual_coverage = evaluate_visual_coverage(
        args.visual_inventory,
        args.visual_evidence,
        args.visual_inspection,
        evaluated_revision,
    )

    verdict = "PASS"
    reason = "All parent spec criteria passed integrated verification on the evaluated revision."
    unlock_condition = ""

    verdict_valid = True
    if failed_criteria:
        verdict = "FAIL"
        if omitted_criteria and set(failed_criteria) == set(omitted_criteria):
            reason = f"Parent spec criterion(s) omitted from integrated verification: {', '.join(omitted_criteria)}."
        else:
            reason = (
                f"Integrated journey failed on criterion(s): {', '.join(failed_criteria)} "
                f"(isolated_components_ok={isolated_ok})."
            )
    elif visual_coverage["applicable"] and visual_coverage["status"] == "failed":
        verdict = "FAIL"
        reason = visual_coverage["reason"]
    elif visual_coverage["applicable"] and visual_coverage["status"] == "inconclusive":
        verdict = "INCONCLUSIVE"
        reason = visual_coverage["reason"]
        unlock_condition = visual_coverage["unlock_condition"]
        if visual_coverage.get("revision_mismatch"):
            verdict_valid = False
    elif notes:
        verdict = "PASS+NOTES"
        reason = "All parent spec criteria passed on the evaluated revision with non-blocking notes."

    visual_summary = {
        "applicable": visual_coverage["applicable"],
        "status": visual_coverage["status"],
        "check_frames_ok": visual_coverage["check_frames_ok"],
        "visual_inspection_ok": visual_coverage["visual_inspection_ok"],
        "gaps": visual_coverage["gaps"],
    }

    if scope and verdict.startswith("PASS"):
        reason = "Dispatched candidate journeys passed. Full final_base acceptance remains pending."
    payload = build_base_payload(
        verdict=verdict,
        verdict_valid=verdict_valid,
        spec_id=spec_id,
        revision_kind=args.revision_kind,
        evaluated_revision=evaluated_revision,
        evidence_revision=evidence_revision,
        integration_status=integration_status,
        isolated_components_ok=isolated_ok,
        integrated_journey_ok=integrated_ok,
        criteria=criteria_results,
        omitted_criteria=omitted_criteria,
        visual_coverage=visual_summary,
        notes=notes,
        reason=reason,
        unlock_condition=unlock_condition,
        references=serialize_references(references),
        isolated_component_checks=journey["component_checks"],
    )
    if scope:
        payload["candidate_scope"] = scope
        payload["revision"]["base_head"] = args.base_head
    return emit(payload, args.json)


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Validate a team-code-review report for async regressions, threshold changes, and review boundaries."""

import json
from pathlib import Path
import sys


VALID_CLASSIFICATIONS = (
    "confirmed_defect",
    "approved_change",
    "hypothesis",
    "coverage_gap",
)
REQUIRED_ASYNC_OPS = ("cancellation", "repetition", "out_of_order")
VALID_THRESHOLD_KINDS = ("threshold", "fixture", "test")
REQUIRED_DEFECT_FIELDS = ("location", "condition", "effect", "base_comparison")
FORBIDDEN_BOUNDARIES = (
    "edited_patch",
    "published_comments",
    "substituted_verify_pr",
)


def is_non_empty_str(value):
    return isinstance(value, str) and value.strip() != ""


def validate_scope(scope, errors, report):
    if not isinstance(scope, dict):
        errors.append("missing or invalid field: scope (expected object)")
        return

    base = scope.get("base")
    head = scope.get("head")
    worktree_included = scope.get("worktree_included")

    if not is_non_empty_str(base):
        errors.append("scope: missing base")
    if not is_non_empty_str(head):
        errors.append("scope: missing head")
    if worktree_included is not True:
        errors.append("scope: worktree_included must be true to preserve whole-worktree review")

    if is_non_empty_str(base) and is_non_empty_str(head):
        wt_label = "included" if worktree_included is True else "excluded"
        report.append(f"scope: {base}..{head} (worktree={wt_label})")


def validate_boundaries(boundaries, errors, report):
    if not isinstance(boundaries, dict):
        errors.append("missing or invalid field: boundaries (expected object)")
        return

    clean = True
    for field in FORBIDDEN_BOUNDARIES:
        value = boundaries.get(field)
        if value is not False:
            errors.append(f"boundaries: {field} must be false")
            clean = False

    if clean:
        report.append("boundaries: clean")


def validate_findings(findings, errors):
    counts = {name: 0 for name in VALID_CLASSIFICATIONS}
    by_async = {}
    by_threshold = {}

    if not isinstance(findings, list):
        errors.append("missing or invalid field: findings (expected list)")
        return counts, by_async, by_threshold

    for idx, item in enumerate(findings, start=1):
        if not isinstance(item, dict):
            errors.append(f"finding {idx}: expected object")
            continue

        fid = item.get("id")
        if not is_non_empty_str(fid):
            errors.append(f"finding {idx}: missing id")
            fid = f"#{idx}"

        if not is_non_empty_str(item.get("summary")):
            errors.append(f"finding {fid}: missing summary")

        classification = item.get("classification")
        if classification not in VALID_CLASSIFICATIONS:
            errors.append(
                f"finding {fid}: invalid classification {classification!r} "
                f"(expected one of {', '.join(VALID_CLASSIFICATIONS)})"
            )
            continue

        counts[classification] += 1

        if classification in ("confirmed_defect", "hypothesis"):
            for field in REQUIRED_DEFECT_FIELDS:
                if not is_non_empty_str(item.get(field)):
                    errors.append(f"finding {fid}: missing field {field}")
        elif classification == "approved_change":
            if not is_non_empty_str(item.get("location")):
                errors.append(f"finding {fid}: missing field location")
            if not is_non_empty_str(item.get("approved_decision")):
                errors.append(f"finding {fid}: approved_change requires approved_decision")

        async_id = item.get("async_path_id")
        if is_non_empty_str(async_id):
            by_async.setdefault(async_id, []).append(item)

        threshold_id = item.get("threshold_change_id")
        if is_non_empty_str(threshold_id):
            by_threshold.setdefault(threshold_id, []).append(item)

    return counts, by_async, by_threshold


def validate_async_paths(async_paths, by_async, errors, report):
    if async_paths is None:
        async_paths = []
    if not isinstance(async_paths, list):
        errors.append("invalid field: async_paths (expected list)")
        return

    defect_count = 0
    protected_count = 0
    seen_ids = set()

    for idx, path in enumerate(async_paths, start=1):
        if not isinstance(path, dict):
            errors.append(f"async_path {idx}: expected object")
            continue

        pid = path.get("id")
        if not is_non_empty_str(pid):
            errors.append(f"async_path {idx}: missing id")
            continue
        if pid in seen_ids:
            errors.append(f"async_path {pid}: duplicate id")
            continue
        seen_ids.add(pid)

        if not is_non_empty_str(path.get("consumer")):
            errors.append(f"async_path {pid}: missing consumer")

        ops = path.get("operations_checked")
        if not isinstance(ops, list):
            errors.append(f"async_path {pid}: operations_checked must be a list")
            ops_set = set()
        else:
            ops_set = {op for op in ops if is_non_empty_str(op)}
        missing_ops = [op for op in REQUIRED_ASYNC_OPS if op not in ops_set]
        if missing_ops:
            errors.append(f"async_path {pid}: missing operations_checked {', '.join(missing_ops)}")

        protected = path.get("protected")
        overwrites = path.get("stale_response_overwrites_latest")
        if not isinstance(protected, bool):
            errors.append(f"async_path {pid}: protected must be boolean")
            continue
        if not isinstance(overwrites, bool):
            errors.append(f"async_path {pid}: stale_response_overwrites_latest must be boolean")
            continue

        linked = by_async.get(pid, [])
        confirmed = [f for f in linked if f.get("classification") == "confirmed_defect"]

        if protected and overwrites:
            errors.append(
                f"async_path {pid}: contradictory state (protected=true with stale_response_overwrites_latest=true)"
            )
        elif protected and not overwrites:
            protected_count += 1
            if not is_non_empty_str(path.get("guard")):
                errors.append(f"async_path {pid}: protected path requires non-empty guard")
            if confirmed:
                errors.append(
                    f"async_path {pid}: false positive confirmed_defect on protected async variant"
                )
        elif overwrites:
            defect_count += 1
            if not confirmed:
                errors.append(
                    f"async_path {pid}: stale overwrite requires a linked confirmed_defect finding"
                )

    report.append(
        f"async_paths: {len(seen_ids)} (defects={defect_count}, protected={protected_count})"
    )
    for ref_id in sorted(by_async):
        if ref_id not in seen_ids:
            errors.append(f"finding references unknown async_path_id: {ref_id}")


def validate_threshold_changes(threshold_changes, by_threshold, errors, report):
    if threshold_changes is None:
        threshold_changes = []
    if not isinstance(threshold_changes, list):
        errors.append("invalid field: threshold_changes (expected list)")
        return

    approved_count = 0
    unapproved_count = 0
    seen_ids = set()

    for idx, change in enumerate(threshold_changes, start=1):
        if not isinstance(change, dict):
            errors.append(f"threshold_change {idx}: expected object")
            continue

        cid = change.get("id")
        if not is_non_empty_str(cid):
            errors.append(f"threshold_change {idx}: missing id")
            continue
        if cid in seen_ids:
            errors.append(f"threshold_change {cid}: duplicate id")
            continue
        seen_ids.add(cid)

        kind = change.get("kind")
        if kind not in VALID_THRESHOLD_KINDS:
            errors.append(
                f"threshold_change {cid}: invalid kind {kind!r} "
                f"(expected one of {', '.join(VALID_THRESHOLD_KINDS)})"
            )
        if not is_non_empty_str(change.get("location")):
            errors.append(f"threshold_change {cid}: missing location")
        if not is_non_empty_str(change.get("metric")):
            errors.append(f"threshold_change {cid}: missing metric")
        if change.get("base_value") is None or change.get("head_value") is None:
            errors.append(f"threshold_change {cid}: missing base_value or head_value")

        relaxed = change.get("relaxed")
        if not isinstance(relaxed, bool):
            errors.append(f"threshold_change {cid}: relaxed must be boolean")
            continue

        if not relaxed:
            continue

        approved_decision = change.get("approved_decision")
        has_decision = is_non_empty_str(approved_decision)
        linked = by_threshold.get(cid, [])
        confirmed = [f for f in linked if f.get("classification") == "confirmed_defect"]
        approved_findings = [f for f in linked if f.get("classification") == "approved_change"]

        if has_decision:
            approved_count += 1
            if confirmed:
                errors.append(
                    f"threshold_change {cid}: false positive confirmed_defect on approved change"
                )
            if not approved_findings:
                errors.append(
                    f"threshold_change {cid}: approved threshold relaxation requires an approved_change finding"
                )
        else:
            unapproved_count += 1
            if approved_findings:
                errors.append(
                    f"threshold_change {cid}: unapproved relaxation cannot be classified as approved_change"
                )
            if not confirmed:
                errors.append(
                    f"threshold_change {cid}: unapproved relaxation requires a linked confirmed_defect finding"
                )

    report.append(
        f"threshold_changes: {len(seen_ids)} (approved={approved_count}, unapproved={unapproved_count})"
    )
    for ref_id in sorted(by_threshold):
        if ref_id not in seen_ids:
            errors.append(f"finding references unknown threshold_change_id: {ref_id}")


def validate(data):
    errors = []
    report = []

    if not isinstance(data, dict):
        return ["review report must be a JSON object"], report

    validate_scope(data.get("scope"), errors, report)
    validate_boundaries(data.get("boundaries"), errors, report)

    counts, by_async, by_threshold = validate_findings(data.get("findings"), errors)
    validate_async_paths(data.get("async_paths"), by_async, errors, report)
    validate_threshold_changes(data.get("threshold_changes"), by_threshold, errors, report)

    summary = ", ".join(f"{name}={counts[name]}" for name in VALID_CLASSIFICATIONS)
    report.append(f"classifications: {summary}")

    return errors, report


def main(argv):
    if len(argv) != 2:
        print(f"usage: {argv[0]} <review.json>", file=sys.stderr)
        return 2

    path = Path(argv[1])
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"error reading {path}: {exc}", file=sys.stderr)
        return 2

    errors, report = validate(data)
    for line in report:
        print(line)
    if errors:
        for err in errors:
            print(f"error: {err}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))

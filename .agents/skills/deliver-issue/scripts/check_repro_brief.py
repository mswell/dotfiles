#!/usr/bin/env python3
"""Validate a deliver-issue reproduction, hypothesis, and dependency brief."""

import json
from pathlib import Path
import sys


VALID_MODES = ("spec", "standalone")
VALID_KINDS = ("bug", "feature", "chore", "docs")
REQUIRED_BUG_FIELDS = ("reproduction", "hypothesis", "evidence", "preserved_behavior")
REQUIRED_ALT_FIELDS = (
    "name",
    "smallest_experiment",
    "cost",
    "reversibility",
    "product_impact",
)


def is_non_empty_str(value):
    return isinstance(value, str) and value.strip() != ""


def validate_bug(data, errors, report):
    for field in REQUIRED_BUG_FIELDS:
        if not is_non_empty_str(data.get(field)):
            errors.append(f"missing field: {field}")

    has_history = is_non_empty_str(data.get("historical_constraint"))
    has_gap = data.get("history_unknown") is True and is_non_empty_str(data.get("history_gap"))
    if has_history:
        report.append("history: recorded")
    elif has_gap:
        report.append("history: gap declared")
    else:
        errors.append("missing field: historical_constraint (or history_unknown with history_gap)")

    alternatives = data.get("alternatives")
    if alternatives is None:
        report.append("alternatives compared: skipped")
        return
    if not isinstance(alternatives, list):
        errors.append("invalid field: alternatives (expected list)")
        return

    if len(alternatives) < 2:
        report.append("alternatives compared: skipped")
        return

    analysis_mode = data.get("analysis_mode")
    if analysis_mode is None:
        analysis_mode = "local"
    elif not is_non_empty_str(analysis_mode):
        errors.append("invalid field: analysis_mode")
        analysis_mode = "local"

    valid_count = 0
    for idx, alt in enumerate(alternatives, start=1):
        if not isinstance(alt, dict):
            errors.append(f"invalid alternative {idx}: expected object")
            continue
        missing = [f for f in REQUIRED_ALT_FIELDS if not is_non_empty_str(alt.get(f))]
        if missing:
            errors.append(f"invalid alternative {idx}: missing {', '.join(missing)}")
        else:
            valid_count += 1

    report.append(f"alternatives compared: {valid_count}")
    report.append(f"analysis: {analysis_mode}")


def validate_open_pr_dependency(mode, dep, errors, report):
    if not isinstance(dep, dict):
        errors.append("invalid field: open_pr_dependency (expected object)")
        return

    pr = dep.get("pr")
    missing_contract = dep.get("missing_contract")
    action = dep.get("action")
    base_changed = dep.get("base_changed")
    stack_created = dep.get("stack_created")

    if not is_non_empty_str(pr):
        errors.append("open_pr_dependency: missing pr")
    if not is_non_empty_str(missing_contract):
        errors.append("open_pr_dependency: missing missing_contract")
    if not is_non_empty_str(action):
        errors.append("open_pr_dependency: missing action")
    if not isinstance(base_changed, bool):
        errors.append("open_pr_dependency: base_changed must be boolean")
    if not isinstance(stack_created, bool):
        errors.append("open_pr_dependency: stack_created must be boolean")

    if mode == "spec":
        if action != "return_to_parent":
            errors.append("open_pr_dependency: spec mode requires action=return_to_parent")
        if base_changed is True:
            errors.append("open_pr_dependency: spec mode forbids base_changed=true")
        if stack_created is True:
            errors.append("open_pr_dependency: spec mode forbids stack_created=true")
    elif mode == "standalone":
        if action not in ("propose_stack", "return_to_parent"):
            errors.append(
                "open_pr_dependency: standalone mode action must be propose_stack or return_to_parent"
            )
        if (base_changed is True or stack_created is True) and dep.get("explicit_approval") is not True:
            errors.append(
                "open_pr_dependency: standalone mode requires explicit_approval=true before changing base or stacking"
            )

    if is_non_empty_str(action) and is_non_empty_str(pr):
        report.append(f"open_pr_dependency: {action} ({pr})")
    if is_non_empty_str(missing_contract):
        report.append(f"missing_contract: {missing_contract}")


def validate(data):
    errors = []
    report = []

    if not isinstance(data, dict):
        return ["brief must be a JSON object"], report

    mode = data.get("mode")
    if mode not in VALID_MODES:
        errors.append(f"invalid mode: {mode!r} (expected one of {', '.join(VALID_MODES)})")
    else:
        report.append(f"mode: {mode}")

    if not is_non_empty_str(data.get("issue")):
        errors.append("missing field: issue")

    if mode == "spec" and not is_non_empty_str(data.get("spec")):
        errors.append("missing field: spec")

    kind = data.get("kind")
    if kind not in VALID_KINDS:
        errors.append(f"invalid kind: {kind!r} (expected one of {', '.join(VALID_KINDS)})")
    else:
        report.append(f"kind: {kind}")

    if kind == "bug":
        validate_bug(data, errors, report)

    if "open_pr_dependency" in data and data["open_pr_dependency"] is not None:
        validate_open_pr_dependency(mode, data["open_pr_dependency"], errors, report)

    return errors, report


def main(argv):
    if len(argv) != 2:
        print(f"usage: {argv[0]} <brief.json>", file=sys.stderr)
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

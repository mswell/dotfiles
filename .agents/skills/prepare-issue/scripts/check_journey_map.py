"""Validate a prepare-issue journey and preservation map against spec or standalone rules."""

import argparse
import json
from pathlib import Path
import sys


CORE_FIELDS = (
    "key",
    "consumer",
    "input",
    "initial_state",
    "action",
    "expected",
    "test_interface",
)
QUESTION_FIELDS = ("decision", "consequence", "risk", "maintenance")


def non_empty_str(value):
    return isinstance(value, str) and bool(value.strip())


def non_empty_str_list(value):
    return isinstance(value, list) and bool(value) and all(non_empty_str(item) for item in value)


def validate_questions(questions, errors):
    valid = []
    if questions is None:
        return valid
    if not isinstance(questions, list):
        errors.append("invalid questions: expected list")
        return valid
    for number, item in enumerate(questions, 1):
        if not isinstance(item, dict):
            errors.append(f"invalid question {number}: expected object")
            continue
        missing = [field for field in QUESTION_FIELDS if not non_empty_str(item.get(field))]
        if missing:
            errors.append(f"invalid question {number}: missing {', '.join(missing)}")
            continue
        valid.append(item)
    return valid


def validate_map(path):
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("map: expected JSON object")

    errors = []
    mode = data.get("mode")
    if mode not in ("spec", "standalone"):
        errors.append("invalid mode: expected 'spec' or 'standalone'")
        return mode, 0, 0, [], [], errors

    if mode == "spec" and not non_empty_str(data.get("spec")):
        errors.append("missing field: spec")
    if mode == "standalone" and not non_empty_str(data.get("issue")):
        errors.append("missing field: issue")

    criteria = data.get("criteria")
    if not isinstance(criteria, list) or not criteria:
        errors.append("empty criteria list")
        return mode, 0, 0, [], [], errors

    seen_keys = set()
    covered = 0
    covered_keys = []
    gaps = []

    for number, row in enumerate(criteria, 1):
        if not isinstance(row, dict):
            errors.append(f"invalid criterion {number}: expected object")
            continue
        row_valid = True
        key = row.get("key")
        label = key.strip() if non_empty_str(key) else f"row-{number}"
        if non_empty_str(key):
            if label in seen_keys:
                errors.append(f"duplicate key: {label}")
                row_valid = False
            else:
                seen_keys.add(label)

        for field in CORE_FIELDS:
            if not non_empty_str(row.get(field)):
                errors.append(f"missing field: {label}.{field}")
                row_valid = False

        if not non_empty_str_list(row.get("preserved_properties")):
            errors.append(f"missing field: {label}.preserved_properties")
            row_valid = False

        if mode == "spec":
            if not non_empty_str(row.get("journey_demo")):
                errors.append(f"missing field: {label}.journey_demo")
                row_valid = False
            tickets = row.get("tickets")
            if not isinstance(tickets, list) or not all(non_empty_str(t) for t in tickets):
                errors.append(f"invalid field: {label}.tickets")
                row_valid = False
            else:
                seen_tickets = set()
                for ticket in tickets:
                    cleaned = ticket.strip()
                    if cleaned in seen_tickets:
                        errors.append(f"duplicate ticket: {label}/{cleaned}")
                        row_valid = False
                    seen_tickets.add(cleaned)
                if tickets:
                    if row_valid:
                        covered += 1
                        covered_keys.append(label)
                else:
                    gaps.append(label)
        elif row_valid:
            covered += 1
            covered_keys.append(label)

    questions = validate_questions(data.get("questions"), errors)
    for gap in gaps:
        errors.append(f"gap: {gap}")
    if gaps and non_empty_str_list(data.get("approved_tickets")):
        errors.append("approved remaining tickets do not close gaps")

    return mode, covered, len(criteria), covered_keys, questions, errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("journey_map", type=Path)
    args = parser.parse_args()
    try:
        mode, covered, total, covered_keys, questions, errors = validate_map(args.journey_map)
    except (OSError, ValueError) as error:
        print(str(error), file=sys.stderr)
        return 1

    print(f"mode: {mode}")
    print(f"{covered}/{total} criteria covered")
    for key in covered_keys:
        print(f"covered: {key}")
    if questions:
        print(f"pending questions: {len(questions)}")
        for item in questions:
            print(
                f"question: {item['decision']} | "
                f"consequence: {item['consequence']} | "
                f"risk: {item['risk']} | "
                f"maintenance: {item['maintenance']}"
            )
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

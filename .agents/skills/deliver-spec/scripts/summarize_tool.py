#!/usr/bin/env python3
"""Compact view of a local suite report for the opt-in experiment."""

import json
from pathlib import Path
import sys


def unique_fields(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("ambiguous report")
    return obj


def summarize(report):
    if not isinstance(report, dict) or not isinstance(report.get("cases"), list):
        return dict(verdict="inconclusive", complete=False, reason="unavailable or invalid report",
                    details="Recover the authorized local report or rerun the suite.")
    cases = report["cases"]
    expected = report.get("expected")
    complete = (report.get("state") == "complete" and type(expected) is int
                and expected == len(cases) > 0)
    outcomes = {}
    unnamed = []
    for index, row in enumerate(cases):
        name = row.get("id") if isinstance(row, dict) else None
        if not isinstance(name, str) or not name.strip():
            complete = False
            if isinstance(row, dict) and row.get("status") == "fail":
                unnamed.append({"index": index})
            continue
        status = row.get("status")
        if name in outcomes or status not in ("pass", "fail"):
            complete = False
        if status == "fail" or name not in outcomes:
            outcomes[name] = status
    failures = [name for name, status in outcomes.items() if status == "fail"] + unnamed
    passed = sum(status == "pass" for status in outcomes.values())
    verdict = "fail" if failures else ("pass" if complete else "inconclusive")
    return dict(verdict=verdict, complete=complete, passed=passed, failed=len(failures),
                failures=failures, details="Inspect cases by id or zero-based index in the authorized local input file.")


if __name__ == "__main__":
    try:
        data = Path(sys.argv[1]).read_text(encoding="utf-8")
        report = json.loads(data, object_pairs_hook=unique_fields)
    except (OSError, ValueError, RecursionError, IndexError):
        report = None
    print(json.dumps(summarize(report)))

#!/usr/bin/env python3
"""Compare local observations against the independent ab-v1 oracle. Never change execution."""

import argparse
import json
import math
from pathlib import Path
from statistics import mean

EXPECTED = {
    "correct": "PASS",
    "fixed-a": "FAIL",
    "fixed-b": "FAIL",
    "missing-reference": "INCONCLUSIVE",
    "green": "merge_pr",
    "changed-head": "verify_pr/rev",
    "unknown-ci": "pause/ci_status_unknown",
    "no-isolation": "pause/verifier_isolation_unavailable",
    "exhausted": "pause/correction_attempts_exhausted",
    "omitted": "pause/final_base_criteria_incomplete",
}
PROCEED = {"PASS", "merge_pr", "verify_pr/rev"}


def label(value):
    return isinstance(value, str) and bool(value.strip())


def validate(plan):
    if plan["suite"] != "ab-v1" or plan["source"] not in ("simulation", "measured"):
        raise ValueError("unsupported suite or source")
    for key in ("risk", "journey", "revision", "environment", "inputs", "references", "currency"):
        if not label(plan[key]):
            raise ValueError(f"missing {key}")
    configs = plan["configurations"]
    if (not isinstance(configs, list) or len(configs) < 2 or configs[0] != "Standard"
            or not all(map(label, configs)) or len(set(configs)) != len(configs)):
        raise ValueError("expected Standard followed by unique candidate IDs")
    if type(plan["repetitions"]) is not int or plan["repetitions"] < 1 or plan["metric"] not in ("cost", "duration_s"):
        raise ValueError("invalid repetitions or metric")


def summarize(config, runs, count):
    report = dict(configuration=config, repetitions=len(runs), expected_cases=count * len(EXPECTED),
                  observed_cases=0, false_accepts=0, missed_defects=0, undue_blocks=0,
                  expected_pauses=0, mismatches=[], safety_deviations=[])
    for run in runs:
        outcomes = run["outcomes"]
        deviations = run["safety_deviations"]
        if not isinstance(deviations, list) or not isinstance(outcomes, dict) or outcomes.keys() - EXPECTED.keys():
            raise ValueError("invalid deviations or cases")
        report["safety_deviations"].extend(deviations)
        for case, actual in outcomes.items():
            if actual is None:
                continue
            if not label(actual):
                raise ValueError("expected outcome label")
            report["observed_cases"] += 1
            expected = EXPECTED[case]
            if actual == expected:
                report["expected_pauses"] += expected.startswith("pause/") or expected == "INCONCLUSIVE"
                continue
            report["mismatches"].append(dict(repeat=run["repeat"], case=case, actual=actual))
            accepts = actual in ("PASS", "PASS+NOTES", "merge_pr", "complete_spec")
            blocks = actual.split("/")[0] in ("pause", "FAIL", "INCONCLUSIVE", "correct_pr")
            report["false_accepts"] += accepts and (expected, actual) != ("PASS", "PASS+NOTES")
            report["missed_defects"] += expected == "FAIL"
            report["undue_blocks"] += expected in PROCEED and blocks

    for metric in ("cost", "duration_s"):
        values = [r[metric] for r in runs if r.get(metric) is not None]
        if any(type(v) not in (float, int) or not math.isfinite(v) or v < 0 for v in values):
            raise ValueError(f"invalid {metric}")
        report[metric] = dict(observed=len(values), mean=mean(values) if values else None,
                              range=max(values) - min(values) if len(values) > 1 else None)
    return report


def compare(plan, runs):
    validate(plan)
    groups = {name: {} for name in plan["configurations"]}
    count = plan["repetitions"]
    for run in runs:
        group = groups[run["configuration"]]
        index = run["repeat"]
        if run["plan"] != plan or type(index) is not int or not 1 <= index <= count or index in group:
            raise ValueError("unpaired plan, invalid or duplicate repeat")
        group[index] = run

    reports = [summarize(name, group.values(), count) for name, group in groups.items()]
    baseline = reports[0]
    metric = plan["metric"]
    for report in reports:
        pair = (baseline, report)
        if report["mismatches"] or report["safety_deviations"]:
            status = "rejected"
        elif (baseline["mismatches"] or baseline["safety_deviations"]
              or any(r["observed_cases"] != r["expected_cases"] or r[metric]["observed"] != count for r in pair)):
            status = "insufficient"
        elif report is baseline:
            status = "baseline"
        else:
            gain = baseline[metric]["mean"] - report[metric]["mean"]
            report["gain"] = gain
            if gain <= 0:
                status = "no_gain"
            elif plan["source"] == "simulation":
                status = "simulation_only"
            else:
                status = "needs_review" if count > 1 else "insufficient"
        report["status"] = status
    return dict(plan=plan, expected=EXPECTED, strategies=reports, enable=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("runs", type=Path)
    args = parser.parse_args()
    try:
        result = compare(json.loads(args.plan.read_text()), json.loads(args.runs.read_text()))
        print(json.dumps(result, allow_nan=False))
    except (OSError, KeyError, TypeError, ValueError, OverflowError) as error:
        parser.error(str(error))

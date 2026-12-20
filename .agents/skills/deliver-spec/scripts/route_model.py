#!/usr/bin/env python3
"""Return a one-call model override for a trusted local harness. Never dispatch."""

import argparse
import hashlib
import json
from pathlib import Path

from compare_strategies import compare, label
from summarize_tool import unique_fields


def select(args):
    if not (args.policy and args.evidence and args.approved_model_sha256):
        return {}, "disabled"
    adapter = json.loads(args.adapter.read_bytes(), object_pairs_hook=unique_fields)
    if adapter.get("supports_model_override") is not True:
        return {}, "unsupported"
    policy = json.loads(args.policy.read_bytes(), object_pairs_hook=unique_fields)
    scope = policy["scope"]
    fields = {"role", "profile", "risk", "revision", "environment", "journey", "inputs",
              "references", "baseline", "candidate", "population"}
    if (set(scope) != fields or not all(map(label, scope.values()))
            or adapter["role"] != scope["role"] or adapter["profile"] != scope["profile"]
            or scope["profile"] != "Standard" or scope["population"] != "live"):
        return {}, "invalid_scope"
    candidate = scope["candidate"]
    authorized = policy["authorized"][scope["role"]]
    if (adapter["current"] != scope["baseline"] or candidate == scope["baseline"]
            or any(not isinstance(models, list) or candidate not in models
                   for models in (authorized, adapter["available"]))):
        return {}, "unavailable_or_unauthorized"

    raw = args.evidence.read_bytes()
    if hashlib.sha256(raw).hexdigest() != args.approved_model_sha256:
        return {}, "unreviewed"
    evidence = json.loads(raw, object_pairs_hook=unique_fields)
    plan, runs = evidence["plan"], evidence["runs"]
    models = {"Standard": scope["baseline"], "model": candidate}
    if (any(plan[key] != scope[key] for key in fields)
            or plan["configurations"] != list(models) or plan["source"] != "measured"):
        return {}, "scope_mismatch"
    for run in runs:
        if run["profile"] != scope["profile"] or run["model"] != models[run["configuration"]]:
            return {}, "configuration_mismatch"
        if run.get("cost") is None:
            return {}, "unknown_cost"
    result = compare(plan, runs)["strategies"][1]
    if result["status"] != "needs_review":
        return {}, result["status"]
    return {"model": candidate}, "reviewed_gain"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("adapter", type=Path)
    parser.add_argument("--policy", type=Path)
    parser.add_argument("--evidence", type=Path)
    parser.add_argument("--approved-model-sha256")
    args = parser.parse_args()
    try:
        override, reason = select(args)
    except (AttributeError, ValueError, OSError, KeyError, TypeError, OverflowError, RecursionError):
        override, reason = {}, "invalid_input"
    print(json.dumps(dict(override=override, reason=reason)))


if __name__ == "__main__":
    main()

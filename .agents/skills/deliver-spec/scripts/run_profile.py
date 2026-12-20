#!/usr/bin/env python3
"""Run a local suite presentation profile alongside the unchanged queue decision."""

import argparse
import hashlib
import json
from pathlib import Path

from compare_strategies import compare
from plan_next_action import plan_next_action, simulate_profile, validate_snapshot
from summarize_tool import summarize, unique_fields


def read(path):
    return json.loads(path.read_bytes(), object_pairs_hook=unique_fields)


def select(args, snapshot, decision):
    risk = simulate_profile(snapshot, decision["ticket"])
    record = dict(spec=snapshot["spec"], ticket=decision["ticket"], head=decision["head"],
                  attempts_used=decision["attempts_used"], requested="Light" if args.light else "Standard",
                  effective="Standard", risk=risk["reasons"], reason="disabled",
                  additional_checks=risk["optional_steps"] if risk["recommendation"] == "Rigorous" else [])
    if not args.light:
        return record
    if risk["recommendation"] != "Light":
        record.update(reason="risk")
        return record
    record.update(reason="insufficient_evidence")
    if not args.evidence:
        return record
    try:
        raw = args.evidence.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        record.update(evidence_sha256=digest)
        if digest != args.approved_compact_sha256:
            record.update(reason="unreviewed_evidence")
            return record
        evidence = json.loads(raw, object_pairs_hook=unique_fields)
        plan = evidence["plan"]
        ticket = next(t for t in snapshot["tickets"] if t["id"] == decision["ticket"])
        scope = ticket.get("profile_scope")
        fields = {"environment", "inputs", "references", "journey", "population"}
        if (not isinstance(scope, dict) or set(scope) != fields or scope["population"] != "live"
                or any(plan[k] != scope[k] for k in fields)
                or plan["revision"] != decision["head"] or plan["risk"] != "reversible_docs"):
            record.update(reason="scope_mismatch")
            return record
        comparison = compare(plan, evidence["runs"])
        compact = next(r for r in comparison["strategies"] if r["configuration"] == "compact")
        record.update(scope=scope, metric=plan["metric"], repetitions=plan["repetitions"],
                      gain=compact.get("gain"), reason=compact["status"])
        if compact["status"] == "needs_review":
            record.update(effective="Light", reason="reviewed_compact_gain")
    except (ValueError, OSError, KeyError, TypeError, OverflowError, RecursionError, StopIteration):
        record.update(reason="invalid_evidence")
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("suite", type=Path)
    parser.add_argument("history", type=Path)
    parser.add_argument("--light", action="store_true")
    parser.add_argument("--evidence", type=Path)
    parser.add_argument("--approved-compact-sha256")
    args = parser.parse_args()
    try:
        snapshot = read(args.snapshot)
        errors = validate_snapshot(snapshot)
        if errors:
            parser.error("; ".join(errors))
        decision = plan_next_action(snapshot)
        suite = read(args.suite)
        profile = select(args, snapshot, decision)
        output = summarize(suite) if profile["effective"] == "Light" else suite
        result = json.dumps(dict(decision=decision, profile=profile, output=output), allow_nan=False)
        with args.history.open("a", encoding="utf-8") as log:
            log.write(json.dumps(profile) + "\n")
        print(result)
    except (ValueError, OSError, KeyError, TypeError, OverflowError, RecursionError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()

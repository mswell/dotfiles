#!/usr/bin/env python3
"""Project a previously approved local preparation snapshot, or require rediscovery."""

import hashlib
import json
from pathlib import Path
import sys


def populated(row, keys):
    return (isinstance(row, dict) and row.keys() == keys
            and all(isinstance(v, str) and v.strip() for v in row.values()))


def project(cache, current):
    if not isinstance(cache, dict) or not isinstance(current, dict):
        return {}
    validity = cache.get("validity")
    if not populated(validity, {"revision", "environment", "scope"}) or validity != current.get("validity"):
        return {}
    facts = cache.get("facts")
    if not isinstance(facts, dict) or not facts or not facts.keys() <= {"setup", "interface", "command"}:
        return {}
    if not all(populated(row, {"source", "value"}) for row in facts.values()):
        return {}
    summary = dict(validity=validity, facts=facts)
    digest = hashlib.sha256(json.dumps(summary, sort_keys=True).encode()).hexdigest()
    return summary if digest == current.get("approved") else {}


if __name__ == "__main__":
    try:
        result = project(*(json.loads(Path(path).read_text(encoding="utf-8")) for path in sys.argv[1:3]))
    except (OSError, ValueError, RecursionError, TypeError):
        result = {}
    print(json.dumps(result))

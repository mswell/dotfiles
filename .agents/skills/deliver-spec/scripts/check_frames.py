"""Compare the scoped design inventory with browser evidence by stable frame ID."""

import argparse
import json
from pathlib import Path
import sys


def index(path, kind, errors):
    rows = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(rows, list) or not rows:
        raise ValueError(f"{kind}: empty or invalid list")
    fields = ("id", "name", "path") if kind == "evidence" else ("id", "name")
    records = {}
    for number, row in enumerate(rows, 1):
        if not isinstance(row, dict) or not all(
            isinstance(row.get(key), str) and row[key].strip() for key in fields
        ):
            raise ValueError(f"{kind}: invalid row {number}, expected {fields}")
        key = row["id"]
        if key in records:
            errors.append(f"duplicate {kind}: {key}")
        records[key] = row
    return records


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("frames", type=Path)
    parser.add_argument("evidence", type=Path)
    args = parser.parse_args()
    errors = []
    try:
        frames = index(args.frames, "frame", errors)
        evidence = index(args.evidence, "evidence", errors)
        for key in sorted(frames.keys() - evidence.keys()):
            errors.append(f"missing: {key}")
        for key in sorted(evidence.keys() - frames.keys()):
            errors.append(f"unexpected: {key}")
        files = {}
        for key, row in evidence.items():
            if key in frames and frames[key]["name"] != row["name"]:
                errors.append(f"name mismatch: {key}")
            capture = (args.evidence.parent / row["path"]).resolve()
            if not capture.is_file() or not capture.stat().st_size:
                errors.append(f"unavailable: {key} ({row['path']})")
            elif capture in files:
                print(f"review shared capture: {files[capture]}, {key}")
            else:
                files[capture] = key
    except (OSError, ValueError, RuntimeError) as error:
        errors.append(str(error))
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1
    print(f"{len(evidence)}/{len(frames)} frames mapped to nonempty files")
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Offline synthetic consumer fixture for A/B report selection and download."""

import argparse
import json
from pathlib import Path
import sys


REPORTS = {
    "A": b"report-version:A;payload:alpha1\n",
    "B": b"report-version:B;payload:bravo2\n",
}
LATEST_VERSION = "B"
DOWNLOAD_FILENAME = "report.txt"
DOWNLOAD_URL = "/downloads/report.txt"


def load_state(state_file: Path) -> dict:
    if not state_file.exists():
        return {"selected": LATEST_VERSION, "latest": LATEST_VERSION}
    data = json.loads(state_file.read_text(encoding="utf-8"))
    selected = data.get("selected", LATEST_VERSION)
    if selected not in REPORTS:
        raise ValueError(f"unsupported persisted version: {selected}")
    return {"selected": selected, "latest": LATEST_VERSION}


def save_state(state_file: Path, selected: str) -> dict:
    state = {"selected": selected, "latest": LATEST_VERSION}
    state_file.parent.mkdir(parents=True, exist_ok=True)
    state_file.write_text(json.dumps(state), encoding="utf-8")
    return state


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-file", required=True, type=Path)
    parser.add_argument("--variant", choices=("correct", "swapped"), default="correct")
    subparsers = parser.add_subparsers(dest="command", required=True)

    select_cmd = subparsers.add_parser("select")
    select_cmd.add_argument("version", choices=tuple(REPORTS.keys()))

    subparsers.add_parser("status")

    download_cmd = subparsers.add_parser("download")
    download_cmd.add_argument("--output", required=True, type=Path)

    args = parser.parse_args(argv)

    if args.command == "select":
        state = save_state(args.state_file, args.version)
        print(json.dumps(state))
        return 0

    if args.command == "status":
        state = load_state(args.state_file)
        print(json.dumps(state))
        return 0

    if args.command == "download":
        state = load_state(args.state_file)
        selected = state["selected"]
        served_version = LATEST_VERSION if args.variant == "swapped" else selected
        payload = REPORTS[served_version]
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_bytes(payload)
        response = {
            "status": 200,
            "filename": DOWNLOAD_FILENAME,
            "url": DOWNLOAD_URL,
            "size": len(payload),
            "selected": selected,
            "latest": LATEST_VERSION,
        }
        print(json.dumps(response))
        return 0

    return 2


if __name__ == "__main__":
    sys.exit(main())

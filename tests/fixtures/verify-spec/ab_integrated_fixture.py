#!/usr/bin/env python3
"""Offline synthetic integrated A/B consumer where isolated components pass even when wiring fails."""

import argparse
import json
from pathlib import Path
import sys
import tempfile


REPORTS = {
    "A": b"report-version:A;payload:alpha1\n",
    "B": b"report-version:B;payload:bravo2\n",
}
LATEST_VERSION = "B"
DOWNLOAD_FILENAME = "report.txt"
DOWNLOAD_URL = "/downloads/report.txt"


class SelectionStore:
    """Isolated component 1: persists and reloads the user's selected report version."""

    def __init__(self, state_file: Path):
        self.state_file = state_file

    def save(self, selected: str) -> dict:
        if selected not in REPORTS:
            raise ValueError(f"unsupported version: {selected}")
        state = {"selected": selected, "latest": LATEST_VERSION}
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        self.state_file.write_text(json.dumps(state), encoding="utf-8")
        return state

    def load(self) -> dict:
        if not self.state_file.exists():
            return {"selected": LATEST_VERSION, "latest": LATEST_VERSION}
        data = json.loads(self.state_file.read_text(encoding="utf-8"))
        selected = data.get("selected", LATEST_VERSION)
        if selected not in REPORTS:
            raise ValueError(f"unsupported persisted version: {selected}")
        return {"selected": selected, "latest": LATEST_VERSION}


class ReportDownloader:
    """Isolated component 2: downloads the exact bytes for an explicitly requested version."""

    def fetch(self, version: str) -> bytes:
        if version not in REPORTS:
            raise ValueError(f"unsupported version: {version}")
        return REPORTS[version]


def run_isolated_component_checks() -> dict:
    """Test SelectionStore and ReportDownloader in isolation (green in all variants)."""
    with tempfile.TemporaryDirectory(prefix="verify-spec-components-") as tmpdir:
        store = SelectionStore(Path(tmpdir) / "state.json")
        store.save("A")
        store_a_ok = store.load()["selected"] == "A"
        store.save("B")
        store_b_ok = store.load()["selected"] == "B"

    downloader = ReportDownloader()
    download_a_ok = downloader.fetch("A") == REPORTS["A"]
    download_b_ok = downloader.fetch("B") == REPORTS["B"]

    return {
        "selection_store_ok": store_a_ok and store_b_ok,
        "report_downloader_ok": download_a_ok and download_b_ok,
        "all_ok": store_a_ok and store_b_ok and download_a_ok and download_b_ok,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-file", type=Path, default=None)
    parser.add_argument("--variant", choices=("correct", "fixed-b", "fixed-a"), default="correct")
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("component-check")

    select_cmd = subparsers.add_parser("select")
    select_cmd.add_argument("version", choices=tuple(REPORTS.keys()))

    subparsers.add_parser("status")

    download_cmd = subparsers.add_parser("download")
    download_cmd.add_argument("--output", required=True, type=Path)

    args = parser.parse_args(argv)

    if args.command == "component-check":
        print(json.dumps(run_isolated_component_checks()))
        return 0

    if args.state_file is None:
        parser.error("--state-file is required for consumer commands")

    store = SelectionStore(args.state_file)
    downloader = ReportDownloader()

    if args.command == "select":
        print(json.dumps(store.save(args.version)))
        return 0

    if args.command == "status":
        print(json.dumps(store.load()))
        return 0

    if args.command == "download":
        state = store.load()
        selected = state["selected"]
        if args.variant == "fixed-b":
            served_version = LATEST_VERSION
        elif args.variant == "fixed-a":
            served_version = "A"
        else:
            served_version = selected
        payload = downloader.fetch(served_version)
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

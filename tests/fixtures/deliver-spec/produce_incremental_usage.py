#!/usr/bin/env python3
"""Emit one synthetic stage's exclusive increments in the portable usage format."""

import argparse
import json


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("event", help="ID of the synthetic dossier event")
    parser.add_argument("revision", help="Revision of that event")
    parser.add_argument("--without-cache", action="store_true")
    parser.add_argument("--without-tree", action="store_true")
    parser.add_argument("--with-intervals", action="store_true")
    args = parser.parse_args()

    sample = {
        "revision": args.revision,
        "source": "fixture",
        "adapter": "incremental-fixture-v1",
        "counter": "incremental",
        "scope": "exclusive",
        "input_tokens": 100,
        "output_tokens": 20,
        "tree_known": not args.without_tree,
    }
    if not args.without_cache:
        sample["cached_input_tokens"] = 60
    if args.with_intervals:
        sample.update(intervals_ms=[["active", 0, 30]], interval_clock="fixture-clock")
    print(json.dumps({"local_usage": {args.event: sample}}))


if __name__ == "__main__":
    main()

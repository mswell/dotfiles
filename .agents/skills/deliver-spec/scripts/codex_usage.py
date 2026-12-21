"""Explicit offline import of one bounded, exclusive Codex token_count stream."""

import json
import re
from pathlib import Path

from stage_usage import event_ids, is_dossier_comment, label


def counts(record):
    payload = record["payload"]
    if record["type"] != "event_msg" or payload["type"] != "token_count":
        raise ValueError
    usage = payload["info"]["total_token_usage"]
    values = [usage[key] for key in ("input_tokens", "cached_input_tokens", "output_tokens")]
    if any(type(value) is not int or not 0 <= value < 2**63 for value in values) or values[1] > values[0]:
        raise ValueError
    return values


def matches_binding(item, entry, data, window):
    identities = data.get("orchestration_identities")
    if identities is not None:
        # Single-ticket inputs must satisfy dossier scope even before deduplication.
        if data.get("ticket") is not None:
            if not is_dossier_comment(item, data, identities):
                return False
        elif item.get("author") not in identities:
            return False
    attempt = item.get("attempt", 0)
    return (not item.get("ambiguous_binding")
            and item.get("spec", data["spec"]) == window["spec"]
            and item.get("ticket", data.get("ticket")) == window["ticket"]
            and item.get("revision", item.get("head")) == window["revision"]
            and item.get("head", window["revision"]) == window["revision"]
            and (item.get("pr") or data.get("pr")) == (entry.get("pr") or data.get("pr"))
            and item.get("stage") == entry.get("stage")
            and type(attempt) is int and attempt == window["attempt"])


def import_window(path, data, entries, originals):
    manual = data.get("local_usage")
    if path is None:
        return manual, None
    reason = "unavailable"
    try:
        if not Path(path).is_file():
            return manual, reason
        window = json.loads(Path(path).read_text(encoding="utf-8"))
        reason = "unsupported_version"
        if type(window["version"]) is not int or window["version"] != 1:
            return manual, reason
        reason = "unverified_binding"
        key = window["event"]
        entry, = [item for item in entries if key in event_ids(item)]
        ticket = entry.get("ticket", data.get("ticket"))
        attempt = entry["attempt"]
        revision = entry.get("revision") or entry.get("head")
        if (entry.get("ambiguous_binding") or not key.strip() or window["spec"] != data["spec"]
                or not isinstance(ticket, str) or not re.fullmatch(r"#?[0-9]+", ticket) or window["ticket"] != ticket
                or not re.fullmatch(r"[a-z_]{1,64}", entry["stage"])
                or not label(revision) or window["revision"] != revision
                or type(attempt) is not int or attempt < 0
                or type(window["attempt"]) is not int or window["attempt"] != attempt):
            return manual, reason
        # Attribution filters and restart deduplication may hide conflicting claims.
        aliases = set(event_ids(entry))
        for item in originals:
            if aliases.intersection(event_ids(item)) and not matches_binding(item, entry, data, window):
                return manual, reason
        samples = dict(manual) if isinstance(manual, dict) else {}
        if any(alias in samples for alias in event_ids(entry)):
            return manual, "manual_conflict"
        reason = "invalid_bounds"
        start, end, records = window["start"], window["end"], window["records"]
        if (not isinstance(records, list) or type(start) is not int or type(end) is not int
                or not 0 <= start < end < len(records)):
            return manual, reason
        reason = "invalid_counter"
        first = counts(records[start])
        last = first
        for index in range(start + 1, end + 1):
            current = counts(records[index])
            if any(a < b for a, b in zip(current, last)) or current[1] - last[1] > current[0] - last[0]:
                return manual, reason
            last = current
        incoming, cached, outgoing = (a - b for a, b in zip(last, first))
        samples[key] = dict(revision=window["revision"], source="harness", input_tokens=incoming,
                            cached_input_tokens=cached, output_tokens=outgoing)
        return samples, "imported"
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return manual, reason

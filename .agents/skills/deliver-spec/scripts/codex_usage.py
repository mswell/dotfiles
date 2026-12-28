"""Explicit offline import of bounded, exclusive Codex token_count streams."""

import json
import math
import re
from pathlib import Path

from stage_usage import NON_EXECUTION_STAGES, event_ids, is_dossier_comment, label, revisions_disagree


KEY_FIELDS = ("spec", "ticket", "stage", "revision", "attempt")
REPLAY_SCOPE_FIELDS = KEY_FIELDS + ("pr",)


def counts(record):
    payload = record["payload"]
    if record["type"] != "event_msg" or payload["type"] != "token_count":
        raise ValueError
    usage = payload["info"]["total_token_usage"]
    values = [usage[key] for key in ("input_tokens", "cached_input_tokens", "output_tokens")]
    if any(type(value) is not int or not 0 <= value < 2**63 for value in values) or values[1] > values[0]:
        raise ValueError
    return values


def attributable(item, data):
    identities = data.get("orchestration_identities")
    if identities is None:
        return True
    # Single-ticket inputs must satisfy dossier scope even before deduplication.
    if data.get("ticket") is not None:
        return is_dossier_comment(item, data, identities)
    return isinstance(item.get("author"), str) and item["author"] in identities


def matches_binding(item, entry, data, window):
    attempt = item.get("attempt", 0)
    return (attributable(item, data)
            and not item.get("ambiguous_binding")
            and item.get("spec", data["spec"]) == window["spec"]
            and item.get("ticket", data.get("ticket")) == window["ticket"]
            and item.get("revision", item.get("head")) == window["revision"]
            and item.get("head", window["revision"]) == window["revision"]
            and (item.get("pr") or data.get("pr")) == (entry.get("pr") or data.get("pr"))
            and item.get("stage") == entry.get("stage")
            and type(attempt) is int and attempt == window["attempt"])


def originals_match_binding(entry, data, window, originals):
    aliases = set(event_ids(entry))
    return all(matches_binding(item, entry, data, window) for item in originals
               if aliases.intersection(event_ids(item)))


def work_snapshot(item):
    """Compare execution evidence independently of IDs and equivalent revision fields."""
    snapshot = {key: value for key, value in item.items() if key not in ("id", "duplicate_ids")}
    head, revision = snapshot.get("head"), snapshot.get("revision")
    if not revisions_disagree(head, revision):
        snapshot["head"] = head or revision
        snapshot.pop("revision", None)
    return json.dumps(snapshot, sort_keys=True)


def bind(window, key, data, entries, originals, samples):
    """Return the sample measured by one window for event key, or the reason it was not counted."""
    reason = "unverified_binding"
    try:
        entry, = [item for item in entries if key in event_ids(item)]
        ticket = entry.get("ticket", data.get("ticket"))
        attempt = entry.get("attempt", 0)
        revision = entry.get("revision") or entry.get("head")
        if (entry.get("ambiguous_binding") or not key.strip() or window["spec"] != data["spec"]
                or not isinstance(ticket, str) or not re.fullmatch(r"#?[0-9]+", ticket) or window["ticket"] != ticket
                or data.get("ticket") not in (None, ticket)
                or (None not in (data.get("pr"), entry.get("pr")) and entry["pr"] != data["pr"])
                or not re.fullmatch(r"[a-z_]{1,64}", entry["stage"])
                or not label(revision) or window["revision"] != revision
                or type(attempt) is not int or attempt < 0
                or type(window["attempt"]) is not int or window["attempt"] != attempt):
            return None, reason
        # Attribution filters and restart deduplication may hide conflicting claims.
        if not originals_match_binding(entry, data, window, originals):
            return None, reason
        if any(alias in samples for alias in event_ids(entry)):
            return None, "manual_conflict"
        reason = "invalid_bounds"
        start, end, records = window["start"], window["end"], window["records"]
        if (not isinstance(records, list) or type(start) is not int or type(end) is not int
                or not 0 <= start < end < len(records)):
            return None, reason
        reason = "invalid_counter"
        first = counts(records[start])
        last = first
        for index in range(start + 1, end + 1):
            current = counts(records[index])
            if any(a < b for a, b in zip(current, last)) or current[1] - last[1] > current[0] - last[0]:
                return None, reason
            last = current
        incoming, cached, outgoing = (a - b for a, b in zip(last, first))
        return dict(revision=window["revision"], source="harness", adapter="codex",
                    input_tokens=incoming, cached_input_tokens=cached, output_tokens=outgoing), "imported"
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return None, reason


def binding_evidence(window, data, entries, originals):
    is_work = window["stage"] not in NON_EXECUTION_STAGES

    def in_scope(item):
        return (isinstance(item, dict) and item.get("spec", data["spec"]) == window["spec"]
                # Validation leaves rejected reservations with explicitly unknown execution.
                and not (item.get("stage") == "correction_reservation"
                         and item.get("executed", False) is None)
                and item.get("ticket", data.get("ticket")) == window["ticket"]
                and item.get("stage") == window["stage"]
                and type(item.get("attempt", 0)) is int and item.get("attempt", 0) == window["attempt"]
                # PR scope holds with or without the optional author filter.
                and (data.get("pr") is None or item.get("pr") is None or item["pr"] == data["pr"])
                and (window.get("pr") is None or (item.get("pr") or data.get("pr")) == window["pr"]))

    def matches_revision(item):
        return (item.get("revision") or item.get("head")) == window["revision"]

    # An event counts only if every original record behind it belongs to this round.
    candidates = [entry for entry in entries if in_scope(entry) and matches_revision(entry) and all(
        attributable(item, data) for item in originals if set(event_ids(entry)).intersection(event_ids(item)))]
    aliases = set(event_ids(candidates[0])) if len(candidates) == 1 else set()
    # Either revision field on a work source can make it a rival. A contradictory
    # field cannot erase that claim, and bind() still checks the selected source.
    matching = [item for item in originals if in_scope(item) and attributable(item, data)
                and (matches_revision(item) or (is_work and item.get("head") == window["revision"]))]
    rivals = [item for item in matching if aliases.isdisjoint(event_ids(item))]
    # An ID-less copy of the bound work adds no separate claim. Preserve differing records.
    if rivals and is_work:
        bound_snapshots = {work_snapshot(item) for item in matching if aliases.intersection(event_ids(item))}
        rivals = [item for item in rivals if event_ids(item) or work_snapshot(item) not in bound_snapshots]
    return candidates, aliases, rivals


def dossier_replay_rejections(data, entries, originals, reported_pr):
    """Retain rejected work bindings without retaining the original review snapshots."""
    rounds = {}
    for entry in entries:
        stage, revision, attempt = entry["stage"], entry.get("head"), entry.get("attempt", 0)
        if stage in NON_EXECUTION_STAGES or not label(revision) or not event_ids(entry):
            continue
        scope = (data["spec"], data["ticket"], stage, revision, attempt)
        rounds[scope + (None,)] = None
        # Only repeat a PR already present in the checked report.
        pr = entry.get("pr") or reported_pr
        if isinstance(pr, str):
            rounds[scope + (pr,)] = None

    rejections = []
    for scope in rounds:
        round_scope = dict(zip(REPLAY_SCOPE_FIELDS, scope))
        candidates, aliases, rivals = binding_evidence(round_scope, data, entries, originals)
        if len(candidates) > 1 or (aliases and rivals):
            rejections.append(dict(round_scope, status="ambiguous_binding"))
        elif aliases and not originals_match_binding(candidates[0], data, round_scope, originals):
            rejections.append(dict(round_scope, status="unverified_binding"))
    return rejections


def bind_bounds(window, data, entries, originals, samples):
    """Bind stage bounds recorded before their comments to the one matching confirmed event."""
    # Exports sharing a private stream id are one stream; a malformed export taints only its stream.
    streams, flags, malformed, unidentified = {}, {}, [], False
    if not isinstance(window["streams"], list):
        raise TypeError
    for export in window["streams"]:
        export = export if isinstance(export, dict) else {}
        name, records, bounds = export.get("id"), export.get("records"), export.get("bounds")
        bounds = bounds if isinstance(bounds, list) else [bounds]
        if not isinstance(name, str) or not name:
            # Claims in an unidentified export still name their stage.
            malformed.extend(item for item in bounds if isinstance(item, dict))
            unidentified = True
            continue
        stream = streams.setdefault(name, dict(records=None, bounds=[]))
        if not isinstance(records, list) or not isinstance(export.get("bounds"), list):
            flags[name] = "invalid_bounds"
            records = []
        elif stream["records"] is None:
            stream["records"] = records
        else:
            # A re-export must extend the earlier one from the first record.
            shorter, longer = sorted((stream["records"], records), key=len)
            # Compare serialized records so that True and 1.0 never stand in for 1.
            if [json.dumps(item, sort_keys=True) for item in longer[:len(shorter)]] != [
                    json.dumps(item, sort_keys=True) for item in shorter]:
                flags.setdefault(name, "conflicting_streams")
            stream["records"] = longer
        for item in bounds:
            # Each bound is checked against the records of its own export, never a later one.
            if (isinstance(item, dict) and all(field in item for field in KEY_FIELDS + ("start", "end"))
                    and (item.get("pr") is None or isinstance(item["pr"], str))
                    and type(item["start"]) is int and 0 <= item["start"] < len(records)
                    and (item["end"] is None
                         or type(item["end"]) is int and item["start"] < item["end"] < len(records))):
                stream["bounds"].append(dict(item, records=records))
            else:
                flags[name] = "invalid_bounds"
                if isinstance(item, dict):
                    malformed.append(item)

    # An unidentified export may belong to any stream, so no stream can rule out its overlap.
    if unidentified:
        flags = dict.fromkeys(streams, "invalid_bounds")
    def in_scope(item):
        # A report lists only its own spec and, for a single-ticket report, its own ticket.
        return item["spec"] == data["spec"] and data.get("ticket") in (None, item["ticket"])

    groups = {}
    for name, stream in streams.items():
        keyed = [(json.dumps([item[field] for field in KEY_FIELDS]), item) for item in stream["bounds"]]
        # Only a valid closed copy from the same baseline closes an open bound; otherwise it may still be running.
        resolved = {(key, item["start"], item.get("pr")) for key, item in keyed if item["end"] is not None}
        superseded = [item["end"] is None and (key, item["start"], item.get("pr")) in resolved for key, item in keyed]
        spans = [(key, item["start"], math.inf if item["end"] is None else item["end"])
                 for (key, item), skip in zip(keyed, superseded) if not skip]
        for (key, item), skip in zip(keyed, superseded):
            if not in_scope(item) or skip:
                continue
            # Concurrent stages in one stream cannot be separated, whatever their spec.
            end = math.inf if item["end"] is None else item["end"]
            overlap = any(
                other != key and start < end and item["start"] < stop for other, start, stop in spans)
            groups.setdefault(key, []).append((dict(item, stream=name),
                                               flags.get(name) or ("overlapping_bounds" if overlap else None)))
    # A malformed claim that still names its stage keeps that stage unattributed.
    for item in malformed:
        if all(field in item for field in KEY_FIELDS) and in_scope(item):
            groups.setdefault(json.dumps([item[field] for field in KEY_FIELDS]), []).append(
                (dict(item, start=None, end=None, records=[], stream=None), "invalid_bounds"))

    replay_rejections = data.get("codex_replay_rejections")
    if not isinstance(replay_rejections, list):
        replay_rejections = []
    report = []
    for copies in groups.values():
        window = copies[0][0]
        row = {"ticket": window["ticket"] if isinstance(window["ticket"], str)
               and re.fullmatch(r"#?[0-9]+", window["ticket"]) else None,
               "stage": window["stage"] if isinstance(window["stage"], str)
               and re.fullmatch(r"[a-z_]{1,64}", window["stage"]) else None,
               "revision": window["revision"] if label(window["revision"]) else None,
               "attempt": window["attempt"] if type(window["attempt"]) is int else None}
        report.append(row)
        # An open copy left after closures is an unresolved competing claim for the same stage.
        closed = [item for item, _ in copies if item["end"] is not None]
        # The same stage claimed by two streams is a conflict, even with identical counters.
        distinct = {json.dumps([item["stream"], item.get("pr"), item["start"], item["end"],
                                item["records"][item["start"]:item["end"] + 1]
                                if type(item["start"]) is int and type(item["end"]) is int else None],
                               sort_keys=True) for item in closed}

        candidates, aliases, rivals = binding_evidence(window, data, entries, originals)
        replay_scope = {field: window.get(field) for field in REPLAY_SCOPE_FIELDS}
        reconstructed_conflict = dict(replay_scope, status="ambiguous_binding") in replay_rejections
        problems = [problem for _, problem in copies if problem]
        if any(problem != "overlapping_bounds" for problem in problems):
            row["status"] = min(problem for problem in problems if problem != "overlapping_bounds")
        elif not closed:
            row["status"] = "open"
        elif problems:
            row["status"] = "overlapping_bounds"
        elif len(distinct) > 1 or len(closed) < len(copies):
            row["status"] = "conflicting_bounds"
        elif not candidates:
            row["status"] = "pending"
        elif (len(candidates) > 1 or rivals or reconstructed_conflict
              or candidates[0].get("ambiguous_binding") or not aliases):
            row["status"] = "ambiguous_binding"
        elif dict(replay_scope, status="unverified_binding") in replay_rejections:
            row["status"] = "unverified_binding"
        else:
            key = event_ids(candidates[0])[0]
            sample, row["status"] = bind(closed[0], key, data, entries, originals, samples)
            if sample:
                samples[key] = sample
                row["event"] = key
    return samples, {"version": 2, "bounds": report}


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
        samples = dict(manual) if isinstance(manual, dict) else {}
        entries = list(entries)
        if type(window["version"]) is int and window["version"] == 2:
            reason = "invalid_bounds"
            return bind_bounds(window, data, entries, originals, samples)
        if type(window["version"]) is not int or window["version"] != 1:
            return manual, reason
        reason = "unverified_binding"
        sample, reason = bind(window, window["event"], data, entries, originals, samples)
        if not sample:
            return manual, reason
        samples[window["event"]] = sample
        return samples, reason
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return manual, reason

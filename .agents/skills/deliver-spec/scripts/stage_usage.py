"""Project local, per-event measurements without reading or publishing harness logs."""

import json
import re


FIELDS = ("ticket", "attempt", "revision", "model", "source", "input_tokens", "cached_input_tokens",
          "output_tokens", "duration_ms", "total_tokens")
NON_EXECUTION_STAGES = ("pause", "merge_intent", "correction_reservation", "correction_outcome")


def label(value):
    return (isinstance(value, str)
            and not value.lower().startswith(("sk-", "pk-", "sess-", "session-"))
            and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9.-]{0,79}", value))


def public_alias(value):
    return (label(value)
            and not re.search(r"[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}", value, re.I)
            and re.fullmatch(r"[a-zA-Z][a-zA-Z0-9]{0,15}(?:-[a-zA-Z0-9]{1,16}|[.][0-9]{1,4})*", value))


def is_dossier_comment(comment, case, identities):
    if not isinstance(comment.get("author"), str) or comment["author"] not in identities:
        return False
    if comment.get("spec") != case.get("spec"):
        return False
    if comment.get("ticket") != case.get("ticket"):
        return False
    case_pr = case.get("pr")
    comment_pr = comment.get("pr")
    if case_pr is not None and comment_pr is not None and comment_pr != case_pr:
        return False
    return True


def event_ids(entry):
    aliases = entry.get("duplicate_ids")
    events = [entry.get("id")] + (aliases if isinstance(aliases, list) else [])
    return [str(key) for key in events if type(key) in (str, int)]


def conflicting_ids(entries, originals, normalize, expected_pr):
    """IDs of events whose original snapshots disagree, across shared and merged IDs.

    Identical content under different IDs is one event, and reports merge equivalent
    records, so a conflict recorded under any alias must reach every alias regardless of
    input order. Pending reservations can still resume.
    """
    def snapshot(item):
        return json.dumps({key: value for key, value in normalize(item).items() if key not in ("id", "duplicate_ids")},
                          sort_keys=True, default=str)

    originals = [item for item in originals if isinstance(item, dict)]
    links = [{("id", key) for key in event_ids(item)} for item in entries if isinstance(item, dict)]
    links += [{("id", key) for key in event_ids(item)} | {("snapshot", snapshot(item))} for item in originals]
    groups = []
    for tokens in links:
        for group in [group for group in groups if group & tokens]:
            groups.remove(group)
            tokens |= group
        groups.append(tokens)
    snapshots = {snapshot(item): item for item in originals}
    conflicts = {}
    for group in groups:
        claims = [snapshots[value] for kind, value in group if kind == "snapshot"]
        ids = frozenset(value for kind, value in group if kind == "id")
        if any(item.get("conflicting_id") for item in claims) or incompatible_claims(claims, expected_pr):
            conflicts.update(dict.fromkeys(ids, ids))
    return conflicts


def incompatible_claims(claims, expected_pr):
    # Reservation snapshots can evolve in place, but only for the same
    # reservation. A pending reservation cannot share an ID with another stage.
    if all(item.get("stage") == "correction_reservation" for item in claims):
        bindings = {
            json.dumps([item.get(key) for key in ("spec", "ticket", "author")]
                       + [item.get("pr") or expected_pr, item.get("attempt", 0),
                          item.get("revision") or item.get("head")], sort_keys=True)
            for item in claims
        }
        if len(bindings) <= 1:
            claims = [item for item in claims if item.get("executed") is True]
    return len(claims) > 1


def mark_collisions(entries, collisions):
    # Preserve connections across reconstruction without exposing foreign aliases.
    visible = {key for entry in entries for key in event_ids(entry)}
    for entry in entries:
        group = next((collisions[key] for key in event_ids(entry) if key in collisions), None)
        if group is not None:
            entry["conflicting_id"] = True
            entry["ambiguous_binding"] = True
            entry["duplicate_ids"] = sorted((group & visible) - set(event_ids({"id": entry.get("id")})))


def collapse_collisions(entries):
    """Give a conflict one unidentified row, even when several records claim it."""
    footprints = {}
    rows = []
    for entry in entries:
        if not entry.get("conflicting_id"):
            rows.append(entry)
            continue
        ids = frozenset(event_ids(entry))
        if ids not in footprints:
            footprint = dict(duplicate_ids=sorted(ids), conflicting_id=True, ambiguous_binding=True,
                             executed=False)
            footprints[ids] = footprint
            rows.append(footprint)
        if (entry.get("stage") not in NON_EXECUTION_STAGES
                and entry.get("executed") is not False):
            footprints[ids].pop("executed", None)
    return rows


def measurement(entry, samples):
    if (entry.get("conflicting_id")
            or (entry.get("stage") in ("correction_reservation", "correction_outcome")
                and entry.get("ambiguous_binding"))):
        return {}, "ambiguous_binding"
    candidates = [samples[key] for key in event_ids(entry) if isinstance(samples.get(key), dict)]
    revision = entry.get("revision") or entry.get("head")
    reason = "missing"
    matches = [item for item in candidates if item.get("revision") == revision]
    sample = matches[0] if matches else {}
    # Token counts and interval bounds require integers, even when 0 == False or 1 == 1.0.
    if len(matches) > 1 and len({json.dumps(item, sort_keys=True) for item in matches}) > 1:
        sample = {}
        reason = "conflicting_samples"
    elif candidates and (not label(revision) or not matches):
        sample = {}
        reason = "unverified_revision"
    return sample, reason


def stage_usage(entries, samples, ticket=None, codex_status=None):
    samples = samples if isinstance(samples, dict) else {}
    rows = []
    for entry in collapse_collisions(entries):
        revision = entry.get("revision") or entry.get("head")
        stage = entry.get("stage")
        row = {"stage": stage if isinstance(stage, str) and re.fullmatch(r"[a-z_]{1,64}", stage) else None, "unknown": {}}
        sample, reason = measurement(entry, samples)
        if sample.get("counter", "incremental") != "incremental" or sample.get("scope", "exclusive") != "exclusive":
            sample = {}
            reason = "unsupported_accounting"

        def record(field, value, valid, failure="invalid"):
            row[field] = value if valid else None
            if not valid:
                row["unknown"][field] = reason if value is None else failure

        issue = entry.get("ticket", ticket)
        attempt = entry.get("attempt")
        record("ticket", issue, isinstance(issue, str) and re.fullmatch(r"#?[0-9]+", issue))
        record("attempt", attempt, type(attempt) is int and attempt >= 0)
        record("revision", revision, label(revision))
        record("model", sample.get("model"), public_alias(sample.get("model")))
        record("source", sample.get("source"), sample.get("source") in ("harness", "manual", "fixture"))
        for field in ("input_tokens", "cached_input_tokens", "output_tokens", "duration_ms"):
            value = sample.get(field)
            record(field, value, type(value) is int and value >= 0)
        incoming, outgoing = row["input_tokens"], row["output_tokens"]
        cached = row["cached_input_tokens"]
        if cached is not None and incoming is not None and cached > incoming:
            record("cached_input_tokens", cached, False, "exceeds_input")
        row["total_tokens"] = None
        if incoming is not None and outgoing is not None:
            row["total_tokens"] = incoming + outgoing
        else:
            row["unknown"]["total_tokens"] = "incomplete_counts"
        rows.append(row)

    coverage = {key: f"{sum(row[key] is not None for row in rows)}/{len(rows)}" for key in FIELDS}
    report = {"rows": rows, "coverage": coverage}
    if codex_status:
        report["codex_import"] = codex_status
    return report


def usage_lines(report):
    yield "Local stage usage (cache included in input)"
    status = report.get("codex_import")
    if isinstance(status, dict):
        for item in status["bounds"]:
            yield "  Codex bound: " + " ".join(f"{key}={value}" for key, value in item.items())
    elif status:
        yield f"  Codex import: {status}"
    for row in report["rows"]:
        values = []
        for field in FIELDS:
            value = row[field] if row[field] is not None else f"unknown ({row['unknown'][field]})"
            values.append(f"{field}={value}")
        yield f"  {row['stage'] or 'unknown'} " + " ".join(values)
    yield "  Coverage " + " ".join(f"{key}={value}" for key, value in report["coverage"].items())


def union_ms(intervals):
    end = total = 0
    for start, stop in sorted(intervals):
        total += max(0, stop - max(start, end))
        end = max(end, stop)
    return total


def execution_usage(entries, samples, corrections):
    samples = samples if isinstance(samples, dict) else {}
    reservations = sum(entry.get("stage") == "correction_reservation" for entry in entries)
    runs = [entry for entry in collapse_collisions(entries)
            if entry.get("stage") not in NON_EXECUTION_STAGES
            and entry.get("executed") is not False]
    runs.extend(corrections)
    ids = {}
    invalid = set()
    for index, entry in enumerate(runs):
        for key in event_ids(entry):
            previous = ids.setdefault(key, index)
            if previous != index:
                invalid.update((previous, index))

    measurements = [measurement(entry, samples)[0] for entry in runs]
    activities = {"active": [], "tool": [], "ci": []}
    timed = counted = tokens = 0
    for index, sample in enumerate(measurements):
        intervals = sample.get("intervals_ms")
        if index not in invalid and isinstance(intervals, list) and intervals and all(
            isinstance(span, list) and len(span) == 3 and isinstance(span[0], str)
            and span[0] in activities and type(span[1]) is int and type(span[2]) is int
            and 0 <= span[1] <= span[2] for span in intervals
        ):
            timed += 1
            for kind, start, end in intervals:
                activities[kind].append((start, end))

        # Only the outermost inclusive counter contributes for its entire subtree.
        current = index
        seen = set()
        included = False
        while (current is not None and current not in invalid and current not in seen
               and not runs[current].get("conflicting_id")):
            seen.add(current)
            node = measurements[current]
            scope = node.get("scope", "exclusive")
            if scope not in ("inclusive", "exclusive"):
                break
            if current != index and scope == "inclusive":
                included = True
            parent = node.get("parent_id")
            if parent is None:
                incoming, outgoing = sample.get("input_tokens"), sample.get("output_tokens")
                if included:
                    counted += 1
                elif (sample.get("counter", "incremental") == "incremental"
                      and type(incoming) is int and type(outgoing) is int and min(incoming, outgoing) >= 0):
                    counted += 1
                    tokens += incoming + outgoing
                break
            current = ids.get(str(parent)) if type(parent) in (str, int) else None

    spans = [span for group in activities.values() for span in group]
    return {
        "executions": len(runs), "reservations": reservations,
        "total_tokens": tokens if runs and counted == len(runs) else None,
        "token_coverage": f"{counted}/{len(runs)}",
        "interval_coverage": f"{timed}/{len(runs)}",
        "activity_ms": {key: union_ms(group) if group else None for key, group in activities.items()},
        "observed_ms": union_ms(spans) if spans else None,
        "wall_ms": max(stop for _, stop in spans) - min(spans)[0] if spans and timed == len(runs) else None,
    }

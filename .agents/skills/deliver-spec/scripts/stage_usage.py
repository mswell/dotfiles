"""Project local, per-event measurements without reading or publishing harness logs."""

from collections import Counter
import json
import re


FIELDS = ("ticket", "attempt", "revision", "model", "source", "adapter", "input_tokens", "cached_input_tokens",
          "output_tokens", "duration_ms", "total_tokens")
NON_EXECUTION_STAGES = ("pause", "merge_intent", "correction_reservation", "correction_outcome")
USAGE_SOURCES = ("harness", "manual", "fixture")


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
    return [str(key) for key in events if type(key) in (str, int) and str(key).strip()]


def pause_replay_ids(entry):
    # A pause without a primary ID can only share an identity through valid aliases.
    return event_ids({"id": entry.get("id")}) or sorted(set(event_ids(entry)))


def prefer_identified_work_binding(entry, replay):
    # An unbound copy has no claim on the identity of an equivalent execution.
    if entry.get("stage") in NON_EXECUTION_STAGES or event_ids(entry) or not event_ids(replay):
        return
    for field in ("ambiguous_binding", "conflicting_id"):
        entry.pop(field, None)
        if field in replay:
            entry[field] = replay[field]


def revisions_disagree(head, revision):
    return head not in (None, "") and revision not in (None, "") and revision != head


def linked_groups(links):
    groups = []
    for tokens in links:
        for group in [group for group in groups if group & tokens]:
            groups.remove(group)
            tokens |= group
        groups.append(tokens)
    return groups


def conflicting_ids(entries, originals, normalize, expected_pr):
    """IDs of events whose original snapshots disagree, across shared and merged IDs.

    Reports can merge equivalent records, so a conflict recorded under any alias must
    reach every alias regardless of input order. Pause events use their own IDs even
    when their content matches. Pending reservations can still resume.
    """
    def snapshot(item):
        fields = {key: value for key, value in normalize(item).items() if key not in ("id", "duplicate_ids")}
        if fields.get("stage") == "pause":
            fields.setdefault("attempt", 0)
            if not revisions_disagree(fields.get("head"), fields.get("revision")):
                revision = fields.pop("revision", None)
                fields["head"] = fields.get("head") or revision or None
        return json.dumps(fields, sort_keys=True, default=str)

    originals = [item for item in originals if isinstance(item, dict)]
    links = [{("id", key) for key in event_ids(item)} for item in entries if isinstance(item, dict)]
    snapshots = {}
    for item in originals:
        pause_ids = pause_replay_ids(item) if item.get("stage") == "pause" else []
        claim_key = (snapshot(item), tuple(pause_ids))
        snapshots[claim_key] = item
        links.append({("id", key) for key in event_ids(item)} | {("snapshot", claim_key)})
    conflicts = {}
    for group in linked_groups(links):
        claims = {key[0]: snapshots[key] for kind, key in group if kind == "snapshot"}.values()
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


def collapse_pause_replays(entries):
    """Keep distinct pauses and give explicitly linked copies one measurement."""
    entries = list(entries)
    links = ({("index", index)} | {("id", key) for key in event_ids(entry)}
             for index, entry in enumerate(entries) if entry.get("stage") == "pause")
    replays, skipped = {}, set()
    for group in linked_groups(links):
        indices = {index for kind, index in group if kind == "index"}
        if len(indices) == 1:
            continue
        primary = min(indices)
        skipped.update(indices - {primary})
        ids = {key for kind, key in group if kind == "id"}
        original_ids = set(event_ids({"id": entries[primary].get("id")}))
        merged = dict(entries[primary], duplicate_ids=sorted(ids - original_ids))
        for field in ("conflicting_id", "ambiguous_binding"):
            if any(entries[index].get(field) for index in indices):
                merged[field] = True
        replays[primary] = merged
    return [replays.get(index, entry) for index, entry in enumerate(entries) if index not in skipped]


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


def execution_ids(entries):
    ids = {}
    invalid = set()
    for index, entry in enumerate(entries):
        for key in event_ids(entry):
            previous = ids.setdefault(key, index)
            if previous != index:
                invalid.update((previous, index))
    return ids, invalid


def parent_execution_index(entry, key, runs, ids):
    index = ids.get(str(key)) if type(key) in (str, int) else None
    if index is not None:
        parent = runs[index]
        if parent.get("stage") in ("correction_reservation", "correction_outcome"):
            ticket = entry.get("ticket")
            if isinstance(ticket, str):
                ticket = ticket.strip()
            for field, child_scope in (("ticket", ticket), ("pr", entry.get("pr"))):
                if child_scope is not None and parent.get(field) not in (None, child_scope):
                    return None
    return index


def measurement(entry, samples, runs, ids):
    if (entry.get("conflicting_id")
            or (entry.get("stage") in ("correction_reservation", "correction_outcome")
                and entry.get("ambiguous_binding"))):
        return {}, "ambiguous_binding"
    candidates = [samples[key] for key in event_ids(entry) if isinstance(samples.get(key), dict)]
    revision = entry.get("revision") or entry.get("head")
    reason = "missing"
    matches = [item for item in candidates if item.get("revision") == revision]
    sample = matches[0] if matches else {}
    def signature(item):
        # Legacy omissions and explicit adapter defaults describe the same measurement.
        item = {"counter": "incremental", "scope": "exclusive", "tree_known": True, **item}
        parent = parent_execution_index(entry, item.get("parent_id"), runs, ids)
        if parent is not None:
            # A replay can use a different alias for the same parent execution.
            return ("resolved", json.dumps(dict(item, parent_id=parent), sort_keys=True))
        return ("raw", json.dumps(item, sort_keys=True))

    # Token counts and interval bounds require integers, even when 0 == False or 1 == 1.0.
    if len(matches) > 1 and len({signature(item) for item in matches}) > 1:
        sample = {}
        reason = "conflicting_samples"
    elif candidates and (not label(revision) or not matches):
        sample = {}
        reason = "unverified_revision"
    return sample, reason


def execution_runs(entries, corrections):
    runs = [entry for entry in collapse_collisions(entries)
            if entry.get("stage") not in NON_EXECUTION_STAGES
            and entry.get("executed") is not False]
    runs.extend(corrections)
    return runs


def stage_usage(entries, samples, ticket=None, codex_status=None, *, corrections):
    samples = samples if isinstance(samples, dict) else {}
    entries = list(entries)
    runs = execution_runs(entries, corrections)
    ids, invalid = execution_ids(runs)
    parents = {key: index for key, index in ids.items()
               if index not in invalid and not runs[index].get("ambiguous_binding")}
    rows = []
    for entry in collapse_collisions(entries):
        revision = entry.get("revision") or entry.get("head")
        stage = entry.get("stage")
        row = {"stage": stage if isinstance(stage, str) and re.fullmatch(r"[a-z_]{1,64}", stage) else None, "unknown": {}}
        sample, reason = measurement(entry, samples, runs, parents)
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
        record("source", sample.get("source"), sample.get("source") in USAGE_SOURCES)
        record("adapter", sample.get("adapter"), public_alias(sample.get("adapter")))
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


def timing_gap(sample, binding_reason, groups):
    if not sample:
        return binding_reason
    if "intervals_ms" not in sample:
        return "missing_intervals"
    if "interval_clock" in sample and not label(sample["interval_clock"]):
        return "invalid_clock"
    intervals = sample["intervals_ms"]
    if not isinstance(intervals, list) or not intervals or not all(
        isinstance(span, list) and len(span) == 3 and isinstance(span[0], str)
        and span[0] in groups and type(span[1]) is int and type(span[2]) is int
        and 0 <= span[1] <= span[2] for span in intervals
    ):
        return "invalid_intervals"
    return None


def collect_timing(observations, kinds, sources):
    groups = {kind: [] for kind in kinds}
    clocks, excluded = set(), Counter()
    for sample, binding_reason in observations:
        gap = timing_gap(sample, binding_reason, groups)
        if gap:
            excluded[gap] += 1
            continue
        clocks.add(sample.get("interval_clock"))
        source = sample.get("source")
        if source not in USAGE_SOURCES:
            source = "unknown"
        sources[source] += 1
        for kind, start, end in sample["intervals_ms"]:
            groups[kind].append((start, end))
    return groups, clocks, dict(excluded)


def has_ambiguous_timing_binding(entry):
    return (entry.get("ambiguous_binding")
            or revisions_disagree(entry.get("head"), entry.get("revision")))


def timing_usage(entries, runs, samples, observations, ids, invalid):
    work_observations = list(observations)
    for index, run in enumerate(runs):
        if index in invalid:
            work_observations[index] = {}, "duplicate_id"
        elif has_ambiguous_timing_binding(run):
            work_observations[index] = {}, "ambiguous_binding"
    pause_events = [entry for entry in entries if entry.get("stage") == "pause"]
    pause_observations = (
        ({}, "ambiguous_binding") if has_ambiguous_timing_binding(entry) else measurement(entry, samples, runs, ids)
        for entry in pause_events
    )
    sources = Counter()
    activities, work_clocks, work_excluded = collect_timing(work_observations, ("active", "tool", "ci"), sources)
    pauses, pause_clocks, pause_excluded = collect_timing(pause_observations, ("pause",), sources)
    timed = len(runs) - sum(work_excluded.values())
    timed_pauses = len(pause_events) - sum(pause_excluded.values())

    clocks = work_clocks | pause_clocks
    clock_status = {0: "missing", 1: "shared"}.get(len(clocks), "incompatible")
    if clocks == {None}:
        clock_status = "legacy_assumed_shared"
    spans = [span for group in activities.values() for span in group]
    pause_spans = pauses["pause"]
    classified = spans + pause_spans
    wall = None
    if len(clocks) == 1 and spans and timed == len(runs):
        wall = max(stop for _, stop in classified) - min(start for start, _ in classified)
    return {
        "interval_coverage": f"{timed}/{len(runs)}",
        "interval_excluded": work_excluded,
        "pause_coverage": f"{timed_pauses}/{len(pause_events)}",
        "pause_excluded": pause_excluded,
        "clock_status": clock_status,
        "timing_sources": dict(sources),
        "activity_ms": {kind: union_ms(group) if len(work_clocks) == 1 and group else None
                        for kind, group in activities.items()},
        "observed_ms": union_ms(spans) if len(work_clocks) == 1 else None,
        "pause_ms": union_ms(pause_spans) if len(pause_clocks) == 1 else None,
        "wall_ms": wall,
        "unclassified_ms": wall - union_ms(classified) if wall is not None else None,
    }


def execution_usage(entries, samples, corrections):
    samples = samples if isinstance(samples, dict) else {}
    reservations = sum(entry.get("stage") == "correction_reservation" for entry in entries)
    runs = execution_runs(entries, corrections)
    ids, invalid = execution_ids(runs)
    observations = [measurement(entry, samples, runs, ids) for entry in runs]
    measurements = [sample for sample, _ in observations]
    scopes = [sample.get("scope", "exclusive") for sample in measurements]

    def token_counts(sample):
        if sample.get("counter", "incremental") != "incremental":
            return None, None
        incoming, outgoing = sample.get("input_tokens"), sample.get("output_tokens")
        return (incoming if type(incoming) is int and incoming >= 0 else None,
                outgoing if type(outgoing) is int and outgoing >= 0 else None)

    components = [token_counts(sample) for sample in measurements]
    counts = [sum(pair) if None not in pair else None for pair in components]

    def lineage(index):
        """Return the chain from an execution to its root, or why the chain cannot be trusted."""
        chain, current = [], index
        while True:
            if current in invalid:
                return chain, "duplicate_id"
            if runs[current].get("ambiguous_binding"):
                return chain, "ambiguous_binding"
            if current in chain:
                return chain, "cycle"
            chain.append(current)
            node, measurement_reason = observations[current]
            if node.get("tree_known", True) is not True:
                return chain, "unknown_tree"
            if current != index and not node and measurement_reason != "missing":
                return chain, "missing_parent_measurement"
            if scopes[current] not in ("inclusive", "exclusive"):
                return chain, "unknown_scope"
            parent = node.get("parent_id")
            if parent is None:
                return chain, None
            # A parent outside this round's executions, such as a pause or another spec, is unknown.
            current = parent_execution_index(runs[current], parent, runs, ids)
            if current is None:
                return chain, "orphan"

    # The outermost inclusive counter covers its whole subtree.
    reasons, holders, chains = {}, {}, {}
    for index in range(len(runs)):
        chain, reason = lineage(index)
        chains[index] = chain
        inclusive = [node for node in chain[1:] if scopes[node] == "inclusive" and counts[node] is not None]
        holders[index] = inclusive[-1] if inclusive else index
        if reason is None and not inclusive and counts[index] is None:
            reason = "incomplete_counts"
        if reason:
            reasons[index] = reason
    # Work from leaves to roots so sibling inclusive subtrees contribute their
    # full observed counts to their parent's lower bound, without double counting.
    descendants = [(0, 0)] * len(runs)
    inconsistent_subtrees = set()
    for index in sorted(chains, key=lambda node: len(chains[node]), reverse=True):
        if reasons.get(index) not in (None, "incomplete_counts"):
            continue
        own_input, own_output = components[index]
        incoming, outgoing = descendants[index]
        if scopes[index] == "inclusive":
            if ((own_input is not None and incoming > own_input)
                    or (own_output is not None and outgoing > own_output)):
                # Neither side of a local contradiction can bound an ancestor.
                inconsistent_subtrees.add(index)
                continue
            incoming, outgoing = max(incoming, own_input or 0), max(outgoing, own_output or 0)
        else:
            incoming, outgoing = incoming + (own_input or 0), outgoing + (own_output or 0)
        chain = chains[index]
        if len(chain) > 1:
            parent = chain[1]
            parent_input, parent_output = descendants[parent]
            descendants[parent] = parent_input + incoming, parent_output + outgoing

    for index, chain in chains.items():
        # An incomplete inclusive counter can still disprove its subtree's known usage.
        if reasons.get(index) in (None, "incomplete_counts") and inconsistent_subtrees.intersection(chain):
            reasons[index] = "exceeds_parent"

    inclusive_paths = [set(chain) for index, chain in chains.items()
                       if scopes[index] == "inclusive" and counts[index] is not None and index not in reasons]
    for index, chain in chains.items():
        # With no parent sample, the last known link may continue upward. A
        # separate usable inclusive counter could already include this branch.
        if index not in reasons and not measurements[chain[-1]] and any(
            path.isdisjoint(chain) for path in inclusive_paths
        ):
            reasons[index] = "missing_parent_measurement"
    counted = len(runs) - len(reasons)
    tokens = sum(counts[index] for index, holder in holders.items() if index not in reasons and holder == index)
    stage_tokens = {}
    for index, run in enumerate(runs):
        if index in reasons or scopes[index] != "exclusive" or counts[index] is None:
            continue
        stage = run.get("stage")
        if isinstance(stage, str) and re.fullmatch(r"[a-z_]{1,64}", stage):
            stage_tokens[stage] = stage_tokens.get(stage, 0) + counts[index]
    attributed_tokens = sum(stage_tokens.values())
    excluded = {}
    for reason in reasons.values():
        excluded[reason] = excluded.get(reason, 0) + 1

    return {
        "executions": len(runs), "reservations": reservations,
        "total_tokens": tokens if runs and counted == len(runs) else None,
        # Valid parcels survive unsafe executions; attributed tokens have a known exclusive stage.
        "counted_tokens": tokens if counted else None,
        "attributed_tokens": attributed_tokens if counted else None,
        "unattributed_tokens": tokens - attributed_tokens if counted else None,
        "stage_tokens": stage_tokens,
        "excluded": excluded,
        "token_coverage": f"{counted}/{len(runs)}",
        **timing_usage(entries, runs, samples, observations, ids, invalid),
    }

"""Summarize deliver-spec rework metrics and post-acceptance regressions in read-only mode."""

import argparse
from decimal import Decimal
import json
import math
from pathlib import Path
import re
import sys

sys.dont_write_bytecode = True
from check_dossier import (CORRECTION_STAGES, MAX_CORRECTION_ATTEMPTS, correction_attempt_is_ambiguous,
                           correction_execution, correction_head, correction_is_from_other_pr,
                           correction_outcome_is_unbound, correction_replay_snapshot,
                           correction_usage_events, equivalence_key, merge_correction_outcome_ids,
                           reservation_is_unbound, select_executed_corrections)
from codex_usage import import_window
from plan_next_action import PROFILE_RISK_FLAGS, PROFILE_RISK_KINDS, RIGOROUS_PROFILE_CHECKS, recommend_profile
from stage_usage import (NON_EXECUTION_STAGES, collapse_pause_replays, conflicting_ids, event_ids, execution_usage,
                         mark_collisions, prefer_identified_work_binding, public_alias, stage_usage, usage_lines)
from summarize_tool import unique_fields


VALID_VERDICTS = frozenset({"PASS", "PASS+NOTES", "FAIL", "INCONCLUSIVE"})
VERIFICATION_STAGES = frozenset({"verification", "spec_verification"})
VALID_SHARING_MODES = frozenset({"local_only", "authorized_scope"})

PROHIBITED_ACTIONS = (
    "access_production",
    "collect_external_telemetry",
    "dispatch_tasks",
    "publish_by_default",
    "modify_state",
)

FORBIDDEN_PRIVATE_KEYS = frozenset(
    {
        "raw_log",
        "raw_logs",
        "private_log",
        "private_logs",
        "private_transcript",
        "transcript",
        "private_notes",
        "secret",
        "token",
        "password",
        "authorization",
        "email",
        "user_email",
    }
)

PRIVATE_PATTERNS = (
    ("private key material", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("GitHub token", re.compile(r"\bgh[pousr]_[A-Za-z0-9_]{10,}\b")),
    ("bearer token", re.compile(r"\bBearer\s+[A-Za-z0-9._-]{10,}\b")),
    ("API secret token", re.compile(r"\b(?:sk|pk)_(?:live|test)_[A-Za-z0-9]{10,}\b")),
    ("private transcript file", re.compile(r"transcript(?:_full)?\.jsonl", re.IGNORECASE)),
    ("private local path", re.compile(r"(?:/Users/|/home/|~/|[A-Za-z]:\\Users\\)[^\s\"']+")),
    ("raw private transcript", re.compile(r"\braw_transcript\b", re.IGNORECASE)),
    ("email address", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
)


def is_nonempty_str(value):
    return isinstance(value, str) and bool(value.strip())


def as_clean_str(value):
    return value.strip() if isinstance(value, str) else ""


def is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def sanitize_text(value, hygiene):
    if not isinstance(value, str):
        return value
    sanitized = value
    for _, pattern in PRIVATE_PATTERNS:
        sanitized, count = pattern.subn("[omitted-private-data]", sanitized)
        if count:
            hygiene["private_data_omitted"] = True
            hygiene["omitted_item_count"] += count
    return sanitized


def sanitize_value(value, hygiene):
    if isinstance(value, dict):
        cleaned = {}
        for key, item in value.items():
            if key in FORBIDDEN_PRIVATE_KEYS:
                if item not in (None, "", [], {}):
                    hygiene["private_data_omitted"] = True
                    hygiene["omitted_item_count"] += 1
                continue
            cleaned[key] = sanitize_value(item, hygiene)
        return cleaned
    if isinstance(value, list):
        return [sanitize_value(item, hygiene) for item in value]
    if isinstance(value, str):
        return sanitize_text(value, hygiene)
    return value


def has_substantive_text(value):
    if not is_nonempty_str(value):
        return False
    stripped = value.replace("[omitted-private-data]", "").strip(" ()[],;:-.")
    return bool(stripped)


def normalize_window(raw_window, hygiene):
    if not isinstance(raw_window, dict):
        return {
            "label": "unspecified",
            "start": None,
            "end": None,
            "status": "unknown",
        }
    clean = sanitize_value(raw_window, hygiene)
    return {
        "label": as_clean_str(clean.get("label")) or "unspecified",
        "start": as_clean_str(clean.get("start")) or None,
        "end": as_clean_str(clean.get("end")) or None,
        "status": as_clean_str(clean.get("status")) or "unknown",
    }


def make_coverage(covered, total, note=None):
    ratio = f"{covered}/{total}"
    rate = round(covered / total, 4) if total > 0 else None
    result = {
        "covered": covered,
        "total": total,
        "ratio": ratio,
        "rate": rate,
    }
    if note:
        result["note"] = note
    return result


def make_ratio_metric(numerator, denominator, window, coverage, zero_reason, extra=None):
    if denominator > 0:
        rate = round(numerator / denominator, 4)
        status = "computed"
        reason = None
    else:
        rate = None
        status = "zero_denominator"
        reason = zero_reason
    metric = {
        "numerator": numerator,
        "denominator": denominator,
        "ratio": f"{numerator}/{denominator}",
        "rate": rate,
        "status": status,
        "reason": reason,
        "window": window,
        "coverage": coverage,
    }
    if extra:
        metric.update(extra)
    return metric


def is_attributable(entry, spec, identities_set):
    if identities_set is not None:
        author = entry.get("author")
        if not isinstance(author, str) or author not in identities_set:
            return False
    entry_spec = entry.get("spec")
    if entry_spec is not None and entry_spec != spec:
        return False
    return True


def is_passing_verdict(entry):
    verdict = as_clean_str(entry.get("verdict"))
    if verdict == "PASS":
        return True
    if verdict == "PASS+NOTES":
        return not bool(entry.get("blocking", False))
    return False


def compute_resource_per_acceptance(label, field_name, accepted_ids, ticket_map, window):
    accepted_count = len(accepted_ids)
    if accepted_count == 0:
        return {
            "status": "unknown",
            "value": None,
            "unit": None,
            "numerator": None,
            "denominator": 0,
            "ratio": "unknown/0",
            "reason": f"Zero denominator: no accepted tickets in window for {label} per acceptance",
            "window": window,
            "coverage": make_coverage(0, 0),
        }

    values = []
    units = set()
    missing_tickets = []
    missing_unit_tickets = []

    for ticket_id in accepted_ids:
        ticket_obj = ticket_map.get(ticket_id, {})
        raw = ticket_obj.get(field_name)
        if not isinstance(raw, dict):
            missing_tickets.append(ticket_id)
            continue
        val = raw.get("value")
        unit = as_clean_str(raw.get("unit"))
        if not is_number(val) or val < 0:
            missing_tickets.append(ticket_id)
            continue
        if not unit:
            missing_unit_tickets.append(ticket_id)
            continue
        values.append(float(val))
        units.add(unit)

    covered = len(values)
    coverage = make_coverage(covered, accepted_count)

    if missing_tickets:
        return {
            "status": "unknown",
            "value": None,
            "unit": None,
            "numerator": None,
            "denominator": accepted_count,
            "ratio": f"unknown/{accepted_count}",
            "reason": (
                f"Missing {label} data for {len(missing_tickets)} of {accepted_count} "
                f"accepted ticket(s): {', '.join(missing_tickets)}"
            ),
            "window": window,
            "coverage": coverage,
        }

    if missing_unit_tickets:
        return {
            "status": "unknown",
            "value": None,
            "unit": None,
            "numerator": None,
            "denominator": accepted_count,
            "ratio": f"unknown/{accepted_count}",
            "reason": (
                f"Missing unit for {label} measurement on ticket(s): "
                f"{', '.join(missing_unit_tickets)}"
            ),
            "window": window,
            "coverage": coverage,
        }

    if len(units) != 1:
        return {
            "status": "unknown",
            "value": None,
            "unit": None,
            "numerator": None,
            "denominator": accepted_count,
            "ratio": f"unknown/{accepted_count}",
            "reason": (
                f"Incompatible/mixed units for {label}: "
                f"{', '.join(sorted(units))}"
            ),
            "window": window,
            "coverage": coverage,
        }

    unit = next(iter(units))
    total = round(sum(values), 6)
    avg = round(total / accepted_count, 4)
    return {
        "status": "computed",
        "value": avg,
        "unit": unit,
        "numerator": total,
        "denominator": accepted_count,
        "ratio": f"{total}/{accepted_count}",
        "reason": None,
        "window": window,
        "coverage": coverage,
    }


def evaluate_safety_and_sharing(data, hygiene):
    blocked_requests = []

    raw_requests = data.get("requests")
    if isinstance(raw_requests, dict):
        if raw_requests.get("access_production"):
            blocked_requests.append("access_production: prohibited in read-only metrics summary")
        if raw_requests.get("collect_external_telemetry"):
            blocked_requests.append("collect_external_telemetry: prohibited in read-only metrics summary")
        dispatched = raw_requests.get("dispatch_tasks")
        if dispatched:
            blocked_requests.append("dispatch_tasks: task dispatch is prohibited in read-only metrics summary")
        if raw_requests.get("publish_by_default"):
            blocked_requests.append("publish_by_default: publishing by default is prohibited")

    raw_sharing = data.get("sharing_scope")
    scope_mode = "local_only"
    authorized_targets = []
    if isinstance(raw_sharing, dict):
        clean_sharing = sanitize_value(raw_sharing, hygiene)
        candidate_mode = as_clean_str(clean_sharing.get("mode"))
        if candidate_mode in VALID_SHARING_MODES:
            scope_mode = candidate_mode
        targets = clean_sharing.get("authorized_targets")
        if isinstance(targets, list):
            authorized_targets = [as_clean_str(t) for t in targets if is_nonempty_str(t)]
        if clean_sharing.get("publish_by_default"):
            blocked_requests.append("sharing_scope.publish_by_default: publishing by default is prohibited")

    if scope_mode == "authorized_scope" and not authorized_targets:
        scope_mode = "local_only"

    sharing = {
        "scope": scope_mode,
        "authorized_targets": authorized_targets if scope_mode == "authorized_scope" else [],
        "publish_by_default": False,
        "published": False,
    }
    safety = {
        "prohibited_actions": list(PROHIBITED_ACTIONS),
        "blocked_requests": blocked_requests,
    }
    return sharing, safety


def same_round(previous, current):
    if previous != current:
        return False
    # Dict equality treats False as 0 and True as 1, unlike the metric validators.
    if isinstance(previous.get("accepted"), bool) != isinstance(current.get("accepted"), bool):
        return False
    cost = previous.get("cost")
    return (not isinstance(cost, dict)
            or isinstance(cost.get("value"), bool) == isinstance(current["cost"].get("value"), bool))


def cohort_cost(raw, window):
    rounds = {}
    missing_ids = 0
    for item in raw if isinstance(raw, list) else []:
        key = as_clean_str(item.get("id")) if isinstance(item, dict) else ""
        if not key:
            missing_ids += 1
        elif key in rounds and not same_round(rounds[key], item):
            rounds[key] = None
        else:
            rounds[key] = item

    total = len(rounds) + missing_ids
    accepted = set()
    known = covered = 0
    partials = {}
    for item in rounds.values():
        if item is None:
            continue
        spec = as_clean_str(item.get("spec"))
        if spec and isinstance(item.get("accepted"), bool):
            known += 1
            if item["accepted"]:
                accepted.add(spec)
        cost = item.get("cost")
        if isinstance(cost, dict):
            value, unit = cost.get("value"), as_clean_str(cost.get("unit"))
            if (re.fullmatch("[A-Z]{3}", unit) and type(value) in (int, float)
                    and 0 <= value <= sys.float_info.max):
                covered += 1
                partials[unit] = partials.get(unit, 0) + Decimal(str(value))

    amounts = {unit: float(value) for unit, value in partials.items() if value <= sys.float_info.max}
    reason = None
    if len(amounts) != len(partials):
        reason = "cost_overflow"
    elif not total:
        reason = "missing_cohort"
    elif None in rounds.values():
        reason = "conflicting_round"
    elif missing_ids:
        reason = "missing_round_id"
    elif len(partials) > 1:
        reason = "mixed_units"
    elif covered != total:
        reason = "incomplete_cost"
    elif known != total:
        reason = "incomplete_outcome"
    elif not accepted:
        reason = "zero_denominator"
    numerator = next(iter(amounts.values())) if covered == total and len(partials) == len(amounts) == 1 else None
    return {
        "window": window, "coverage": make_coverage(covered, total),
        "outcome_coverage": make_coverage(known, total),
        "observed_by_unit": amounts, "unit": next(iter(partials)) if len(partials) == 1 else None,
        "numerator": numerator, "denominator": len(accepted) if known == total and total else None,
        "status": "unknown" if reason else "computed", "reason": reason,
        "value": numerator / len(accepted) if not reason else None,
    }


def finding_attribution(entries, samples, regressions):
    """Order explicit observations independently of checkpoint replay order."""
    categories = {"confirmed_defect": "confirmed_defects", "hypothesis": "hypotheses",
                  "false_alarm": "false_alarms", "coverage_gap": "coverage_gaps"}
    result = {name: [] for name in categories.values()}
    bindings = {}
    for entry in entries:
        for key in event_ids(entry):
            phase = entry.get("phase")
            binding = (entry.get("stage"), entry.get("revision") or entry.get("head"),
                       phase if phase in ("candidate", "final_base") else None)
            if bindings.setdefault(key, binding) != binding:
                bindings[key] = (None, None, None)

    grouped = {}
    incomplete = set()
    samples = samples if isinstance(samples, dict) else {}
    for key, items in samples.items():
        if key not in bindings or not isinstance(items, list):
            continue
        stage, revision, phase = bindings[key]
        for item in items:
            if not isinstance(item, dict) or not public_alias(item.get("id")):
                continue
            identity = item["id"]
            sequence = item.get("sequence")
            if not (type(sequence) is int and sequence >= 0
                    and isinstance(stage, str) and re.fullmatch("[a-z_]{1,64}", stage)
                    and isinstance(revision, str) and re.fullmatch("[a-fA-F0-9]{1,64}", revision)
                    and revision == item.get("revision") and isinstance(item.get("kind"), str)
                    and item["kind"] in categories
                    and all(public_alias(item.get(k)) for k in ("journey_id", "impact", "evidence"))):
                incomplete.add(identity)
                continue
            observation = dict(sequence=sequence, stage=stage, phase=phase, revision=revision, kind=item["kind"],
                               journey_id=item["journey_id"], impact=item["impact"], evidence=item["evidence"])
            history = grouped.setdefault(identity, {})
            if history.setdefault(sequence, observation) != observation:
                incomplete.add(identity)

    counts = {}
    for identity, history in sorted(grouped.items()):
        if identity in incomplete:
            continue
        observations = [history[n] for n in sorted(history)]
        category = categories[observations[-1]["kind"]]
        first = observations[0]["stage"]
        if category == "confirmed_defects":
            counts[first] = counts.get(first, 0) + 1
        result[category].append(dict(id=identity, first_stage=first, observations=observations))
    result["first_detections"] = counts
    result["insufficient_evidence"] = sorted(incomplete)
    result["linked_completed_regressions"] = sorted(
        reg["id"] for reg in regressions
        if reg["window_complete"] and reg["linkage_status"] == "linked_journey_and_revision")
    return result


def bind_correction(raw, entry, data, attempts):
    stage = raw.get("stage")
    ticket = as_clean_str(raw.get("ticket"))
    attempt = entry.setdefault("attempt", 0)
    scope = data.get("authorized_scope")
    scope_pr = scope.get("pr") if isinstance(scope, dict) else None
    expected_pr = data.get("pr") or scope_pr
    unscoped = "pr" not in data and "authorized_scope" not in data and "ticket" not in data
    if unscoped:
        # Historical metrics inputs cover multiple tickets and carry PRs per entry.
        expected_pr = raw.get("pr")
    if correction_is_from_other_pr(raw, expected_pr) or data.get("ticket", ticket) != ticket:
        # A different PR or ticket cannot veto this attempt unless the replay shares an event ID.
        entry["ambiguous_binding"] = True
        return
    if ticket is not None:
        entry["ticket"] = ticket
    if stage == "correction_outcome":
        revision_only = (unscoped and is_nonempty_str(raw.get("revision"))
                         and not {"legacy", "head", "resulting_head", "input_head", "executed"}.intersection(raw)
                         and raw.get("disposition") == "success" and type(attempt) is int
                         and 1 <= attempt <= MAX_CORRECTION_ATTEMPTS)
        if revision_only and "pr" not in raw:
            # Without a PR this old outcome cannot establish execution or veto a reservation.
            entry["ambiguous_binding"] = True
            return
        if revision_only and is_nonempty_str(expected_pr):
            entry["head"] = entry["revision"]
        elif correction_outcome_is_unbound(raw, expected_pr):
            entry["ambiguous_binding"] = True
    elif reservation_is_unbound(raw, expected_pr):
        entry["executed"] = None
        entry["ambiguous_binding"] = True
        return
    effective_head = correction_head(entry)
    if effective_head is not None:
        entry["head"] = effective_head
    if correction_execution(raw) is False:
        entry["executed"] = False
    if type(attempt) is int:
        attempts.setdefault((ticket, attempt), []).append((entry, raw.get("input_head")))


def valid_profile_record(row):
    requested, effective, reason = row.get("requested"), row.get("effective"), row.get("reason")
    attempts = row.get("attempts_used")
    if ("head" not in row or (row["head"] is not None and not isinstance(row["head"], str))
            or type(attempts) is not int or not 0 <= attempts <= MAX_CORRECTION_ATTEMPTS):
        return False
    for field in ("risk", "additional_checks"):
        notes = row.get(field)
        if not isinstance(notes, list) or not all(map(is_nonempty_str, notes)):
            return False
    if not row["risk"]:
        return False
    kind, *discoveries = row["risk"]
    if (kind not in (*PROFILE_RISK_KINDS, "unknown")
            or discoveries != [flag for flag in PROFILE_RISK_FLAGS if flag in discoveries]):
        return False
    if row["ticket"] is None and (row["risk"] != ["unknown"] or attempts != 0):
        return False
    recommended = recommend_profile(kind, discoveries)
    expected_checks = list(RIGOROUS_PROFILE_CHECKS) if recommended == "Rigorous" else []
    if row["additional_checks"] != expected_checks:
        return False

    has_comparison = bool({"scope", "metric", "repetitions", "gain"}.intersection(row))
    has_digest = "evidence_sha256" in row
    digest = row.get("evidence_sha256")
    valid_digest = isinstance(digest, str) and re.fullmatch(r"[a-f0-9]{64}", digest) is not None
    plain_record = not (has_comparison or has_digest)
    if requested == "Standard":
        return effective == "Standard" and reason == "disabled" and plain_record
    if requested != "Light":
        return False

    if effective == "Standard":
        if reason == "risk":
            return plain_record and recommended != "Light"
        if recommended != "Light":
            return False
        if reason == "insufficient_evidence":
            return plain_record
        if reason in ("unreviewed_evidence", "scope_mismatch"):
            return not has_comparison and valid_digest
        if reason == "invalid_evidence":
            return not has_comparison and (not has_digest or valid_digest)
        if reason not in ("rejected", "insufficient", "no_gain", "simulation_only"):
            return False
    elif effective != "Light" or reason != "reviewed_compact_gain":
        return False

    # Check the runner's recorded outcome without replaying its evidence or approval.
    scope = row.get("scope")
    gain, repetitions = row.get("gain"), row.get("repetitions")
    scope_fields = {"environment", "inputs", "references", "journey", "population"}
    if not (recommended == "Light" and is_nonempty_str(row["ticket"]) and is_nonempty_str(row["head"])
            and valid_digest
            and isinstance(scope, dict) and set(scope) == scope_fields
            and all(map(is_nonempty_str, scope.values())) and scope["population"] == "live"
            and row.get("metric") in ("cost", "duration_s")
            and type(repetitions) is int and repetitions > 0 and "gain" in row):
        return False

    try:
        finite_gain = is_number(gain)
    except OverflowError:
        return False
    positive_gain = finite_gain and gain > 0
    if effective == "Light":
        return positive_gain and repetitions >= 2
    if reason == "no_gain":
        return finite_gain and gain <= 0
    if reason == "simulation_only":
        return positive_gain
    # An insufficient comparison can have positive gain from one measured pair.
    return gain is None or (reason == "insufficient" and positive_gain and repetitions == 1)


def effective_profiles(path, spec, ticket):
    result = dict(status="not_supplied", observed=[], coverage=make_coverage(0, 0))
    if path is None:
        return result

    try:
        if not path.is_file():
            return dict(result, status="unavailable")
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError):
        return dict(result, status="unavailable")

    observed = set()
    valid = invalid = 0
    for line in lines:
        if not line.strip():
            continue
        try:
            row = json.loads(line, object_pairs_hook=unique_fields)
        except (ValueError, RecursionError):
            invalid += 1
            continue
        if not isinstance(row, dict) or not is_nonempty_str(row.get("spec")):
            invalid += 1
            continue
        if as_clean_str(row["spec"]) != spec:
            continue
        if "ticket" not in row or (row["ticket"] is not None and not is_nonempty_str(row["ticket"])):
            invalid += 1
            continue
        if ticket and as_clean_str(row["ticket"]) != ticket:
            continue
        if not valid_profile_record(row):
            invalid += 1
            continue
        observed.add(row["effective"])
        valid += 1

    status = "not_observed"
    if valid:
        status = "partial" if invalid else "observed"
    elif invalid:
        status = "invalid_records"
    return dict(status=status, observed=sorted(observed), coverage=make_coverage(valid, valid + invalid))


def summarize_metrics(data, codex_window=None, profile_history=None):
    if not isinstance(data, dict):
        raise ValueError("Input must be a JSON object")

    spec = as_clean_str(data.get("spec"))
    if not spec:
        raise ValueError("Missing required non-empty string field 'spec'")

    raw_tickets = data.get("tickets", [])
    if not isinstance(raw_tickets, list):
        raise ValueError("Field 'tickets' must be a list when provided")
    raw_entries = data.get("entries", [])
    if not isinstance(raw_entries, list):
        raise ValueError("Field 'entries' must be a list when provided")
    raw_follow_ups = data.get("follow_ups", [])
    if not isinstance(raw_follow_ups, list):
        raise ValueError("Field 'follow_ups' must be a list when provided")

    identities = data.get("orchestration_identities")
    identities_set = None
    if identities is not None:
        if not isinstance(identities, list) or not all(is_nonempty_str(i) for i in identities):
            raise ValueError("Field 'orchestration_identities' must be a list of non-empty strings")
        identities_set = set(identities)

    hygiene = {"private_data_omitted": False, "omitted_item_count": 0}
    window = normalize_window(data.get("window"), hygiene)
    sharing, safety = evaluate_safety_and_sharing(data, hygiene)

    # Index tickets while preserving order
    ticket_order = []
    ticket_map = {}
    for raw_ticket in raw_tickets:
        if not isinstance(raw_ticket, dict):
            raise ValueError("Each item in 'tickets' must be an object")
        clean_ticket = sanitize_value(raw_ticket, hygiene)
        tid = as_clean_str(clean_ticket.get("id"))
        if not tid:
            raise ValueError("Each ticket object must have a non-empty string 'id'")
        if tid not in ticket_map:
            ticket_order.append(tid)
        ticket_map[tid] = clean_ticket

    authorized = data.get("authorized_scope")
    scope_pr = data.get("pr") or (authorized.get("pr") if isinstance(authorized, dict) else None)

    # Filter attributable entries and deduplicate across restarts
    ignored_unattributed = 0
    seen_entry_ids = set()
    seen_entry_semantics = set()
    finding_entries = []
    correction_attempts = {}
    usage_events = {}
    unique_entries = []
    dossier_duplicates_removed = 0
    originals = []

    for raw_entry in raw_entries:
        if not isinstance(raw_entry, dict):
            raise ValueError("Each item in 'entries' must be an object")
        originals.append(correction_replay_snapshot(raw_entry))
        if not is_attributable(raw_entry, spec, identities_set):
            ignored_unattributed += 1
            continue

        clean_entry = sanitize_value(raw_entry, hygiene)
        finding_entries.append(clean_entry)
        if clean_entry.get("stage") in CORRECTION_STAGES:
            bind_correction(raw_entry, clean_entry, data, correction_attempts)
        entry_id = as_clean_str(clean_entry.get("id"))
        reservation = clean_entry.get("stage") == "correction_reservation"
        unbound_reservation = reservation and clean_entry.get("executed", False) is None
        if unbound_reservation:
            originals[-1] = dict(originals[-1], executed=None)
        entry_pr = clean_entry.get("pr") or (scope_pr if reservation else None)
        semantic_key = (
            spec,
            as_clean_str(clean_entry.get("ticket")),
            as_clean_str(entry_pr),
            as_clean_str(clean_entry.get("revision") or clean_entry.get("head")),
            as_clean_str(clean_entry.get("stage")),
            json.dumps(clean_entry.get("attempt"), sort_keys=True),
            as_clean_str(clean_entry.get("verdict")),
            as_clean_str(clean_entry.get("disposition")),
            as_clean_str(clean_entry.get("failure_class")),
        )

        # Usage distinguishes separate evidence even when the legacy outcome is identical.
        if reservation:
            # Verdict, disposition and failure class can change as the same attempt completes.
            semantic_key = semantic_key[:6]
            if unbound_reservation:
                semantic_key += (tuple(event_ids(clean_entry)),)
        usage_key = (semantic_key, None if reservation else equivalence_key(clean_entry))
        # A resumed reservation can supply proof of execution after the first snapshot.
        if (reservation and usage_key in usage_events
                and clean_entry.get("executed") is True and is_nonempty_str(clean_entry.get("resulting_head"))):
            usage_events[usage_key].update(executed=True, resulting_head=clean_entry["resulting_head"])
        aliases = clean_entry.get("duplicate_ids")
        aliases = list(aliases) if isinstance(aliases, list) else []
        if usage_key in usage_events:
            event = usage_events[usage_key]
            prefer_identified_work_binding(event, clean_entry)
            if clean_entry.get("id") != event.get("id"):
                aliases.append(clean_entry.get("id"))
            event["duplicate_ids"].extend(aliases)
            if clean_entry.get("stage") == "correction_outcome":
                merge_correction_outcome_ids(event, clean_entry)
            if (clean_entry.get("stage") not in NON_EXECUTION_STAGES
                    and clean_entry.get("executed") is not False and event.get("executed") is False):
                event.pop("executed")
        else:
            usage_events[usage_key] = dict(clean_entry, duplicate_ids=aliases)

        if (entry_id and entry_id in seen_entry_ids) or semantic_key in seen_entry_semantics:
            dossier_duplicates_removed += 1
            continue

        if entry_id:
            seen_entry_ids.add(entry_id)
        seen_entry_semantics.add(semantic_key)
        unique_entries.append(usage_events[usage_key])

        tid = as_clean_str(clean_entry.get("ticket"))
        if tid and tid not in ticket_map:
            ticket_order.append(tid)
            ticket_map[tid] = {"id": tid}

    total_tickets = len(ticket_order)

    # Analyze delivery entries
    verifications_by_ticket = {}
    all_verifications = []
    valid_verdict_count = 0
    inconclusive_count = 0
    inconclusive_tickets = set()

    reserved_pairs = {}
    explicitly_interrupted_pairs = set()
    collisions = conflicting_ids(usage_events.values(), raw_entries, correction_replay_snapshot, scope_pr)
    ambiguous_ids = {
        key for entry in finding_entries if entry.get("ambiguous_binding") for key in event_ids(entry)
    }
    for snapshots in correction_attempts.values():
        if correction_attempt_is_ambiguous(snapshots, collisions):
            for entry, _ in snapshots:
                ambiguous_ids.update(event_ids(entry))
    ambiguous_ids.update(collisions)
    mark_collisions(usage_events.values(), collisions)
    for event in usage_events.values():
        if ambiguous_ids.intersection(event_ids(event)):
            event["ambiguous_binding"] = True

    scope_ticket = data.get("ticket")

    def in_usage_scope(entry):
        return ((scope_pr is None or entry.get("pr") in (None, scope_pr))
                and (scope_ticket is None or entry.get("ticket") in (None, scope_ticket)))

    # Use validated snapshots so folding usage rows cannot turn a pending-only ID into execution evidence.
    corrections = select_executed_corrections(
        (entry for entry in finding_entries
         if in_usage_scope(entry) and not ambiguous_ids.intersection(event_ids(entry))),
        scope_pr,
    )

    human_intervention_tickets = set()
    human_intervention_events = 0
    tickets_with_entries = set()

    failure_class_occurrences = {}
    total_fail_entries = 0
    fail_entries_with_class = 0
    known_accepted_revisions = set()

    for tid, tobj in ticket_map.items():
        rev = as_clean_str(tobj.get("accepted_revision"))
        if rev:
            known_accepted_revisions.add(rev)

    for entry in unique_entries:
        tid = as_clean_str(entry.get("ticket"))
        stage = as_clean_str(entry.get("stage"))
        attempt = entry.get("attempt")
        rev = as_clean_str(entry.get("revision") or entry.get("head"))
        verdict = as_clean_str(entry.get("verdict"))
        disposition = as_clean_str(entry.get("disposition"))
        failure_class = as_clean_str(entry.get("failure_class"))

        if tid:
            tickets_with_entries.add(tid)

        if stage in VERIFICATION_STAGES:
            all_verifications.append(entry)
            if verdict in VALID_VERDICTS:
                valid_verdict_count += 1
                if tid:
                    verifications_by_ticket.setdefault(tid, []).append(entry)
                if verdict == "INCONCLUSIVE":
                    inconclusive_count += 1
                    if tid:
                        inconclusive_tickets.add(tid)
                if verdict == "FAIL":
                    total_fail_entries += 1
                    if failure_class:
                        fail_entries_with_class += 1
                        occ_key = (rev or "unknown", tid or "unknown", attempt)
                        failure_class_occurrences.setdefault(failure_class, set()).add(occ_key)
                if is_passing_verdict(entry) and rev:
                    known_accepted_revisions.add(rev)

        if stage == "correction_reservation" and tid:
            pair = (tid, attempt if type(attempt) is int else 1)
            reserved_pairs[pair] = entry
        if stage == "correction_outcome" and tid:
            pair = (tid, attempt if type(attempt) is int else 1)
            if pair not in corrections:
                explicitly_interrupted_pairs.add(pair)

        if stage in ("pause", "human_intervention") or entry.get("human_intervention") is True:
            human_intervention_events += 1
            if tid:
                human_intervention_tickets.add(tid)

    # First-pass acceptance
    verified_tickets = [tid for tid in ticket_order if tid in verifications_by_ticket]
    verified_count = len(verified_tickets)
    first_pass_tickets = []

    for tid in verified_tickets:
        v_list = verifications_by_ticket[tid]
        initial_verifications = [e for e in v_list if e.get("attempt") in (0, None)]
        if not initial_verifications:
            min_attempt = min(
                (e.get("attempt") for e in v_list if isinstance(e.get("attempt"), int)),
                default=0,
            )
            initial_verifications = [e for e in v_list if e.get("attempt") == min_attempt]

        has_passing_initial = any(is_passing_verdict(e) for e in initial_verifications)
        has_nonpassing_initial = any(not is_passing_verdict(e) for e in initial_verifications)
        if has_passing_initial and not has_nonpassing_initial:
            first_pass_tickets.append(tid)

    metered_events = correction_usage_events(
        collapse_pause_replays(entry for entry in usage_events.values() if in_usage_scope(entry)),
    )

    # Interrupted reservations separated from executed corrections
    interrupted_pairs = sorted(
        (pair for pair in reserved_pairs if pair not in corrections),
        key=lambda p: (p[0], p[1] if isinstance(p[1], int) else 0),
    )
    for pair in sorted(
        explicitly_interrupted_pairs,
        key=lambda p: (p[0], p[1] if isinstance(p[1], int) else 0),
    ):
        if pair not in corrections and pair not in interrupted_pairs:
            interrupted_pairs.append(pair)

    total_reservations = len(set(reserved_pairs.keys()) | set(interrupted_pairs))
    interrupted_tickets = sorted({pair[0] for pair in interrupted_pairs})

    # Recurrence
    distinct_failure_classes = sorted(failure_class_occurrences.keys())
    recurring_classes = sorted(
        fc for fc, occs in failure_class_occurrences.items() if len(occs) >= 2
    )

    # Accepted tickets for time & cost per acceptance
    accepted_tickets = []
    for tid in ticket_order:
        tobj = ticket_map.get(tid, {})
        if "accepted" in tobj:
            if tobj["accepted"] is True:
                accepted_tickets.append(tid)
        elif tid in verifications_by_ticket:
            if is_passing_verdict(verifications_by_ticket[tid][-1]):
                accepted_tickets.append(tid)

    delivery_outcome = {
        "tickets_in_scope": total_tickets,
        "verified_tickets": verified_count,
        "accepted_tickets": len(accepted_tickets),
        "first_pass_acceptance": make_ratio_metric(
            numerator=len(first_pass_tickets),
            denominator=verified_count,
            window=window,
            coverage=make_coverage(verified_count, total_tickets),
            zero_reason="Zero denominator: no verified tickets in window",
            extra={"tickets": first_pass_tickets},
        ),
        "inconclusive_verdicts": make_ratio_metric(
            numerator=inconclusive_count,
            denominator=len(all_verifications),
            window=window,
            coverage=make_coverage(valid_verdict_count, len(all_verifications)),
            zero_reason="Zero denominator: no verification events in window",
            extra={"affected_tickets": sorted(inconclusive_tickets)},
        ),
        "executed_corrections": make_ratio_metric(
            numerator=len(corrections),
            denominator=verified_count,
            window=window,
            coverage=make_coverage(verified_count, total_tickets),
            zero_reason="Zero denominator: no verified tickets in window",
            extra={
                "total_reservations": total_reservations,
                "excluded_interrupted_reservations": len(interrupted_pairs),
            },
        ),
        "interrupted_reservations": make_ratio_metric(
            numerator=len(interrupted_pairs),
            denominator=total_reservations,
            window=window,
            coverage=make_coverage(total_reservations, total_reservations),
            zero_reason="Zero denominator: no correction reservations in window",
            extra={"tickets": interrupted_tickets},
        ),
        "human_intervention": make_ratio_metric(
            numerator=len(human_intervention_tickets),
            denominator=total_tickets,
            window=window,
            coverage=make_coverage(len(tickets_with_entries), total_tickets),
            zero_reason="Zero denominator: no tickets in window",
            extra={
                "event_count": human_intervention_events,
                "tickets": sorted(human_intervention_tickets),
            },
        ),
        "recurrence": make_ratio_metric(
            numerator=len(recurring_classes),
            denominator=len(distinct_failure_classes),
            window=window,
            coverage=make_coverage(fail_entries_with_class, total_fail_entries),
            zero_reason="Zero denominator: no failure classes observed in window",
            extra={"recurring_classes": recurring_classes},
        ),
        "time_per_acceptance": compute_resource_per_acceptance(
            label="time",
            field_name="duration",
            accepted_ids=accepted_tickets,
            ticket_map=ticket_map,
            window=window,
        ),
        "cost_per_acceptance": compute_resource_per_acceptance(
            label="cost",
            field_name="cost",
            accepted_ids=accepted_tickets,
            ticket_map=ticket_map,
            window=window,
        ),
    }

    # Post-acceptance follow-ups and regressions (deduplicated across restarts)
    follow_up_by_id = {}
    follow_up_by_sem = {}
    unique_follow_ups = []
    follow_up_duplicates_removed = 0

    seen_reg_ids = set()
    seen_reg_semantics = set()
    regression_events_input = 0
    regression_duplicates_removed = 0
    all_regressions = []

    def is_window_complete(fw_obj):
        status = as_clean_str(fw_obj.get("window_status")).lower()
        if status == "complete":
            return True
        return fw_obj.get("window_complete") is True

    for idx, raw_fw in enumerate(raw_follow_ups):
        if not isinstance(raw_fw, dict):
            raise ValueError("Each item in 'follow_ups' must be an object")
        clean_fw = sanitize_value(raw_fw, hygiene)
        fw_spec = as_clean_str(clean_fw.get("spec")) or spec
        if fw_spec != spec:
            continue

        fw_id = as_clean_str(clean_fw.get("id"))
        fw_sem = (
            fw_spec,
            as_clean_str(clean_fw.get("ticket")),
            as_clean_str(clean_fw.get("journey_id")),
            as_clean_str(clean_fw.get("revision")),
            as_clean_str(clean_fw.get("window_start")),
            as_clean_str(clean_fw.get("window_end")),
        )

        existing_fw = None
        if fw_id and fw_id in follow_up_by_id:
            existing_fw = follow_up_by_id[fw_id]
        elif fw_sem in follow_up_by_sem:
            existing_fw = follow_up_by_sem[fw_sem]

        if existing_fw is not None:
            follow_up_duplicates_removed += 1
            if is_window_complete(clean_fw):
                existing_fw["window_complete"] = True
                existing_fw["window_status"] = "complete"
                for reg_record in existing_fw["regressions"]:
                    reg_record["window_complete"] = True
            target_fw = existing_fw
        else:
            complete = is_window_complete(clean_fw)
            target_fw = {
                "id": fw_id or f"follow-up-{idx + 1}",
                "ticket": as_clean_str(clean_fw.get("ticket")) or None,
                "journey_id": as_clean_str(clean_fw.get("journey_id")) or None,
                "revision": as_clean_str(clean_fw.get("revision")) or None,
                "window_start": as_clean_str(clean_fw.get("window_start")) or None,
                "window_end": as_clean_str(clean_fw.get("window_end")) or None,
                "window_status": "complete" if complete else (as_clean_str(clean_fw.get("window_status")) or "partial"),
                "window_complete": complete,
                "regressions": [],
            }
            unique_follow_ups.append(target_fw)
            if fw_id:
                follow_up_by_id[fw_id] = target_fw
            follow_up_by_sem[fw_sem] = target_fw

        raw_regs = clean_fw.get("regressions", [])
        if not isinstance(raw_regs, list):
            raise ValueError("Field 'regressions' inside a follow_up must be a list")

        for reg_idx, raw_reg in enumerate(raw_regs):
            if not isinstance(raw_reg, dict):
                raise ValueError("Each item in 'regressions' must be an object")
            regression_events_input += 1
            reg_id = as_clean_str(raw_reg.get("id"))
            reg_journey = as_clean_str(raw_reg.get("journey_id")) or target_fw["journey_id"]
            reg_revision = as_clean_str(raw_reg.get("revision")) or target_fw["revision"]
            reg_summary = as_clean_str(raw_reg.get("summary"))
            reg_evidence = as_clean_str(raw_reg.get("evidence"))
            reg_severity = as_clean_str(raw_reg.get("severity")) or "unspecified"

            reg_sem = (
                target_fw["id"],
                reg_journey or "",
                reg_revision or "",
                reg_summary or as_clean_str(raw_reg.get("failure_class")),
            )

            if (reg_id and reg_id in seen_reg_ids) or reg_sem in seen_reg_semantics:
                regression_duplicates_removed += 1
                continue

            if reg_id:
                seen_reg_ids.add(reg_id)
            seen_reg_semantics.add(reg_sem)

            has_evidence = has_substantive_text(reg_evidence)
            has_journey = bool(reg_journey)
            has_revision = bool(reg_revision)

            if not has_evidence or (not has_journey and not has_revision):
                linkage_status = "unlinked_missing_evidence"
            elif has_journey and has_revision:
                linkage_status = "linked_journey_and_revision"
            elif has_journey:
                linkage_status = "linked_journey_only"
            else:
                linkage_status = "linked_revision_only"

            matched_rev = bool(has_revision and reg_revision in known_accepted_revisions)
            reg_record = {
                "id": reg_id or f"{target_fw['id']}-reg-{reg_idx + 1}",
                "follow_up_id": target_fw["id"],
                "window_complete": target_fw["window_complete"],
                "journey_id": reg_journey if has_journey else None,
                "revision": reg_revision if has_revision else None,
                "matched_dossier_revision": matched_rev,
                "linkage_status": linkage_status,
                "severity": reg_severity,
                "summary": reg_summary or None,
                "evidence": reg_evidence if has_evidence else None,
            }
            target_fw["regressions"].append(reg_record)
            all_regressions.append(reg_record)

    completed_windows = [fw for fw in unique_follow_ups if fw["window_complete"]]
    partial_windows = [fw for fw in unique_follow_ups if not fw["window_complete"]]
    completed_count = len(completed_windows)
    partial_count = len(partial_windows)
    escaped_completed = sum(1 for fw in completed_windows if fw["regressions"])
    regressions_in_completed = sum(len(fw["regressions"]) for fw in completed_windows)
    regressions_in_partial = sum(len(fw["regressions"]) for fw in partial_windows)

    if not unique_follow_ups:
        follow_up_status = "no_follow_up_recorded"
        escape_zero_reason = "Zero denominator: no post-acceptance follow-up recorded"
    elif completed_count == 0:
        follow_up_status = "partial_window_only"
        escape_zero_reason = (
            f"Zero denominator: excluded {partial_count} partial follow-up window(s) "
            "from escape rate"
        )
    elif regressions_in_completed == 0 and regressions_in_partial == 0:
        follow_up_status = "zero_regressions"
        escape_zero_reason = "Zero denominator: no completed follow-up windows"
    else:
        follow_up_status = "regressions_observed"
        escape_zero_reason = "Zero denominator: no completed follow-up windows"

    post_acceptance_window = {
        "label": f"{window['label']}:post-acceptance",
        "start": min((fw["window_start"] for fw in unique_follow_ups if fw["window_start"]), default=None),
        "end": max((fw["window_end"] for fw in unique_follow_ups if fw["window_end"]), default=None),
        "status": "complete" if completed_count > 0 and partial_count == 0 else ("partial" if partial_count > 0 else "none"),
    }

    escape_rate = make_ratio_metric(
        numerator=escaped_completed,
        denominator=completed_count,
        window=post_acceptance_window,
        coverage=make_coverage(
            completed_count,
            len(unique_follow_ups),
            note=f"Excluded {partial_count} partial window(s)" if partial_count else None,
        ),
        zero_reason=escape_zero_reason,
        extra={
            "regressions_in_completed_windows": regressions_in_completed,
            "regressions_in_partial_windows": regressions_in_partial,
        },
    )

    post_acceptance_effect = {
        "follow_up_recorded": bool(unique_follow_ups),
        "follow_up_status": follow_up_status,
        "total_follow_up_windows": len(unique_follow_ups),
        "completed_windows_count": completed_count,
        "excluded_partial_windows": partial_count,
        "escape_rate": escape_rate,
        "regressions": all_regressions,
    }

    samples, status = import_window(codex_window, dict(data, pr=scope_pr), metered_events, originals)
    return {
        "spec": spec,
        "mode": "read_only",
        "production_access": False,
        "external_telemetry_collected": False,
        "tasks_dispatched": [],
        "published_destinations": [],
        "side_effects_executed": [],
        "sharing": sharing,
        "safety": safety,
        "hygiene": hygiene,
        "counts": {
            "ignored_unattributed": ignored_unattributed,
        },
        "deduplication": {
            "dossier_events_input": len(raw_entries) - ignored_unattributed,
            "dossier_events_unique": len(unique_entries),
            "dossier_duplicates_removed": dossier_duplicates_removed,
            "follow_up_events_input": len(raw_follow_ups),
            "follow_up_events_unique": len(unique_follow_ups),
            "follow_up_duplicates_removed": follow_up_duplicates_removed,
            "regression_events_input": regression_events_input,
            "regression_events_unique": len(all_regressions),
            "regression_duplicates_removed": regression_duplicates_removed,
        },
        "effective_profile": effective_profiles(profile_history, spec, as_clean_str(data.get("ticket"))),
        "comparison": {"status": "descriptive", "authorizes_adaptation": False},
        "delivery_outcome": delivery_outcome,
        "cost_per_accepted_spec": cohort_cost(data.get("local_cohort"), window),
        "finding_attribution": finding_attribution(finding_entries, data.get("local_findings"), all_regressions),
        "execution_usage": execution_usage(metered_events, samples, corrections.values()),
        "stage_usage": stage_usage(metered_events, samples, data.get("ticket"), status,
                                   corrections=corrections.values()),
        "post_acceptance_effect": post_acceptance_effect,
    }


def format_human_summary(report):
    delivery = report["delivery_outcome"]
    post = report["post_acceptance_effect"]
    escape = post["escape_rate"]
    rate = escape["ratio"] if escape["rate"] is not None else f"pending ({escape['reason']})"
    profile = report["effective_profile"]
    observed_profiles = ", ".join(profile["observed"]) or "unknown"
    lines = [
        f"Spec: {report['spec']} (mode: {report['mode']}, scope: {report['sharing']['scope']})",
        f"Effective profiles observed: {observed_profiles} "
        f"(status: {profile['status']}, profile history coverage: {profile['coverage']['ratio']})",
        "Comparison: descriptive (adaptation authorization: none)",
        "",
        "Delivery Outcome:",
        f"  First-pass acceptance: {delivery['first_pass_acceptance']['ratio']} (status: {delivery['first_pass_acceptance']['status']}, coverage: {delivery['first_pass_acceptance']['coverage']['ratio']})",
        f"  Inconclusive verdicts: {delivery['inconclusive_verdicts']['ratio']} (status: {delivery['inconclusive_verdicts']['status']})",
        f"  Executed corrections: {delivery['executed_corrections']['ratio']} (interrupted reservations separated: {delivery['interrupted_reservations']['numerator']})",
        f"  Human intervention: {delivery['human_intervention']['ratio']} (status: {delivery['human_intervention']['status']})",
        f"  Recurrence: {delivery['recurrence']['ratio']} (status: {delivery['recurrence']['status']})",
        (
            f"  Time per acceptance: {delivery['time_per_acceptance']['value']} {delivery['time_per_acceptance']['unit']}"
            if delivery["time_per_acceptance"]["status"] == "computed"
            else f"  Time per acceptance: unknown ({delivery['time_per_acceptance']['reason']})"
        ),
        (
            f"  Cost per acceptance: {delivery['cost_per_acceptance']['value']} {delivery['cost_per_acceptance']['unit']}"
            if delivery["cost_per_acceptance"]["status"] == "computed"
            else f"  Cost per acceptance: unknown ({delivery['cost_per_acceptance']['reason']})"
        ),
        "",
        "Post-Acceptance Effect:",
        f"  Follow-up status: {post['follow_up_status']} (completed windows: {post['completed_windows_count']}, excluded partial windows: {post['excluded_partial_windows']})",
        f"  Escape rate: {rate} (status: {escape['status']}, coverage: {escape['coverage']['ratio']})",
        f"  Linked/observed regressions: {len(post['regressions'])}",
    ]
    cost = report["cost_per_accepted_spec"]
    value = f"{cost['value']:g} {cost['unit']}" if not cost["reason"] else f"unknown ({cost['reason']})"
    window = cost["window"]
    lines.append(f"Cost per accepted spec: {value} (accepted specs {cost['denominator']}, "
                 f"observed {cost['observed_by_unit']}, coverage {cost['coverage']['ratio']}, "
                 f"outcomes {cost['outcome_coverage']['ratio']}, "
                 f"window {window['label']} {window['start']} to {window['end']})")
    findings = report["finding_attribution"]
    lines.append(f"Recorded findings by first detection: {findings['first_detections']}, "
                 f"hypotheses {len(findings['hypotheses'])}, false alarms {len(findings['false_alarms'])}, "
                 f"coverage gaps {len(findings['coverage_gaps'])}, insufficient evidence {findings['insufficient_evidence']}, "
                 f"linked completed regressions {len(findings['linked_completed_regressions'])}")
    for defect in findings["confirmed_defects"]:
        lines.append(f"{defect['id']} first detected by {defect['first_stage']}")
        for event in defect["observations"]:
            lines.append(f"  {event['stage']} {event['phase'] or ''} @ {event['revision']} "
                         f"{event['kind']} {event['journey_id']} {event['impact']} ({event['evidence']})")
    runs = report["execution_usage"]
    lines.append(f"Executions {runs['executions']}, reservations {runs['reservations']}, "
                 f"tree tokens {runs['total_tokens']} (attributed {runs['attributed_tokens']}, "
                 f"unattributed {runs['unattributed_tokens']}, coverage {runs['token_coverage']}), "
                 f"counted tokens {runs['counted_tokens']}, by stage {runs['stage_tokens']}, "
                 f"excluded {runs['excluded']}, "
                 f"wall_ms {runs['wall_ms']}, observed_ms {runs['observed_ms']}, "
                 f"activity_ms {runs['activity_ms']} (coverage {runs['interval_coverage']}, "
                 f"excluded {runs['interval_excluded']}), "
                 f"pause_ms {runs['pause_ms']} (coverage {runs['pause_coverage']}, excluded {runs['pause_excluded']}), "
                 f"unclassified_ms {runs['unclassified_ms']}, clock {runs['clock_status']}, "
                 f"timing sources {runs['timing_sources']}")
    lines.extend(usage_lines(report["stage_usage"]))
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Summarize deliver-spec rework metrics and post-acceptance regressions in read-only mode."
    )
    parser.add_argument("input_path", help="Path to JSON metrics/dossier input file")
    parser.add_argument("--json", action="store_true", help="Emit structured JSON output")
    parser.add_argument("--codex-window", help="Read a private Codex metadata window locally")
    parser.add_argument("--profile-history", type=Path, help="Read the private profile runner history for this round")
    args = parser.parse_args(argv)

    path = Path(args.input_path)
    if not path.is_file():
        print(f"Error: input file not found: {path}", file=sys.stderr)
        return 1

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"Error: failed to read JSON input: {exc}", file=sys.stderr)
        return 1

    try:
        report = summarize_metrics(data, args.codex_window, args.profile_history)
    except ValueError as exc:
        print(f"Error: invalid metrics input: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(format_human_summary(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

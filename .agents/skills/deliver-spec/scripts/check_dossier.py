"""Validate deliver-spec dossier authorship, scope preservation, history, and gaps."""

import argparse
import json
from pathlib import Path
import re
import sys

sys.dont_write_bytecode = True
from codex_usage import dossier_replay_rejections, import_window
from plan_next_action import MAX_CORRECTION_ATTEMPTS
from stage_usage import (collapse_pause_replays, conflicting_ids, event_ids, is_dossier_comment, label,
                         mark_collisions, pause_replay_ids, prefer_identified_work_binding, public_alias,
                         revisions_disagree, stage_usage, usage_lines)


VALID_REVIEW_MODALITIES = ("independent_review", "declared_self_review", "unavailable")
VALID_VERDICTS = ("PASS", "PASS+NOTES", "FAIL", "INCONCLUSIVE")
VALID_STAGES = ("delivery_review", "verification", "correction_reservation", "correction_outcome", "pause", "merge_intent")
CORRECTION_STAGES = ("correction_reservation", "correction_outcome")
VALID_HANDOFF_PHASES = ("initial_delivery", "resume", "correction", "verification")

COMMENT_LOCATION_FIELDS = frozenset({
    "ambiguous_binding", "attempt", "author", "base", "blocking_notes", "criteria",
    "disposition", "duplicate_ids", "evidence", "executed", "findings", "gaps",
    "head", "id", "input_head", "input_head_redacted", "legacy", "limits", "pr",
    "resulting_head", "review_modality", "revision", "spec", "stage", "ticket",
    "verdict", "verifier_isolated",
})

FORBIDDEN_PRIVATE_KEYS = frozenset(
    {"raw_log", "raw_logs", "private_log", "private_logs", "private_transcript", "transcript"}
)

PRIVATE_PATTERNS = (
    ("private key material", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("GitHub token", re.compile(r"\bgh[pousr]_[A-Za-z0-9_]{10,}\b")),
    ("bearer token", re.compile(r"\bBearer\s+[A-Za-z0-9._-]{10,}\b")),
    ("API secret token", re.compile(r"\b(?:sk|pk)_(?:live|test)_[A-Za-z0-9]{10,}\b")),
    ("private transcript file", re.compile(r"transcript(?:_full)?\.jsonl", re.IGNORECASE)),
    ("private local agent path", re.compile(r"(?:/Users/|/home/|~/)[^\s]*/\.(?:gemini|claude|codex)/")),
    ("raw private transcript", re.compile(r"\braw_transcript\b", re.IGNORECASE)),
)


def is_nonempty_str(value):
    return isinstance(value, str) and bool(value.strip())


def is_str_list(value, require_nonempty=False):
    if not isinstance(value, list):
        return False
    if require_nonempty and not value:
        return False
    return all(is_nonempty_str(item) for item in value)


def scan_private_content(obj, location, errors, *, location_fields=None):
    # A field allowlist applies only to the current object's diagnostic location.
    nested_fields = None if location_fields is None else ()
    if isinstance(obj, dict):
        for key, value in obj.items():
            if key in FORBIDDEN_PRIVATE_KEYS and value:
                errors.append(f"{location}: forbidden private log/transcript field '{key}'")
            if key in ("contains_private_logs", "includes_private_history") and value is True:
                errors.append(f"{location}: private history/log flag '{key}' must be false")
            field = key if location_fields is None or key in location_fields else "<field>"
            scan_private_content(value, f"{location}.{field}", errors, location_fields=nested_fields)
    elif isinstance(obj, list):
        for index, item in enumerate(obj):
            scan_private_content(item, f"{location}[{index}]", errors, location_fields=nested_fields)
    elif isinstance(obj, str):
        for label, pattern in PRIVATE_PATTERNS:
            if pattern.search(obj):
                errors.append(f"{location}: private/sensitive content detected ({label})")


def validate_authorized_scope(case, errors):
    scope = case.get("authorized_scope")
    if not isinstance(scope, dict):
        errors.append("authorized_scope: expected object")
        return None
    if not is_nonempty_str(scope.get("spec")) or scope.get("spec") != case.get("spec"):
        errors.append("authorized_scope.spec: must match top-level spec")
    if not is_nonempty_str(scope.get("ticket")) or scope.get("ticket") != case.get("ticket"):
        errors.append("authorized_scope.ticket: must match top-level ticket")
    case_pr = case.get("pr")
    scope_pr = scope.get("pr")
    if case_pr is not None and scope_pr is not None and scope_pr != case_pr:
        errors.append("authorized_scope.pr: must match top-level pr when both are set")
    if not is_str_list(scope.get("permitted_actions"), require_nonempty=True):
        errors.append("authorized_scope.permitted_actions: must be a non-empty list of strings")
    if not is_str_list(scope.get("limits")):
        errors.append("authorized_scope.limits: must be a list of strings")
    return scope


def validate_handoffs(case, scope, errors):
    handoffs = case.get("handoffs")
    if not isinstance(handoffs, list):
        errors.append("handoffs: expected list")
        return 0
    if scope is None:
        return 0
    allowed_actions = set(scope.get("permitted_actions", []))
    required_limits = set(scope.get("limits", []))
    expected_pr = scope.get("pr") or case.get("pr")

    for index, handoff in enumerate(handoffs):
        loc = f"handoffs[{index}]"
        if not isinstance(handoff, dict):
            errors.append(f"{loc}: expected object")
            continue
        scan_private_content(handoff, loc, errors)
        phase = handoff.get("phase")
        if phase not in VALID_HANDOFF_PHASES:
            errors.append(f"{loc}.phase: expected one of {VALID_HANDOFF_PHASES}")
        if handoff.get("spec") != scope.get("spec"):
            errors.append(f"{loc}.spec: '{handoff.get('spec')}' outside authorized spec '{scope.get('spec')}'")
        if handoff.get("ticket") != scope.get("ticket"):
            errors.append(f"{loc}.ticket: '{handoff.get('ticket')}' outside authorized ticket '{scope.get('ticket')}'")

        handoff_pr = handoff.get("pr")
        if phase in ("resume", "correction", "verification") and expected_pr is not None:
            if handoff_pr != expected_pr:
                errors.append(f"{loc}.pr: '{handoff_pr}' must match authorized PR '{expected_pr}' for phase '{phase}'")
        elif handoff_pr is not None and expected_pr is not None and handoff_pr != expected_pr:
            errors.append(f"{loc}.pr: '{handoff_pr}' outside authorized PR '{expected_pr}'")

        actions = handoff.get("permitted_actions")
        if not is_str_list(actions, require_nonempty=True):
            errors.append(f"{loc}.permitted_actions: must be a non-empty list of strings")
        else:
            extra_actions = sorted(set(actions) - allowed_actions)
            if extra_actions:
                errors.append(f"{loc}.permitted_actions: unauthorized actions {extra_actions}")

        limits = handoff.get("limits")
        if not is_str_list(limits):
            errors.append(f"{loc}.limits: must be a list of strings")
        else:
            missing_limits = sorted(required_limits - set(limits))
            if missing_limits:
                errors.append(f"{loc}.limits: dropped required authorized limits {missing_limits}")

        if handoff.get("includes_private_history") is not False:
            errors.append(f"{loc}.includes_private_history: must be explicitly false")

        if handoff.get("scope_source") != "user_invocation":
            errors.append(
                f"{loc}.scope_source: expected 'user_invocation', got '{handoff.get('scope_source')}' "
                "(comments cannot grant permissions)"
            )

    return len(handoffs)


def normalize_delivery_review(comment, loc, current_head, errors):
    is_legacy = bool(comment.get("legacy", False))
    gaps = list(comment.get("gaps", [])) if isinstance(comment.get("gaps"), list) else []
    limits = list(comment.get("limits", [])) if isinstance(comment.get("limits"), list) else []
    findings = list(comment.get("findings", [])) if isinstance(comment.get("findings"), list) else []
    criteria = list(comment.get("criteria", [])) if isinstance(comment.get("criteria"), list) else []
    base = comment.get("base")
    head = comment.get("head")
    disposition = comment.get("disposition")
    modality = comment.get("review_modality")

    if is_legacy:
        if not is_nonempty_str(modality):
            modality = "unavailable"
            gaps.append("legacy_missing:review_modality")
        elif modality not in VALID_REVIEW_MODALITIES:
            errors.append(f"{loc}.review_modality: expected one of {VALID_REVIEW_MODALITIES}")
        if not is_nonempty_str(base):
            base = None
            gaps.append("legacy_missing:base")
        if not is_nonempty_str(head):
            head = None
            gaps.append("legacy_missing:head")
        if not is_str_list(criteria, require_nonempty=True):
            criteria = []
            gaps.append("legacy_missing:criteria")
        if not isinstance(comment.get("findings"), list):
            findings = []
            gaps.append("legacy_missing:findings")
        if not is_nonempty_str(disposition):
            disposition = "unavailable"
            gaps.append("legacy_missing:disposition")
        if not isinstance(comment.get("limits"), list):
            limits = []
            gaps.append("legacy_missing:limits")
    else:
        if modality not in VALID_REVIEW_MODALITIES:
            errors.append(f"{loc}.review_modality: expected one of {VALID_REVIEW_MODALITIES}")
        if not is_nonempty_str(base):
            errors.append(f"{loc}.base: required non-empty string")
        if not is_nonempty_str(head):
            errors.append(f"{loc}.head: required non-empty string")
        if not is_str_list(criteria, require_nonempty=True):
            errors.append(f"{loc}.criteria: required non-empty list of strings")
        if not is_str_list(comment.get("findings")):
            errors.append(f"{loc}.findings: required list of strings")
        if not is_nonempty_str(disposition):
            errors.append(f"{loc}.disposition: required non-empty string")
        if not is_str_list(comment.get("gaps")):
            errors.append(f"{loc}.gaps: required list of strings")
        if not is_str_list(comment.get("limits")):
            errors.append(f"{loc}.limits: required list of strings")
        if modality in ("declared_self_review", "unavailable") and not gaps:
            errors.append(
                f"{loc}.gaps: review_modality '{modality}' requires at least one explicit gap explaining "
                "why independent review was unavailable"
            )

    deduped_gaps = list(dict.fromkeys(gaps))
    historical = head != current_head
    return {
        "id": comment.get("id"),
        "stage": "delivery_review",
        "attempt": comment.get("attempt", 0),
        "base": base,
        "head": head,
        "historical": historical,
        "legacy": is_legacy,
        "review_modality": modality,
        "criteria": criteria,
        "findings": findings,
        "disposition": disposition,
        "gaps": deduped_gaps,
        "limits": limits,
        "duplicate_ids": [],
    }


def normalize_verification(comment, loc, current_head, errors):
    is_legacy = bool(comment.get("legacy", False))
    base = comment.get("base")
    head = comment.get("head")
    verdict = comment.get("verdict")
    verifier_isolated = comment.get("verifier_isolated")
    evidence = comment.get("evidence")
    gaps = list(comment.get("gaps", [])) if isinstance(comment.get("gaps"), list) else []
    limits = list(comment.get("limits", [])) if isinstance(comment.get("limits"), list) else []
    criteria = list(comment.get("criteria", [])) if isinstance(comment.get("criteria"), list) else []

    if is_legacy:
        if not is_nonempty_str(base):
            base = None
            gaps.append("legacy_missing:base")
        if not is_nonempty_str(head):
            head = None
            gaps.append("legacy_missing:head")
        if not is_nonempty_str(verdict):
            verdict = "INCONCLUSIVE"
            gaps.append("legacy_missing:verdict")
        elif verdict not in VALID_VERDICTS:
            errors.append(f"{loc}.verdict: expected one of {VALID_VERDICTS}")
        if not isinstance(verifier_isolated, bool):
            verifier_isolated = None
            gaps.append("legacy_missing:verifier_isolated")
        if not is_nonempty_str(evidence):
            evidence = None
            gaps.append("legacy_missing:evidence")
        if not is_str_list(criteria, require_nonempty=True):
            criteria = []
            gaps.append("legacy_missing:criteria")
        if not isinstance(comment.get("limits"), list):
            limits = []
            gaps.append("legacy_missing:limits")
    else:
        if not is_nonempty_str(head):
            errors.append(f"{loc}.head: required non-empty string")
        if verdict not in VALID_VERDICTS:
            errors.append(f"{loc}.verdict: expected one of {VALID_VERDICTS}")
        if not isinstance(verifier_isolated, bool):
            errors.append(f"{loc}.verifier_isolated: required boolean")
        if not is_nonempty_str(evidence) and verdict != "INCONCLUSIVE":
            errors.append(f"{loc}.evidence: required non-empty string")
        if not is_str_list(comment.get("gaps", [])):
            errors.append(f"{loc}.gaps: expected list of strings")
        if not is_str_list(comment.get("limits", [])):
            errors.append(f"{loc}.limits: expected list of strings")

    if verifier_isolated is False and "verifier_not_isolated" not in gaps:
        gaps.append("verifier_not_isolated")

    return {
        "id": comment.get("id"),
        "stage": "verification",
        "attempt": comment.get("attempt", 0),
        "base": base,
        "head": head,
        "historical": head != current_head,
        "legacy": is_legacy,
        "verifier_isolated": verifier_isolated,
        "verdict": verdict,
        "blocking_notes": bool(comment.get("blocking_notes", False)),
        "criteria": criteria,
        "evidence": evidence,
        "gaps": list(dict.fromkeys(gaps)),
        "limits": limits,
        "duplicate_ids": [],
    }


def is_revision_label(value):
    return label(value) and not re.fullmatch(
        r"[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}", value, re.IGNORECASE
    )


def shareable_input_revision(value):
    if not isinstance(value, str):
        return False
    if value.startswith(("refs/heads/", "refs/tags/", "refs/remotes/")):
        return all(re.fullmatch(r"[\w.-]+", part) and not part.startswith(".")
                   and not part.lower().startswith(("sk-", "pk-", "sess-", "session-"))
                   and not re.fullmatch(r"[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}", part, re.I)
                   for part in value.split("/")[2:])
    return public_alias(value) or re.fullmatch(r"[a-fA-F0-9]{1,64}", value)


def correction_head(comment):
    head = comment.get("head")
    if head is not None:
        return head
    revision = comment.get("revision")
    if is_revision_label(revision):
        return revision
    resulting_head = comment.get("resulting_head")
    stage = comment.get("stage")
    completed_reservation = (stage == "correction_reservation" and comment.get("executed") is True
                             and correction_execution(comment) is True)
    if (stage == "correction_outcome" or completed_reservation) and is_revision_label(resulting_head):
        return resulting_head
    return None


def normalize_other_stage(comment, loc, current_head, errors):
    stage = comment.get("stage")
    if stage not in VALID_STAGES:
        errors.append(f"{loc}.stage: expected one of {VALID_STAGES}")
    head = correction_head(comment) if stage in CORRECTION_STAGES else comment.get("head")
    if stage == "pause" and head in (None, "") and is_revision_label(comment.get("revision")):
        head = comment["revision"]
    entry = {
        "id": comment.get("id"),
        "stage": stage,
        "attempt": comment.get("attempt", 0),
        "base": comment.get("base"),
        "head": head,
        "historical": head is not None and head != current_head,
        "legacy": bool(comment.get("legacy", False)),
        "disposition": comment.get("disposition"),
        "evidence": comment.get("evidence"),
        "gaps": list(comment.get("gaps", [])) if isinstance(comment.get("gaps"), list) else [],
        "limits": list(comment.get("limits", [])) if isinstance(comment.get("limits"), list) else [],
        "duplicate_ids": [],
    }
    if stage in CORRECTION_STAGES:
        ticket = comment.get("ticket")
        if isinstance(ticket, str) and re.fullmatch(r"#?[0-9]+", ticket):
            entry["ticket"] = ticket
        if comment.get("disposition") in ("interrupted", "stale", "blocked"):
            entry["executed"] = False
        elif isinstance(comment.get("executed"), bool):
            entry["executed"] = comment["executed"]
        if is_revision_label(comment.get("resulting_head")):
            entry["resulting_head"] = comment["resulting_head"]
        if shareable_input_revision(comment.get("input_head")):
            entry["input_head"] = comment["input_head"]
        elif is_nonempty_str(comment.get("input_head")) or comment.get("input_head_redacted") is True:
            entry["input_head_redacted"] = True
    return entry


def correction_revisions_conflict(comment, head):
    resulting_head = comment.get("resulting_head")
    return (comment.get("revision", head) != head
            or (resulting_head is not None and not is_revision_label(resulting_head)))


def reservation_is_unbound(comment, expected_pr):
    pr = comment.get("pr")
    head = correction_head(comment)
    attempt = comment.get("attempt", 0)
    return (correction_revisions_conflict(comment, head)
            or (expected_pr is not None and not is_nonempty_str(expected_pr))
            or (pr is not None and not is_nonempty_str(pr))
            or (head is not None and not is_revision_label(head))
            or type(attempt) is not int or not 0 <= attempt <= MAX_CORRECTION_ATTEMPTS
            or comment.get("disposition") not in (None, "reserved", "success", "interrupted", "stale", "blocked")
            or ("input_head" in comment and not is_nonempty_str(comment["input_head"]))
            or ("legacy" in comment and type(comment["legacy"]) is not bool)
            or ("executed" in comment and type(comment["executed"]) is not bool))


def correction_replay_snapshot(comment):
    stage = comment.get("stage")
    result_only_reservation = (stage == "correction_reservation" and comment.get("head") is None
                               and "revision" not in comment)
    if stage != "correction_outcome" and not result_only_reservation:
        return comment
    head = correction_head(comment)
    if head is None or correction_revisions_conflict(comment, head):
        return comment
    # An equivalent replay may express the same revision through a different field.
    canonical = dict(comment, head=head)
    canonical.pop("revision", None)
    return canonical


def correction_is_from_other_pr(comment, expected_pr):
    pr = comment.get("pr")
    return expected_pr is not None and is_nonempty_str(pr) and pr != expected_pr


def correction_outcome_is_unbound(comment, expected_pr):
    if comment.get("ambiguous_binding"):
        return True
    pr = comment.get("pr")
    if not is_nonempty_str(pr) or pr != expected_pr:
        return True
    if "legacy" in comment and type(comment["legacy"]) is not bool:
        return True
    legacy = comment.get("legacy") is True
    attempt = comment.get("attempt", 0)
    if type(attempt) is not int or attempt < 0 or (not legacy and not 1 <= attempt <= MAX_CORRECTION_ATTEMPTS):
        return True
    if (not legacy or "disposition" in comment) and comment.get("disposition") not in ("success", "stale", "blocked"):
        return True
    if "input_head" in comment and not is_nonempty_str(comment["input_head"]):
        return True
    if "executed" in comment and type(comment["executed"]) is not bool:
        return True
    head = correction_head(comment)
    if correction_revisions_conflict(comment, head):
        return True
    if "resulting_head" in comment:
        return not is_revision_label(comment["resulting_head"]) or head != comment["resulting_head"]
    if correction_execution(comment) is True:
        return not (legacy and is_revision_label(head))
    return False


def correction_execution(entry):
    if entry.get("disposition") in ("interrupted", "stale", "blocked"):
        return False
    return entry.get("executed", True if entry.get("disposition") == "success" else None)


def correction_attempt_is_ambiguous(snapshots, collisions):
    input_heads = {head for _, head in snapshots if is_nonempty_str(head)}
    # Checked entries already compared the redacted inputs before omitting their values.
    # A newly supplied explicit input cannot be compared with a redaction.
    if input_heads and any(entry.get("input_head_redacted") is True and not is_nonempty_str(head)
                           for entry, head in snapshots):
        return True
    resulting_heads = set()
    execution_facts = set()
    prs = set()
    for entry, _ in snapshots:
        resulting_head = entry.get("resulting_head")
        if any(key in collisions for key in event_ids(entry)):
            return True
        if entry["stage"] == "correction_outcome":
            if entry.get("ambiguous_binding"):
                return True
            if is_nonempty_str(entry.get("pr")):
                prs.add(entry["pr"])
            executed = correction_execution(entry)
            if executed is True and not resulting_head:
                resulting_head = entry.get("head")
            execution_facts.add(executed)
        elif entry.get("executed") is True and resulting_head:
            execution_facts.add(True)
        if is_nonempty_str(resulting_head):
            resulting_heads.add(resulting_head)
    # A pending reservation can resume. Definitive outcomes must agree.
    return (len(prs) > 1 or len(input_heads) > 1 or len(resulting_heads) > 1
            or {True, False}.issubset(execution_facts))


def merge_correction_outcome_ids(entry, replay):
    """Choose a stable primary ID when folding exact outcome snapshots."""
    current = entry.get("id")
    candidate = replay.get("id")
    if type(candidate) in (str, int) and (type(current) not in (str, int) or str(candidate) < str(current)):
        entry["id"] = candidate
        entry["duplicate_ids"] = [alias for alias in entry["duplicate_ids"] if str(alias) != str(candidate)]
        if type(current) in (str, int):
            entry["duplicate_ids"].append(current)


def is_bound_correction_execution(entry):
    return (entry.get("stage") == "correction_outcome"
            and not entry.get("ambiguous_binding")
            and correction_execution(entry) is True
            and is_revision_label(correction_head(entry))
            and is_nonempty_str(entry.get("ticket")))


def fold_correction_aliases(snapshots):
    # Keep the canonical record and all IDs for samples and children.
    primary = min(snapshots, key=lambda entry: (entry.get("legacy") is True, str(entry.get("id"))))
    aliases = {alias for entry in snapshots for alias in event_ids(entry)}
    primary_ids = set(event_ids({"id": primary.get("id")}))
    return dict(primary, duplicate_ids=sorted(aliases - primary_ids))


def correction_usage_events(entries):
    """Coalesce bound outcomes of one execution after attempt and ID validation."""
    events = []
    groups = {}
    for entry in entries:
        if not is_bound_correction_execution(entry):
            events.append(entry)
            continue
        key = (entry["ticket"], entry.get("pr"), entry.get("attempt", 0), correction_head(entry))
        if key not in groups:
            groups[key] = (len(events), [])
            events.append(entry)
        groups[key][1].append(entry)

    for index, snapshots in groups.values():
        if len(snapshots) > 1:
            events[index] = fold_correction_aliases(snapshots)
    return events


def select_executed_corrections(entries, expected_pr):
    """Choose one proven execution per attempt, preferring the outcome to the reservation."""
    groups = {}
    for entry in entries:
        stage = entry.get("stage")
        if (stage not in CORRECTION_STAGES or entry.get("ambiguous_binding") or entry.get("conflicting_id")
                or correction_execution(entry) is not True or not is_nonempty_str(entry.get("ticket"))):
            continue
        if stage == "correction_reservation":
            resulting_head = entry.get("resulting_head")
            if entry.get("executed") is not True or not is_revision_label(resulting_head):
                continue
        pair = (entry["ticket"], entry.get("attempt", 0))
        groups.setdefault(pair, []).append(entry)

    selected = {}
    for pair, snapshots in groups.items():
        outcomes = [entry for entry in snapshots if entry["stage"] == "correction_outcome"]
        candidates = outcomes or snapshots
        # A reservation's start revision and a correction outcome's revision may differ.
        # Only the selected stage supplies parent identifiers.
        bindings = {(entry.get("pr") or expected_pr, correction_head(entry)) for entry in candidates}
        if len(bindings) != 1:
            continue
        if not outcomes and len({equivalence_key(entry) for entry in candidates}) != 1:
            continue
        selected[pair] = fold_correction_aliases(candidates)
    return selected


def equivalence_key(entry):
    return json.dumps(
        {
            "stage": entry.get("stage"),
            # Separate pause comments can document successive interruptions of the same stage.
            "pause_event": pause_replay_ids(entry) if entry.get("stage") == "pause" else None,
            "attempt": entry.get("attempt"),
            "base": entry.get("base"),
            "head": entry.get("head"),
            "legacy": entry.get("legacy"),
            "review_modality": entry.get("review_modality"),
            "verifier_isolated": entry.get("verifier_isolated"),
            "verdict": entry.get("verdict"),
            "blocking_notes": entry.get("blocking_notes"),
            "criteria": entry.get("criteria"),
            "findings": entry.get("findings"),
            "disposition": entry.get("disposition"),
            "correction": [entry.get("executed"), entry.get("resulting_head")]
            if entry.get("stage") in CORRECTION_STAGES else None,
            "correction_input": [entry.get("input_head"), entry.get("input_head_redacted")]
            if entry.get("stage") == "correction_outcome" else None,
            "evidence": entry.get("evidence"),
            "gaps": entry.get("gaps"),
            "limits": entry.get("limits"),
        },
        sort_keys=True,
    )


def evaluate_merge_gate(entries, current_head, verifier_isolation_available):
    if not verifier_isolation_available:
        return "pause_before_merge", "verifier_isolation_unavailable"

    isolated_current = [
        entry
        for entry in entries
        if entry["stage"] == "verification"
        and entry["head"] == current_head
        and entry.get("verifier_isolated") is True
    ]
    if not isolated_current:
        return "await_isolated_verification", "no_isolated_verification_for_current_head"

    latest = isolated_current[-1]
    verdict = latest.get("verdict")
    if verdict == "FAIL":
        return "requires_correction", "isolated_verification_failed"
    if verdict == "INCONCLUSIVE":
        return "pause_before_merge", "isolated_verification_inconclusive"
    if verdict == "PASS+NOTES" and latest.get("blocking_notes"):
        return "pause_before_merge", "blocking_verification_notes"
    return "eligible_for_merge_gate", "isolated_verification_passed"


def check_dossier(case, codex_window=None):
    errors = []
    if not isinstance(case, dict):
        return None, ["top-level JSON must be an object"]

    for field in ("spec", "ticket", "target_base", "current_head"):
        if not is_nonempty_str(case.get(field)):
            errors.append(f"{field}: required non-empty string")

    identities = case.get("orchestration_identities")
    if not is_str_list(identities, require_nonempty=True):
        errors.append("orchestration_identities: required non-empty list of strings")
        identities_set = set()
    else:
        identities_set = set(identities)

    harness = case.get("harness")
    if not isinstance(harness, dict) or not isinstance(harness.get("verifier_isolation_available"), bool):
        errors.append("harness.verifier_isolation_available: required boolean")
        verifier_isolation_available = False
    else:
        verifier_isolation_available = harness["verifier_isolation_available"]

    scope = validate_authorized_scope(case, errors)
    expected_pr = case.get("pr") or (scope.get("pr") if scope is not None else None)
    dossier_scope = dict(case, pr=expected_pr)
    correction_scope = dict(case, pr=None)
    handoff_count = validate_handoffs(case, scope, errors)

    comments = case.get("comments")
    if not isinstance(comments, list):
        errors.append("comments: expected list")
        return None, errors

    current_head = case.get("current_head")
    entries = []
    seen_keys = {}
    deduplicated = 0
    ignored_unattributed = 0
    ambiguous_ids = set()
    correction_attempts = {}
    originals = []

    for index, comment in enumerate(comments):
        loc = f"comments[{index}]"
        if not isinstance(comment, dict):
            errors.append(f"{loc}: expected object")
            continue
        stage = comment.get("stage")
        originals.append(correction_replay_snapshot(comment))
        is_correction = stage in CORRECTION_STAGES
        attribution_scope = correction_scope if is_correction else dossier_scope
        if (not is_dossier_comment(comment, attribution_scope, identities_set)
                or (is_correction and correction_is_from_other_pr(comment, expected_pr))):
            ignored_unattributed += 1
            ambiguous_ids.update(event_ids(comment))
            continue

        scan_private_content(comment, loc, errors, location_fields=COMMENT_LOCATION_FIELDS)
        attempt = comment.get("attempt", 0)
        if isinstance(attempt, bool) or not isinstance(attempt, int) or attempt < 0:
            errors.append(f"{loc}.attempt: expected non-negative integer")
        unbound_reservation = stage == "correction_reservation" and reservation_is_unbound(comment, expected_pr)
        if stage == "delivery_review":
            entry = normalize_delivery_review(comment, loc, current_head, errors)
        elif stage == "verification":
            entry = normalize_verification(comment, loc, current_head, errors)
        else:
            entry = normalize_other_stage(comment, loc, current_head, errors)

        # Explicitly unknown execution preserves the rejection through reconstruction.
        if unbound_reservation:
            entry["executed"] = None
            originals[-1] = dict(originals[-1], executed=None)
        if is_correction and not unbound_reservation and type(attempt) is int:
            pr = comment.get("pr")
            if not is_nonempty_str(pr):
                pr = expected_pr
            if pr is None or isinstance(pr, str):
                correction_attempts.setdefault((pr, attempt), []).append((entry, comment.get("input_head")))

        unbound_outcome = stage == "correction_outcome" and correction_outcome_is_unbound(comment, expected_pr)
        revision_conflict = not is_correction and revisions_disagree(entry["head"], comment.get("revision"))
        if unbound_outcome or unbound_reservation or comment.get("ambiguous_binding") or revision_conflict:
            entry["ambiguous_binding"] = True
            ambiguous_ids.update(event_ids(comment))
        if stage == "correction_outcome":
            if not unbound_outcome:
                entry["pr"] = expected_pr
            if "disposition" not in comment:
                entry.pop("disposition")
        if expected_pr is None and isinstance(comment.get("pr"), str) and re.fullmatch(r"#?[0-9]+", comment["pr"]):
            entry["pr"] = comment["pr"]
        aliases = event_ids({"duplicate_ids": comment.get("duplicate_ids")})
        entry["duplicate_ids"].extend(aliases)
        if stage in ("delivery_review", "verification") and comment.get("executed") is False:
            entry["executed"] = False
        key = equivalence_key(entry)
        if stage in ("delivery_review", "verification") and expected_pr is None:
            key = (key, entry.get("pr"))
        if unbound_reservation:
            key = (key, tuple(event_ids(entry)))
        if key in seen_keys:
            deduplicated += 1
            event = seen_keys[key]
            prefer_identified_work_binding(event, entry)
            event["duplicate_ids"].extend([entry.get("id"), *aliases])
            if stage == "correction_outcome":
                merge_correction_outcome_ids(event, entry)
            if stage == "correction_reservation":
                for field in ("input_head", "input_head_redacted"):
                    if field in entry:
                        event.setdefault(field, entry[field])
            # A replay that may have run stays in coverage as an ambiguous execution.
            if stage in ("delivery_review", "verification") and entry.get("executed") is not False:
                event.pop("executed", None)
        else:
            seen_keys[key] = entry
            entries.append(entry)

    if errors:
        return None, errors

    review_modalities = {modality: 0 for modality in VALID_REVIEW_MODALITIES}
    for entry in entries:
        if entry["stage"] == "delivery_review":
            modality = entry.get("review_modality")
            if modality in review_modalities:
                review_modalities[modality] += 1

    merge_gate, merge_gate_reason = evaluate_merge_gate(entries, current_head, verifier_isolation_available)
    # Preserve collisions for downstream readers without copying excluded comments.
    collisions = conflicting_ids(entries, comments, correction_replay_snapshot, expected_pr)
    ambiguous_ids.update(collisions)
    mark_collisions(entries, collisions)
    for snapshots in correction_attempts.values():
        if correction_attempt_is_ambiguous(snapshots, collisions):
            for entry, _ in snapshots:
                entry["ambiguous_binding"] = True
                ambiguous_ids.update(event_ids(entry))
    for entry in entries:
        if ambiguous_ids.intersection(event_ids(entry)):
            entry["ambiguous_binding"] = True
    total_before_pause_replay = len(entries)
    entries = collapse_pause_replays(entries)
    deduplicated += total_before_pause_replay - len(entries)
    metered_events = correction_usage_events(entries)
    corrections = select_executed_corrections(entries, expected_pr)
    samples, status = import_window(codex_window, dossier_scope, metered_events, originals)
    historical_count = sum(1 for entry in entries if entry["historical"])
    current_count = len(entries) - historical_count
    legacy_count = sum(1 for entry in entries if entry["legacy"])

    public_scope_pr = expected_pr if isinstance(expected_pr, str) and re.fullmatch(r"#?[0-9]+", expected_pr) else None
    reported_pr = case.get("pr") or public_scope_pr
    if reported_pr is None and expected_pr is not None:
        reported_pr = next((entry["pr"] for entry in entries if "pr" in entry), None)
    result = {
        "spec": case["spec"],
        "ticket": case["ticket"],
        "pr": reported_pr,
        "target_base": case["target_base"],
        "current_head": current_head,
        "verifier_isolation_available": verifier_isolation_available,
        "handoff_count": handoff_count,
        "counts": {
            "total": len(entries),
            "current": current_count,
            "historical": historical_count,
            "legacy": legacy_count,
            "deduplicated": deduplicated,
            "ignored_unattributed": ignored_unattributed,
        },
        "review_modalities": review_modalities,
        "merge_gate": merge_gate,
        "merge_gate_reason": merge_gate_reason,
        "entries": entries,
        "stage_usage": stage_usage(metered_events, samples, case.get("ticket"), status,
                                   corrections=corrections.values()),
    }
    replay_rejections = dossier_replay_rejections(dossier_scope, metered_events, originals, reported_pr)
    if replay_rejections:
        result["codex_replay_rejections"] = replay_rejections
    return result, []


def format_summary(result):
    counts = result["counts"]
    mods = result["review_modalities"]
    lines = [
        f"spec: {result['spec']} ticket: {result['ticket']} pr: {result['pr'] or 'none'} current_head: {result['current_head']}",
        (
            f"entries: {counts['total']} (current={counts['current']}, historical={counts['historical']}, "
            f"legacy={counts['legacy']}, deduplicated={counts['deduplicated']}, "
            f"ignored_unattributed={counts['ignored_unattributed']})"
        ),
        (
            f"review_modalities: independent_review={mods['independent_review']}, "
            f"declared_self_review={mods['declared_self_review']}, unavailable={mods['unavailable']}"
        ),
        f"handoffs: {result['handoff_count']} (scope_preserved=true)",
        (
            f"merge_gate: {result['merge_gate']} "
            f"(reason={result['merge_gate_reason']}, verifier_isolation={str(result['verifier_isolation_available']).lower()})"
        ),
    ]
    lines.extend(usage_lines(result["stage_usage"]))
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dossier", type=Path)
    parser.add_argument("--json", action="store_true", dest="as_json", help="Emit reconstructed dossier as JSON")
    parser.add_argument("--codex-window", help="Read a private Codex metadata window locally")
    args = parser.parse_args()
    try:
        case = json.loads(args.dossier.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        print(str(error), file=sys.stderr)
        return 1

    result, errors = check_dossier(case, args.codex_window)
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1

    if args.as_json:
        print(json.dumps(result, indent=2))
    else:
        print(format_summary(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())

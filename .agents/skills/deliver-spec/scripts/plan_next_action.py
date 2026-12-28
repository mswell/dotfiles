"""Plan the next deliver-spec queue action in deterministic read-only mode."""

import argparse
import json
from pathlib import Path
import re
import sys


MAX_CORRECTION_ATTEMPTS = 2
VALID_VERDICTS = ("PASS", "PASS+NOTES", "FAIL", "INCONCLUSIVE")
VALID_CI_STATUSES = ("green", "pending", "failed", "unknown")
PROFILE_RISK_KINDS = ("reversible_docs", "feature", "sensitive_migration")
PROFILE_RISK_FLAGS = ("persistence", "permissions", "verifier_change")
RIGOROUS_PROFILE_CHECKS = ("extend negative controls", "investigate failure paths", "deepen risk review")
POST_MERGE_PROHIBITED_ACTIONS = (
    "auto_revert",
    "consume_closed_pr_attempts",
    "reopen_prs",
)


def is_nonempty_str(value):
    return isinstance(value, str) and bool(value.strip())


def safe_str_list(value):
    if not isinstance(value, list):
        return []
    return [item for item in value if is_nonempty_str(item)]


def natural_key(value):
    """Sort key that orders '#89' before '#100' and strings deterministically."""
    text = str(value or "")
    parts = re.split(r"(\d+)", text)
    return tuple((0, int(part)) if part.isdigit() else (1, part) for part in parts)


def load_snapshot(path_arg):
    if path_arg == "-":
        raw = sys.stdin.read()
    else:
        raw = Path(path_arg).read_text(encoding="utf-8")
    return json.loads(raw)


def validate_snapshot(snapshot):
    errors = []
    if not isinstance(snapshot, dict):
        return ["snapshot root must be a JSON object"]
    if not is_nonempty_str(snapshot.get("spec")):
        errors.append("spec: expected non-empty string")
    if not is_nonempty_str(snapshot.get("target_base")):
        errors.append("target_base: expected non-empty string")
    if not is_nonempty_str(snapshot.get("orchestrator_identity")):
        errors.append("orchestrator_identity: expected non-empty string")

    tickets = snapshot.get("tickets")
    if not isinstance(tickets, list):
        errors.append("tickets: expected list")
        return errors

    seen_ids = set()
    for idx, ticket in enumerate(tickets):
        loc = f"tickets[{idx}]"
        if not isinstance(ticket, dict):
            errors.append(f"{loc}: expected object")
            continue
        tid = ticket.get("id")
        if not is_nonempty_str(tid):
            errors.append(f"{loc}.id: expected non-empty string")
        elif tid in seen_ids:
            errors.append(f"{loc}.id: duplicate ticket id '{tid}'")
        else:
            seen_ids.add(tid)
        if ticket.get("state") not in ("open", "closed"):
            errors.append(f"{loc}.state: expected 'open' or 'closed'")
        deps = ticket.get("dependencies", [])
        if not isinstance(deps, list) or not all(is_nonempty_str(d) for d in deps):
            errors.append(f"{loc}.dependencies: expected list of non-empty strings")
        prs = ticket.get("linked_prs", [])
        if not isinstance(prs, list) or not all(isinstance(p, dict) for p in prs):
            errors.append(f"{loc}.linked_prs: expected list of objects")
        comments = ticket.get("comments", [])
        if not isinstance(comments, list) or not all(isinstance(c, dict) for c in comments):
            errors.append(f"{loc}.comments: expected list of objects")

    invocation = snapshot.get("invocation")
    if invocation is not None and not isinstance(invocation, dict):
        errors.append("invocation: expected object")

    transversal = snapshot.get("transversal_acceptance")
    if transversal is not None:
        if not isinstance(transversal, dict):
            errors.append("transversal_acceptance: expected object")
        else:
            journeys = transversal.get("journeys", [])
            if not isinstance(journeys, list):
                errors.append("transversal_acceptance.journeys: expected list")
            else:
                seen_jids = set()
                for jidx, journey in enumerate(journeys):
                    jloc = f"transversal_acceptance.journeys[{jidx}]"
                    if not isinstance(journey, dict):
                        errors.append(f"{jloc}: expected object")
                        continue
                    jid = journey.get("id")
                    if not is_nonempty_str(jid):
                        errors.append(f"{jloc}.id: expected non-empty string")
                    elif jid in seen_jids:
                        errors.append(f"{jloc}.id: duplicate journey id '{jid}'")
                    else:
                        seen_jids.add(jid)
                    criteria = journey.get("criteria", [])
                    if not isinstance(criteria, list) or not all(is_nonempty_str(c) for c in criteria):
                        errors.append(f"{jloc}.criteria: expected list of non-empty strings")
            parent_comments = transversal.get("parent_comments", [])
            if not isinstance(parent_comments, list) or not all(isinstance(c, dict) for c in parent_comments):
                errors.append("transversal_acceptance.parent_comments: expected list of objects")

    return errors


def coverage_gaps(journeys, records):
    """Only credit a criterion to journeys named by the same verification."""
    verified = {}
    omitted = set()
    for record in records:
        omitted.update(safe_str_list(record.get("omitted_criteria")))
        for jid in safe_str_list(record.get("journeys")):
            verified.setdefault(jid, set()).update(safe_str_list(record.get("criteria_verified")))

    absent = set()
    incomplete = set()
    missing = omitted.copy()
    for journey in journeys:
        jid = journey["id"]
        if jid not in verified:
            absent.add(jid)
        gaps = set(journey.get("criteria", [])) - (verified.get(jid, set()) - omitted)
        if gaps:
            incomplete.add(jid)
            missing.update(gaps)
    return absent, incomplete, missing


def candidate_scope(ticket, journeys):
    impact = ticket.get("candidate_impact")
    impact = impact if isinstance(impact, dict) else {}
    reason = impact.get("reason")
    independent = impact.get("independent")
    local = impact.get("kind") == "local" and is_nonempty_str(reason)
    legacy_pending = "candidate_impact" not in ticket and not any(
        j.get("completing_ticket") == ticket["id"] for j in journeys
    )
    scope = {}
    for journey in sorted(journeys, key=lambda j: natural_key(j["id"])):
        jid = journey["id"]
        exclusion = independent.get(jid) if isinstance(independent, dict) else None
        if journey.get("candidate_exercisable") is False:
            status, why = "deferred", "Unavailable on candidate, required on final_base"
        elif legacy_pending:
            status, why = "deferred", "Legacy snapshot, no journey completed by this ticket"
        elif local and journey.get("completing_ticket") != ticket["id"] and is_nonempty_str(exclusion):
            status, why = "excluded", exclusion
        elif local:
            status = "included"
            why = reason if journey.get("completing_ticket") == ticket["id"] else "Independence unproven"
        else:
            status = "included"
            why = "Shared contract" if impact.get("kind") == "shared" else "Uncertain impact"
            if is_nonempty_str(reason):
                why += f" ({reason})"
        scope[jid] = {"status": status, "reason": why, "criteria": sorted(journey.get("criteria", []))}
    return scope


def build_decision(
    snapshot,
    action,
    reason,
    *,
    ticket=None,
    pr=None,
    head=None,
    next_attempt=None,
    attempts_used=0,
    evidence=None,
    unlock_condition=None,
    integration_status=None,
    acceptance_status=None,
    pause_target=None,
    journeys=None,
    reproduction=None,
    prohibited_actions=None,
):
    clean_evidence = sorted(set(str(item) for item in (evidence or []) if item))
    if integration_status is None:
        integration_status = "tickets_integrated" if action == "complete_spec" else "in_progress"
    if acceptance_status is None:
        acceptance_status = "accepted" if action == "complete_spec" else "pending"
    if pause_target is None and action == "pause":
        if pr:
            pause_target = "pr"
        elif ticket:
            pause_target = "ticket"
        else:
            pause_target = "parent_spec"
    partial_requested = (snapshot.get("invocation") or {}).get("partial_reflection_requested") is True
    if action == "complete_spec":
        reflection_action = "run_full_reflection"
    elif action == "pause" and partial_requested:
        reflection_action = "run_partial_reflection"
    else:
        reflection_action = "none"

    scope_fields = {}
    inventory = (snapshot.get("transversal_acceptance") or {}).get("journeys", [])
    if inventory and pr and head and ticket:
        owner = next(t for t in snapshot["tickets"] if t["id"] == ticket)
        scope = candidate_scope(owner, inventory)
        if action == "verify_spec_candidate":
            for jid, entry in scope.items():
                if entry["status"] == "included" and jid not in journeys:
                    entry.update(status="covered", reason="Current isolated candidate evidence")
        scope_fields = {
            "candidate_scope": scope,
            "base_head": (snapshot.get("local_state") or {}).get("base_head"),
        }
    return {
        **scope_fields,
        "spec": snapshot["spec"],
        "target_base": snapshot["target_base"],
        "mode": "read_only",
        "live_recheck_required": True,
        "action": action,
        "ticket": ticket,
        "pr": pr,
        "head": head,
        "next_attempt": next_attempt,
        "attempts_used": attempts_used,
        "reason": reason,
        "evidence": clean_evidence,
        "unlock_condition": unlock_condition,
        "integration_status": integration_status,
        "acceptance_status": acceptance_status,
        "pause_target": pause_target,
        "reflection_action": reflection_action,
        "journeys": sorted(set(str(j) for j in (journeys or []) if j), key=natural_key),
        "reproduction": reproduction,
        "prohibited_actions": sorted(set(str(a) for a in (prohibited_actions or []) if a)),
    }


def is_pr_confirmed_merged(pr, target_base):
    return (
        pr.get("merged") is True
        and pr.get("base") == target_base
        and pr.get("link_verified", True) is not False
    )


def is_ticket_completed(ticket, target_base):
    if ticket.get("state") != "closed":
        return False
    if ticket.get("state_reason") == "not_planned":
        return False
    return any(is_pr_confirmed_merged(pr, target_base) for pr in ticket.get("linked_prs", []))


def safe_attempt_key(value):
    if isinstance(value, int) and not isinstance(value, bool):
        return (0, value, "")
    if value is None:
        return (0, 0, "")
    return (1, 0, str(value))


def attributable_comments(snapshot, ticket):
    spec = snapshot["spec"]
    identity = snapshot["orchestrator_identity"]
    tid = ticket["id"]
    linked_pr_ids = {pr.get("id") for pr in ticket.get("linked_prs", []) if is_nonempty_str(pr.get("id"))}

    result = []
    for comment in ticket.get("comments", []):
        if comment.get("author") != identity:
            continue
        if comment.get("spec") != spec:
            continue
        if comment.get("ticket") != tid:
            continue
        c_pr = comment.get("pr")
        # An incomplete PR field must not erase an attempt or a ticket pause.
        if is_nonempty_str(c_pr) and linked_pr_ids and c_pr not in linked_pr_ids:
            continue
        result.append(comment)

    return sorted(
        result,
        key=lambda c: (
            str(c.get("kind") or ""),
            natural_key(c.get("pr") or ""),
            safe_attempt_key(c.get("attempt")),
            str(c.get("created_at") or ""),
            natural_key(c.get("id") or ""),
            str(c.get("head") or c.get("input_head") or ""),
        ),
    )


def analyze_records(snapshot, ticket):
    """Extract attempts, reservations, outcomes, verifications, pauses, and conflicts."""
    comments = attributable_comments(snapshot, ticket)
    conflicts = []

    reservations = {}
    outcomes = {}
    input_heads = {}
    correction_prs = {}
    verifications = {}
    delivery_outcomes = {}
    merge_intents = []
    pauses = []
    blocked_outcomes = []
    max_attempt = 0

    for c in comments:
        kind = c.get("kind")
        cid = c.get("id", "<no-id>")

        if kind == "merge_intent":
            merge_intents.append(c)

        elif kind == "pause":
            pauses.append(c)

        elif kind == "delivery_outcome":
            key = (c.get("pr"), c.get("head"))
            disp = c.get("disposition")
            if key in delivery_outcomes and delivery_outcomes[key].get("disposition") != disp:
                conflicts.append(
                    f"Conflicting delivery_outcome dispositions for ticket {ticket['id']} head {key[1]} ({cid})"
                )
            else:
                delivery_outcomes[key] = c
            if disp == "blocked" and c.get("resolved", False) is not True:
                blocked_outcomes.append(c)

        elif kind in ("correction_reservation", "correction_outcome"):
            attempt = c.get("attempt")
            if type(attempt) is not int or not 1 <= attempt <= MAX_CORRECTION_ATTEMPTS:
                conflicts.append(f"Invalid {kind} attempt '{attempt}' on ticket {ticket['id']} ({cid})")
                continue
            max_attempt = max(max_attempt, attempt)

            # Collect evidence before deduplication. A legacy report may omit the input revision.
            heads = input_heads.setdefault(attempt, set())
            if is_nonempty_str(c.get("input_head")):
                heads.add(c["input_head"])
            if is_nonempty_str(c.get("pr")):
                correction_prs.setdefault(attempt, set()).add(c["pr"])
            else:
                conflicts.append(f"Missing PR for {kind} on ticket {ticket['id']} ({cid})")

            if kind == "correction_reservation":
                if attempt not in reservations or not is_nonempty_str(reservations[attempt].get("input_head")):
                    reservations[attempt] = c
            else:
                disp = c.get("disposition")
                if disp not in ("success", "stale", "blocked"):
                    conflicts.append(f"Invalid correction_outcome disposition on ticket {ticket['id']} ({cid})")
                elif disp == "success" and not is_nonempty_str(c.get("resulting_head")):
                    conflicts.append(f"Missing resulting_head for successful correction on ticket {ticket['id']} ({cid})")
                prev = outcomes.setdefault(attempt, c)
                if prev.get("disposition") != disp or prev.get("resulting_head") != c.get("resulting_head"):
                    conflicts.append(
                        f"Conflicting correction_outcome for attempt {attempt} on ticket {ticket['id']}: "
                        f"{prev.get('id')} vs {cid}"
                    )
                if disp == "blocked" and c.get("resolved", False) is not True:
                    blocked_outcomes.append(c)

        elif kind == "verification":
            verdict = c.get("verdict")
            if verdict not in VALID_VERDICTS:
                conflicts.append(
                    f"Invalid verification verdict '{verdict}' on ticket {ticket['id']} ({cid})"
                )
                continue
            if c.get("verifier_isolated") is not True:
                continue
            key = (c.get("pr"), c.get("head"))
            if key in verifications:
                prev = verifications[key]
                if (
                    prev.get("verdict") != verdict
                    or bool(prev.get("blocking_notes", False)) != bool(c.get("blocking_notes", False))
                ):
                    conflicts.append(
                        f"Conflicting verification verdicts for {key[0]}@{key[1]} on ticket {ticket['id']}: "
                        f"{prev.get('verdict')} vs {verdict}"
                    )
            else:
                verifications[key] = c

    open_pr_ids = [
        pr.get("id") for pr in ticket.get("linked_prs", []) if pr.get("state") == "open" and not pr.get("merged")
    ]
    for attempt, heads in input_heads.items():
        if attempt not in reservations:
            conflicts.append(
                f"correction_outcome for attempt {attempt} on ticket {ticket['id']} has no matching reservation"
            )
        elif attempt not in outcomes and open_pr_ids and reservations[attempt].get("pr") not in open_pr_ids:
            conflicts.append(f"Interrupted attempt {attempt} on ticket {ticket['id']} has no matching open PR")
        prs = correction_prs.get(attempt, set())
        if len(prs) > 1:
            conflicts.append(f"Conflicting PRs for attempt {attempt} on ticket {ticket['id']}: {', '.join(sorted(prs))}")
        if not heads:
            conflicts.append(f"Missing input_head for attempt {attempt} on ticket {ticket['id']}")
        elif len(heads) > 1:
            conflicts.append(
                f"Conflicting input_head for attempt {attempt} on ticket {ticket['id']}: {', '.join(sorted(heads))}"
            )

    highest_reserved = max(reservations, default=0)
    for pause in pauses:
        p_attempts = pause.get("attempts_used")
        resolved = pause.get("resolved") is True
        if type(p_attempts) is not int or not 0 <= p_attempts <= MAX_CORRECTION_ATTEMPTS:
            # Keep the original blocker visible while an unknown count is still under review.
            if resolved:
                conflicts.append(f"Pause comment {pause.get('id')} lacks a valid attempts_used count")
            continue
        max_attempt = max(max_attempt, p_attempts)
        # A resolved pause may predate later reservations, but cannot erase a reported attempt.
        if p_attempts > highest_reserved or (not resolved and p_attempts < highest_reserved):
            conflicts.append(
                f"Pause comment {pause.get('id')} reports attempts_used={p_attempts} "
                f"but recorded reservations show {highest_reserved}"
            )

    return {
        "conflicts": sorted(set(conflicts)),
        "reservations": reservations,
        "outcomes": outcomes,
        "verifications": verifications,
        "merge_intents": merge_intents,
        "active_pauses": [p for p in pauses if p.get("resolved") is not True],
        "blocked_outcomes": blocked_outcomes,
        "attempts_used": max_attempt,
    }


def interrupted_attempt(rec, pr_head):
    latest = max(rec["reservations"], default=None)
    if latest is None or latest in rec["outcomes"]:
        return None
    return latest if rec["reservations"][latest].get("input_head") == pr_head else None


def ticket_unblocked(ticket, completed_ids):
    if ticket.get("external_dependencies"):
        return False
    return all(dep in completed_ids for dep in ticket.get("dependencies", []))


def find_dependency_cycle(open_tickets):
    """Return a deterministic list of ticket IDs forming a cycle, or None."""
    open_map = {t["id"]: sorted(t.get("dependencies", []), key=natural_key) for t in open_tickets}
    visited = set()
    in_stack = set()
    stack = []

    def dfs(node):
        visited.add(node)
        in_stack.add(node)
        stack.append(node)
        for dep in open_map.get(node, []):
            if dep not in open_map:
                continue
            if dep in in_stack:
                idx = stack.index(dep)
                return stack[idx:] + [dep]
            if dep not in visited:
                cycle = dfs(dep)
                if cycle:
                    return cycle
        stack.pop()
        in_stack.remove(node)
        return None

    for tid in sorted(open_map.keys(), key=natural_key):
        if tid not in visited:
            cycle = dfs(tid)
            if cycle:
                return cycle
    return None


def extract_transversal_state(snapshot, tickets):
    """Extract sorted transversal journeys, isolated spec_verification records, and parent pauses."""
    spec = snapshot["spec"]
    identity = snapshot["orchestrator_identity"]
    transversal = snapshot.get("transversal_acceptance") or {}
    journeys = sorted(transversal.get("journeys", []), key=lambda j: natural_key(j.get("id") or ""))

    raw_spec_verifications = []
    parent_pauses = []
    conflicts = []

    def is_spec_attributable(comment):
        return comment.get("author") == identity and comment.get("spec") == spec

    for comment in transversal.get("parent_comments", []):
        if not is_spec_attributable(comment):
            continue
        kind = comment.get("kind")
        if kind == "spec_verification":
            raw_spec_verifications.append(comment)
        elif kind == "pause" and comment.get("resolved", False) is not True:
            parent_pauses.append(comment)

    for ticket in tickets:
        tid = ticket["id"]
        linked_pr_ids = {pr.get("id") for pr in ticket.get("linked_prs", []) if is_nonempty_str(pr.get("id"))}
        for comment in ticket.get("comments", []):
            if not is_spec_attributable(comment):
                continue
            if comment.get("kind") != "spec_verification":
                continue
            c_ticket = comment.get("ticket")
            if c_ticket is not None and c_ticket != tid:
                continue
            c_pr = comment.get("pr")
            if c_pr is not None and linked_pr_ids and c_pr not in linked_pr_ids:
                continue
            raw_spec_verifications.append(comment)

    spec_verifications = []
    for c in sorted(
        raw_spec_verifications,
        key=lambda item: (
            str(item.get("revision_kind") or ""),
            natural_key(item.get("pr") or ""),
            str(item.get("evaluated_revision") or ""),
            str(item.get("created_at") or ""),
            natural_key(item.get("id") or ""),
        ),
    ):
        verdict = c.get("verdict")
        if verdict not in VALID_VERDICTS:
            conflicts.append(f"Invalid spec_verification verdict '{verdict}' ({c.get('id', '<no-id>')})")
            continue
        if c.get("verifier_isolated") is not True:
            continue
        spec_verifications.append(c)

    parent_pauses = sorted(
        parent_pauses,
        key=lambda item: (
            str(item.get("created_at") or ""),
            natural_key(item.get("id") or ""),
        ),
    )

    return {
        "journeys": journeys,
        "spec_verifications": spec_verifications,
        "parent_pauses": parent_pauses,
        "conflicts": sorted(set(conflicts)),
    }


def detect_spec_verification_conflicts(records):
    """Detect conflicting (verdict, blocking_notes) only across overlapping/same journeys."""
    conflicts = []
    by_journey = {}
    unscoped = []

    for rec in records:
        vkey = (rec.get("verdict"), bool(rec.get("blocking_notes", False)))
        journeys = safe_str_list(rec.get("journeys"))
        if not journeys:
            unscoped.append((rec, vkey))
            continue
        for jid in sorted(set(journeys), key=natural_key):
            if jid in by_journey and by_journey[jid] != vkey:
                conflicts.append(
                    f"journey {jid}: {by_journey[jid][0]} vs {vkey[0]}"
                )
            else:
                by_journey[jid] = vkey

    if unscoped:
        unscoped_keys = {vkey for _, vkey in unscoped}
        if len(unscoped_keys) > 1:
            conflicts.append(
                "unscoped records: " + ", ".join(sorted(v[0] for v in unscoped_keys))
            )
        for jid, jvkey in sorted(by_journey.items(), key=lambda item: natural_key(item[0])):
            for _, uvkey in unscoped:
                if uvkey != jvkey:
                    conflicts.append(
                        f"journey {jid} vs unscoped record: {jvkey[0]} vs {uvkey[0]}"
                    )

    return sorted(set(conflicts))


def candidate_failure_attributable(record):
    """Accept the legacy simulator key only when all supplied flags explicitly agree."""
    flags = [record[key] for key in ("attributable_to_open_pr", "attributable_to_pr") if key in record]
    return bool(flags) and all(value is True for value in flags)


def evaluate_candidate_spec_verification(snapshot, ticket, pr_id, pr_head, rec, transversal, current_base_head):
    """Evaluate pre-integration candidate verify-spec requirements for an open PR."""
    tid = ticket["id"]
    scope = candidate_scope(ticket, transversal["journeys"])
    affected = [j for j in transversal["journeys"] if scope[j["id"]]["status"] == "included"]
    # Narrow new work only. Current blockers remain binding across scope changes.
    candidate_records = [
        c for c in transversal["spec_verifications"]
        if c.get("revision_kind") == "candidate" and c.get("pr") == pr_id
        and c.get("ticket") in (None, tid)
    ]
    if not affected and not candidate_records:
        return None

    affected_ids = sorted([j["id"] for j in affected], key=natural_key)
    affected_id_set = set(affected_ids)
    if not is_nonempty_str(current_base_head):
        return build_decision(
            snapshot,
            "pause",
            "candidate_base_revision_unknown",
            ticket=tid,
            pr=pr_id,
            head=pr_head,
            attempts_used=rec["attempts_used"],
            evidence=[
                f"PR {pr_id}@{pr_head} completes affected transversal journey(s) {', '.join(affected_ids)}, "
                f"but local_state.base_head is missing to validate candidate base pinning"
            ],
            unlock_condition=f"Sync '{snapshot['target_base']}' and supply local_state.base_head before candidate verify-spec.",
            pause_target="pr",
            journeys=affected_ids,
        )

    fresh_records = []
    had_stale = False
    for c in candidate_records:
        eval_rev = c.get("evaluated_revision")
        rec_base = c.get("base_head")
        base_stale = rec_base != current_base_head
        head_conflict = "head" in c and c["head"] != eval_rev
        if eval_rev != pr_head or head_conflict or base_stale:
            had_stale = True
            continue
        fresh_records.append(c)

    if not fresh_records and not affected:
        return None
    if not fresh_records:
        reason = (
            "candidate_spec_evidence_invalidated"
            if had_stale
            else "candidate_transversal_journey_verification_required"
        )
        evidence = [
            f"PR {pr_id}@{pr_head} completes affected transversal journey(s) {', '.join(affected_ids)} "
            f"and requires isolated candidate verify-spec"
        ]
        if had_stale:
            evidence.append(
                f"Prior candidate verify-spec evidence is stale for {pr_id}@{pr_head} "
                f"(current base_head={current_base_head or 'unspecified'})"
            )
        return build_decision(
            snapshot,
            "verify_spec_candidate",
            reason,
            ticket=tid,
            pr=pr_id,
            head=pr_head,
            attempts_used=rec["attempts_used"],
            evidence=evidence,
            journeys=affected_ids,
        )

    # Detect conflicts only when overlapping journeys disagree on verdict/blocking_notes.
    record_conflicts = detect_spec_verification_conflicts(fresh_records)
    if record_conflicts:
        return build_decision(
            snapshot,
            "pause",
            "conflicting_candidate_spec_verification_records",
            ticket=tid,
            pr=pr_id,
            head=pr_head,
            attempts_used=rec["attempts_used"],
            evidence=[
                f"Conflicting candidate spec_verification verdicts for {pr_id}@{pr_head}: "
                + "; ".join(record_conflicts)
            ],
            unlock_condition=f"Reconcile conflicting candidate verify-spec records on {pr_id}@{pr_head} before merging.",
            pause_target="pr",
            journeys=affected_ids,
        )

    inconclusive_records = [c for c in fresh_records if c.get("verdict") == "INCONCLUSIVE"]
    if inconclusive_records:
        chosen = inconclusive_records[-1]
        evidence = [f"Isolated candidate verify-spec on {pr_id}@{pr_head} returned INCONCLUSIVE"]
        if chosen.get("evidence"):
            evidence.append(chosen["evidence"])
        return build_decision(
            snapshot,
            "pause",
            "candidate_spec_verification_inconclusive",
            ticket=tid,
            pr=pr_id,
            head=pr_head,
            attempts_used=rec["attempts_used"],
            evidence=evidence,
            unlock_condition=chosen.get("unlock_condition")
            or f"Supply missing candidate verify-spec prerequisites for {pr_id}@{pr_head} and rerun.",
            pause_target="pr",
            journeys=affected_ids,
            reproduction=chosen.get("reproduction"),
        )

    blocking_notes_records = [
        c for c in fresh_records if c.get("verdict") == "PASS+NOTES" and c.get("blocking_notes") is True
    ]
    if blocking_notes_records:
        chosen = blocking_notes_records[-1]
        evidence = [f"Isolated candidate verify-spec on {pr_id}@{pr_head} returned PASS+NOTES with blocking notes"]
        if chosen.get("evidence"):
            evidence.append(chosen["evidence"])
        return build_decision(
            snapshot,
            "pause",
            "candidate_spec_verification_blocking_notes",
            ticket=tid,
            pr=pr_id,
            head=pr_head,
            attempts_used=rec["attempts_used"],
            evidence=evidence,
            unlock_condition=chosen.get("unlock_condition")
            or f"Resolve blocking candidate verify-spec notes on {pr_id}@{pr_head} before merging.",
            pause_target="pr",
            journeys=affected_ids,
            reproduction=chosen.get("reproduction"),
        )

    fail_records = [c for c in fresh_records if c.get("verdict") == "FAIL"]
    if fail_records:
        non_attributable = [c for c in fail_records if not candidate_failure_attributable(c)]
        chosen = non_attributable[-1] if non_attributable else fail_records[-1]
        repro = chosen.get("reproduction")
        evidence = [f"Isolated candidate verify-spec on {pr_id}@{pr_head} returned FAIL"]
        if chosen.get("evidence"):
            evidence.append(chosen["evidence"])
        if repro:
            evidence.append(f"Reproduction: {repro}")
        if non_attributable:
            evidence.append(f"Record {chosen.get('id')} does not establish attribution to the open PR")
            return build_decision(
                snapshot,
                "pause",
                "candidate_spec_failure_not_attributable_to_pr",
                ticket=tid,
                pr=pr_id,
                head=pr_head,
                attempts_used=rec["attempts_used"],
                evidence=evidence,
                unlock_condition=chosen.get("unlock_condition")
                or f"Resolve the failure or confirm its attribution to {pr_id}@{pr_head} before resuming.",
                pause_target="pr",
                journeys=affected_ids,
                reproduction=repro,
            )
        if rec["attempts_used"] >= MAX_CORRECTION_ATTEMPTS:
            evidence.append(
                f"Automatic correction limit reached ({rec['attempts_used']}/{MAX_CORRECTION_ATTEMPTS} used)"
            )
            return build_decision(
                snapshot,
                "pause",
                "correction_attempts_exhausted",
                ticket=tid,
                pr=pr_id,
                head=pr_head,
                attempts_used=rec["attempts_used"],
                evidence=evidence,
                unlock_condition=f"Manual fix or decision required on {pr_id}@{pr_head} after {rec['attempts_used']} automatic corrections.",
                pause_target="pr",
                journeys=affected_ids,
                reproduction=repro,
            )
        return build_decision(
            snapshot,
            "correct_pr",
            "candidate_spec_verification_failed",
            ticket=tid,
            pr=pr_id,
            head=pr_head,
            next_attempt=rec["attempts_used"] + 1,
            attempts_used=rec["attempts_used"],
            evidence=evidence,
            journeys=affected_ids,
            reproduction=repro,
        )

    if not affected:
        return None
    fresh_records = [
        c for c in fresh_records if not safe_str_list(c.get("journeys"))
        or affected_id_set.intersection(safe_str_list(c.get("journeys")))
    ]
    # Verdict is PASS or nonblocking PASS+NOTES: confirm all affected journeys and criteria are covered.
    absent, incomplete, missing = coverage_gaps(affected, fresh_records)
    if absent:
        missing_journeys = sorted(absent | incomplete, key=natural_key)
        return build_decision(
            snapshot,
            "verify_spec_candidate",
            "candidate_transversal_journey_verification_required",
            ticket=tid,
            pr=pr_id,
            head=pr_head,
            attempts_used=rec["attempts_used"],
            evidence=[
                f"Candidate verify-spec on {pr_id}@{pr_head} has not yet covered journey(s): {', '.join(missing_journeys)}"
            ],
            journeys=missing_journeys,
        )

    if missing:
        missing_all = sorted(missing, key=natural_key)
        return build_decision(
            snapshot,
            "pause",
            "candidate_spec_criteria_incomplete",
            ticket=tid,
            pr=pr_id,
            head=pr_head,
            attempts_used=rec["attempts_used"],
            evidence=[
                f"Candidate verify-spec on {pr_id}@{pr_head} lacks valid evidence for criteria: {', '.join(missing_all)}"
            ],
            unlock_condition=f"Provide isolated candidate verify-spec evidence for {', '.join(missing_all)} on {pr_id}@{pr_head}.",
            pause_target="pr",
            journeys=affected_ids,
        )

    return None


def evaluate_final_base_acceptance(snapshot, transversal, current_base_head, isolation_available, ticket_count):
    """Evaluate post-integration final_base verify-spec gate after all tickets are merged and synced."""
    target_base = snapshot["target_base"]
    all_journey_ids = sorted([j["id"] for j in transversal["journeys"]], key=natural_key)
    if not is_nonempty_str(current_base_head):
        return build_decision(
            snapshot,
            "pause",
            "final_base_revision_unknown",
            evidence=[
                f"All {ticket_count} ticket(s) are merged to '{target_base}', but local_state.base_head is missing for final_base verification"
            ],
            unlock_condition=f"Sync '{target_base}' and supply the exact final base SHA to run isolated verify-spec.",
            integration_status="tickets_integrated",
            acceptance_status="pending",
            pause_target="parent_spec",
            journeys=all_journey_ids,
            prohibited_actions=POST_MERGE_PROHIBITED_ACTIONS,
        )

    # Check active parent pauses; a pause recorded for an older base_head is invalidated by base movement.
    stale_pause_seen = False
    for pause in transversal["parent_pauses"]:
        p_base = pause.get("base_head")
        if is_nonempty_str(p_base) and p_base != current_base_head:
            stale_pause_seen = True
            continue
        evidence = [f"Active attributable parent spec pause {pause.get('id')} on {snapshot['spec']}@{current_base_head}"]
        if pause.get("evidence"):
            evidence.append(pause["evidence"])
        if pause.get("reason"):
            evidence.append(f"Recorded pause reason: {pause['reason']}")
        return build_decision(
            snapshot,
            "pause",
            "parent_spec_pause_active",
            head=current_base_head,
            evidence=evidence,
            unlock_condition=pause.get("unlock_condition")
            or f"Resolve the final_base acceptance blocker on {snapshot['spec']} and rerun verify-spec on the new base.",
            integration_status="tickets_integrated",
            acceptance_status="pending",
            pause_target="parent_spec",
            journeys=all_journey_ids,
            reproduction=pause.get("reproduction"),
            prohibited_actions=POST_MERGE_PROHIBITED_ACTIONS,
        )

    if not isolation_available:
        return build_decision(
            snapshot,
            "pause",
            "final_base_verifier_isolation_unavailable",
            head=current_base_head,
            evidence=[
                f"Harness has not confirmed isolation for verify-spec on final_base@{current_base_head}"
            ],
            unlock_condition=f"Run verify-spec in an isolated session against final_base@{current_base_head} before declaring acceptance.",
            integration_status="tickets_integrated",
            acceptance_status="pending",
            pause_target="parent_spec",
            journeys=all_journey_ids,
            prohibited_actions=POST_MERGE_PROHIBITED_ACTIONS,
        )

    final_records = [
        c for c in transversal["spec_verifications"] if c.get("revision_kind") == "final_base"
    ]
    current_records = [c for c in final_records if c.get("evaluated_revision") == current_base_head]
    stale_final_seen = stale_pause_seen or any(c.get("evaluated_revision") != current_base_head for c in final_records)

    if not current_records:
        reason = (
            "final_base_moved_revalidation_required"
            if stale_final_seen
            else "final_base_verification_required"
        )
        evidence = [
            f"All {ticket_count} ticket(s) are integrated on '{target_base}' at {current_base_head}; "
            f"isolated verify-spec is required before declaring spec acceptance"
        ]
        if stale_final_seen:
            evidence.append(
                f"Prior final_base acceptance evidence was recorded for an older base revision and is invalidated by {current_base_head}"
            )
        return build_decision(
            snapshot,
            "verify_spec_final_base",
            reason,
            head=current_base_head,
            evidence=evidence,
            integration_status="tickets_integrated",
            acceptance_status="pending",
            journeys=all_journey_ids,
        )

    record_conflicts = detect_spec_verification_conflicts(current_records)
    if record_conflicts:
        return build_decision(
            snapshot,
            "pause",
            "conflicting_final_base_verification_records",
            head=current_base_head,
            evidence=[
                f"Conflicting final_base verify-spec verdicts on {current_base_head}: "
                + "; ".join(record_conflicts)
            ],
            unlock_condition=f"Reconcile conflicting final_base verify-spec records on {current_base_head}.",
            integration_status="tickets_integrated",
            acceptance_status="pending",
            pause_target="parent_spec",
            journeys=all_journey_ids,
            prohibited_actions=POST_MERGE_PROHIBITED_ACTIONS,
        )

    # On final_base, both FAIL and INCONCLUSIVE pause on parent_spec without spending attempts;
    # check FAIL first so confirmed reproduction and next action are never hidden by another journey's INCONCLUSIVE.
    fail_records = [c for c in current_records if c.get("verdict") == "FAIL"]
    if fail_records:
        chosen = fail_records[-1]
        repro = chosen.get("reproduction")
        evidence = [
            f"All {ticket_count} ticket(s) are integrated on '{target_base}' ({current_base_head}), "
            f"but isolated final_base verify-spec returned FAIL (acceptance pending)"
        ]
        if chosen.get("evidence"):
            evidence.append(chosen["evidence"])
        if repro:
            evidence.append(f"Reproduction: {repro}")
        return build_decision(
            snapshot,
            "pause",
            "final_base_verification_failed",
            head=current_base_head,
            evidence=evidence,
            unlock_condition=chosen.get("next_action")
            or chosen.get("unlock_condition")
            or f"Investigate reproduction on {current_base_head} and land a follow-up fix without reopening closed PRs or auto-reverting, then rerun verify-spec.",
            integration_status="tickets_integrated",
            acceptance_status="pending",
            pause_target="parent_spec",
            journeys=all_journey_ids,
            reproduction=repro,
            prohibited_actions=POST_MERGE_PROHIBITED_ACTIONS,
        )

    inconclusive_records = [c for c in current_records if c.get("verdict") == "INCONCLUSIVE"]
    if inconclusive_records:
        chosen = inconclusive_records[-1]
        evidence = [f"Isolated final_base verify-spec on {current_base_head} returned INCONCLUSIVE"]
        if chosen.get("evidence"):
            evidence.append(chosen["evidence"])
        return build_decision(
            snapshot,
            "pause",
            "final_base_verification_inconclusive",
            head=current_base_head,
            evidence=evidence,
            unlock_condition=chosen.get("unlock_condition")
            or f"Supply missing final_base verify-spec prerequisites for {current_base_head} and rerun.",
            integration_status="tickets_integrated",
            acceptance_status="pending",
            pause_target="parent_spec",
            journeys=all_journey_ids,
            reproduction=chosen.get("reproduction"),
            prohibited_actions=POST_MERGE_PROHIBITED_ACTIONS,
        )

    blocking_notes_records = [
        c for c in current_records if c.get("verdict") == "PASS+NOTES" and c.get("blocking_notes") is True
    ]
    if blocking_notes_records:
        chosen = blocking_notes_records[-1]
        evidence = [f"Isolated final_base verify-spec on {current_base_head} returned PASS+NOTES with blocking notes"]
        if chosen.get("evidence"):
            evidence.append(chosen["evidence"])
        return build_decision(
            snapshot,
            "pause",
            "final_base_verification_blocking_notes",
            head=current_base_head,
            evidence=evidence,
            unlock_condition=chosen.get("unlock_condition")
            or f"Resolve blocking final_base verify-spec notes on {current_base_head} before declaring acceptance.",
            integration_status="tickets_integrated",
            acceptance_status="pending",
            pause_target="parent_spec",
            journeys=all_journey_ids,
            reproduction=chosen.get("reproduction"),
            prohibited_actions=POST_MERGE_PROHIBITED_ACTIONS,
        )

    verdict = "PASS+NOTES" if any(c.get("verdict") == "PASS+NOTES" for c in current_records) else "PASS"

    # Verdict is PASS or nonblocking PASS+NOTES: require valid evidence for ALL parent criteria.
    absent, _, missing = coverage_gaps(transversal["journeys"], current_records)
    if absent or missing:
        missing_items = sorted(absent | missing, key=natural_key)
        return build_decision(
            snapshot,
            "pause",
            "final_base_criteria_incomplete",
            head=current_base_head,
            evidence=[
                f"Isolated final_base verify-spec on {current_base_head} is missing required parent spec coverage: {', '.join(missing_items)}"
            ],
            unlock_condition=f"Verify all parent spec journeys and criteria ({', '.join(missing_items)}) on {current_base_head} before declaring acceptance.",
            integration_status="tickets_integrated",
            acceptance_status="pending",
            pause_target="parent_spec",
            journeys=all_journey_ids,
            prohibited_actions=POST_MERGE_PROHIBITED_ACTIONS,
        )

    return build_decision(
        snapshot,
        "complete_spec",
        "all_tickets_merged_and_final_base_accepted",
        head=current_base_head,
        evidence=[
            f"All {ticket_count} ticket(s) are integrated on '{target_base}' and isolated final_base verify-spec "
            f"returned {verdict} for all parent criteria on {current_base_head}"
        ],
        integration_status="tickets_integrated",
        acceptance_status="accepted",
        journeys=all_journey_ids,
    )


def plan_next_action(snapshot):
    target_base = snapshot["target_base"]
    harness = snapshot.get("harness") if isinstance(snapshot.get("harness"), dict) else {}
    funded = harness.get("budget_sufficient", True) is True
    isolation_available = harness.get("verifier_isolation_available") is True
    local_state = snapshot.get("local_state") or {}
    base_synced = local_state.get("base_synced_to_remote", True) is not False

    tickets = sorted(snapshot.get("tickets", []), key=lambda t: natural_key(t["id"]))
    tickets_by_id = {t["id"]: t for t in tickets}
    completed_ids = {t["id"] for t in tickets if is_ticket_completed(t, target_base)}
    records_by_ticket = {t["id"]: analyze_records(snapshot, t) for t in tickets}
    transversal = extract_transversal_state(snapshot, tickets)
    current_base_head = local_state.get("base_head")

    if snapshot.get("records_unreadable") is True:
        return build_decision(
            snapshot,
            "pause",
            "orchestration_records_unreadable",
            evidence=["Orchestration records could not be read reliably from GitHub"],
            unlock_condition="Restore read access to GitHub spec, ticket, and PR comments before resuming.",
        )

    if transversal["conflicts"]:
        return build_decision(
            snapshot,
            "pause",
            "conflicting_orchestration_records",
            evidence=transversal["conflicts"],
            unlock_condition=f"Reconcile invalid or conflicting spec_verification records on {snapshot['spec']} before resuming.",
            pause_target="parent_spec",
        )

    if not tickets:
        return build_decision(
            snapshot,
            "pause",
            "empty_ticket_inventory",
            evidence=[f"No tickets were supplied for {snapshot['spec']}."],
            unlock_condition="Confirm the ticket links on GitHub and rebuild the inventory with at least one ticket.",
        )

    open_prs_by_ticket = {
        ticket["id"]: sorted(
            [pr for pr in ticket.get("linked_prs", []) if pr.get("state") == "open" and not pr.get("merged")],
            key=lambda p: natural_key(p.get("id") or ""),
        )
        for ticket in tickets
    }

    def pause_ticket(tid, reason, *, evidence, unlock_condition):
        open_prs = open_prs_by_ticket[tid]
        target = open_prs[0] if len(open_prs) == 1 else {}
        if not is_nonempty_str(target.get("id")) or target.get("link_verified") is not True:
            target = {}
        return build_decision(
            snapshot,
            "pause",
            reason,
            ticket=tid,
            pr=target.get("id"),
            head=target.get("head"),
            attempts_used=records_by_ticket[tid]["attempts_used"],
            evidence=evidence,
            unlock_condition=unlock_condition,
        )

    # Priority 1: Pending merge / merge queue reconciliation across ALL tickets (even blocked ones).
    for ticket in tickets:
        tid = ticket["id"]
        rec = records_by_ticket[tid]
        open_prs = open_prs_by_ticket[tid]
        for pr in open_prs:
            mr = pr.get("merge_request") or {}
            if mr.get("pending") is not True:
                continue
            pr_id = pr.get("id")
            pr_head = pr.get("head")
            if not is_nonempty_str(pr_id):
                return build_decision(
                    snapshot,
                    "pause",
                    "ambiguous_pr_link",
                    ticket=tid,
                    head=pr_head,
                    attempts_used=rec["attempts_used"],
                    evidence=[f"Pending merge on ticket {tid} is missing its PR identifier"],
                    unlock_condition=f"Identify the PR with the pending request on ticket {tid} before resuming.",
                )
            expected_head = mr.get("expected_head")
            # Match the request's head, which can differ from the current PR after a push.
            matching_intents = sorted(
                [
                    mi for mi in rec["merge_intents"]
                    if mi.get("pr") == pr_id
                    and mi.get("resolved", False) is False
                    and is_nonempty_str(mi.get("head"))
                    and (expected_head is None or mi["head"] == expected_head)
                ],
                key=lambda c: (
                    str(c.get("created_at") or ""),
                    natural_key(c.get("id") or ""),
                ),
            )
            if expected_head is None and matching_intents:
                expected_head = matching_intents[-1].get("head")

            attributable = mr.get("attributable", bool(matching_intents)) is True

            unblocked = ticket.get("state") == "open" and ticket_unblocked(ticket, completed_ids)
            pr_valid_for_base = (
                len(open_prs) == 1
                and pr.get("base") == target_base
                and pr.get("link_verified", True) is not False
                and not any(is_pr_confirmed_merged(p, target_base) for p in ticket.get("linked_prs", []))
            )
            verification = rec["verifications"].get((pr_id, pr_head))
            verified_ok = (
                verification is not None
                and verification.get("verdict") in ("PASS", "PASS+NOTES")
                and not verification.get("blocking_notes", False)
            )
            candidate_gate = evaluate_candidate_spec_verification(
                snapshot, ticket, pr_id, pr_head, rec, transversal, current_base_head
            )
            candidate_ok = candidate_gate is None
            ci = pr.get("ci") or {}
            ci_green_current = ci.get("head") == pr_head and ci.get("status") == "green"
            binding_flags = [
                source[key]
                for source, key in ((mr, "bound_to_head"), (harness, "deferred_merge_bound_to_head"))
                if key in source
            ]
            bound_to_head = bool(binding_flags) and all(value is True for value in binding_flags)
            head_matches = is_nonempty_str(expected_head) and expected_head == pr_head

            if (
                attributable
                and unblocked
                and pr_valid_for_base
                and ticket.get("records_unreadable") is not True
                and not rec["active_pauses"]
                and not rec["blocked_outcomes"]
                and not rec["conflicts"]
                and interrupted_attempt(rec, pr_head) is None
                and base_synced
                and head_matches
                and bound_to_head
                and isolation_available
                and verified_ok
                and candidate_ok
                and ci_green_current
                and funded
            ):
                return build_decision(
                    snapshot,
                    "wait_for_merge",
                    "pending_merge_valid_for_verified_head",
                    ticket=tid,
                    pr=pr_id,
                    head=pr_head,
                    attempts_used=rec["attempts_used"],
                    evidence=[
                        f"Pending attributable merge request on {pr_id} matches verified green head {pr_head}"
                    ],
                )

            if not attributable:
                return build_decision(
                    snapshot,
                    "pause",
                    "unattributable_pending_merge",
                    ticket=tid,
                    pr=pr_id,
                    head=pr_head,
                    attempts_used=rec["attempts_used"],
                    evidence=[
                        f"Open PR {pr_id} on ticket {tid} has a pending merge request not attributable to this loop"
                    ],
                    unlock_condition=f"Reconcile or cancel the pending merge request on {pr_id} in GitHub before resuming.",
                )

            if mr.get("cancelable") is not True:
                return build_decision(
                    snapshot,
                    "pause",
                    "uncancelable_pending_merge",
                    ticket=tid,
                    pr=pr_id,
                    head=pr_head,
                    attempts_used=rec["attempts_used"],
                    evidence=[
                        f"Pending merge request on {pr_id} (expected_head={expected_head}, current_head={pr_head}) cannot be safely canceled"
                    ],
                    unlock_condition=f"Manually cancel or resolve the pending merge request on {pr_id} before resuming.",
                )

            if not is_nonempty_str(expected_head) or not is_nonempty_str(pr_head):
                reason = "pending_merge_head_unknown"
                detail = f"Pending merge on {pr_id} lacks a confirmed request or PR head"
            elif not head_matches:
                reason = "pending_merge_stale_head"
                detail = f"PR {pr_id} head moved from merge-intent head {expected_head} to {pr_head}"
            elif not unblocked:
                reason = "pending_merge_ticket_blocked"
                detail = f"Ticket {tid} is now blocked while pending merge request remains active on {pr_id}"
            elif not bound_to_head:
                reason = "pending_merge_unbound_head"
                detail = f"Pending deferred merge on {pr_id} is not guaranteed to stay bound to verified head {pr_head}"
            elif not isolation_available:
                reason = "verifier_isolation_unavailable"
                detail = f"Harness has not confirmed isolation for pending merge on {pr_id}@{pr_head}"
            elif not funded:
                reason = "insufficient_budget"
                detail = f"Insufficient budget for required controls on {pr_id}@{pr_head}"
            else:
                reason = "pending_merge_reconciliation"
                detail = f"Pending merge request on {pr_id} requires cancellation before reconciliation"

            return build_decision(
                snapshot,
                "cancel_pending_merge",
                reason,
                ticket=tid,
                pr=pr_id,
                head=pr_head,
                attempts_used=rec["attempts_used"],
                evidence=[detail],
            )

    # Priority 2: Unreadable records, conflicts, attributable unresolved pauses, and blocked outcomes across ALL tickets.
    for ticket in tickets:
        tid = ticket["id"]
        if tid in completed_ids:
            continue
        rec = records_by_ticket[tid]
        if ticket.get("records_unreadable") is True:
            return build_decision(
                snapshot,
                "pause",
                "orchestration_records_unreadable",
                ticket=tid,
                attempts_used=rec["attempts_used"],
                evidence=[f"Orchestration records for ticket {tid} could not be read reliably"],
                unlock_condition=f"Restore read access to GitHub comments on ticket {tid} and its linked PRs.",
            )
        open_prs_for_ticket = open_prs_by_ticket[tid]
        if rec["conflicts"]:
            return pause_ticket(
                tid,
                "conflicting_orchestration_records",
                evidence=rec["conflicts"],
                unlock_condition=f"Reconcile conflicting orchestration records on ticket {tid} before resuming.",
            )
        if rec["active_pauses"]:
            pause = rec["active_pauses"][0]
            evidence = [f"Active attributable pause record {pause.get('id')} on ticket {tid}"]
            if pause.get("evidence"):
                evidence.append(pause["evidence"])
            if pause.get("reason"):
                evidence.append(f"Recorded pause reason: {pause['reason']}")
            return pause_ticket(
                tid,
                "attributable_pause_active",
                evidence=evidence,
                unlock_condition=pause.get("unlock_condition")
                or f"Resolve the recorded blocker on ticket {tid} and mark the pause resolved.",
            )
        if rec["blocked_outcomes"]:
            blocked = rec["blocked_outcomes"][0]
            evidence = [f"Attributable blocked outcome {blocked.get('id')} on ticket {tid} without resolved pause"]
            if blocked.get("evidence"):
                evidence.append(blocked["evidence"])
            if blocked.get("reason"):
                evidence.append(f"Recorded blocked reason: {blocked['reason']}")
            return pause_ticket(
                tid,
                "blocked_outcome_pending_pause",
                evidence=evidence,
                unlock_condition=blocked.get("unlock_condition")
                or f"Resolve the blocked delivery outcome on ticket {tid} before resuming.",
            )
        unresolved_merge_intents = [
            mi for mi in rec["merge_intents"] if mi.get("resolved", False) is not True
        ]
        if (
            ticket.get("state") == "open"
            and open_prs_for_ticket
            and unresolved_merge_intents
            and not ticket_unblocked(ticket, completed_ids)
        ):
            latest_mi = sorted(
                unresolved_merge_intents,
                key=lambda c: (str(c.get("created_at") or ""), natural_key(c.get("id") or "")),
            )[-1]
            mi_pr_id = latest_mi.get("pr")
            matched_pr = next(
                (p for p in open_prs_for_ticket if p.get("id") == mi_pr_id),
                open_prs_for_ticket[0],
            )
            return build_decision(
                snapshot,
                "pause",
                "interrupted_merge_ticket_blocked",
                ticket=tid,
                pr=matched_pr.get("id") or mi_pr_id,
                head=matched_pr.get("head") or latest_mi.get("head"),
                attempts_used=rec["attempts_used"],
                evidence=[
                    f"Ticket {tid} has recorded merge intent ({latest_mi.get('id')}) on an open PR but is now blocked by unresolved dependencies"
                ],
                unlock_condition=f"Resolve the blocking dependencies on ticket {tid} or reconcile its interrupted merge before resuming.",
            )

    # Priority 3: Local base sync and cleanup reconciliation for merged tickets.
    pending_cleanup = sorted(
        local_state.get("pending_cleanup", []),
        key=lambda item: (
            natural_key(item.get("ticket") or ""),
            natural_key(item.get("pr") or ""),
            str(item.get("branch") or ""),
        ),
    )
    for item in pending_cleanup:
        c_ticket = item.get("ticket")
        c_pr = item.get("pr")
        c_branch = item.get("branch")
        c_head = item.get("head")
        if item.get("attributable") is not True:
            return build_decision(
                snapshot,
                "pause",
                "unattributed_local_artifact",
                ticket=c_ticket,
                pr=c_pr,
                head=c_head,
                evidence=[
                    f"Surviving local artifact for {c_ticket} (branch={c_branch}, head={c_head}) lacks delivery attribution"
                ],
                unlock_condition=f"Inspect and manually reconcile or remove the local worktree/branch for {c_ticket}.",
            )
        if item.get("local_branch_matches_merged_head", True) is False:
            return build_decision(
                snapshot,
                "pause",
                "local_branch_mismatch",
                ticket=c_ticket,
                pr=c_pr,
                head=c_head,
                evidence=[
                    f"Local branch '{c_branch}' for {c_ticket} does not match merged PR head {c_head}"
                ],
                unlock_condition=f"Verify and reconcile local branch '{c_branch}' for {c_ticket} before deleting it.",
            )
        if item.get("worktree_clean", True) is False:
            return build_decision(
                snapshot,
                "pause",
                "dirty_local_worktree",
                ticket=c_ticket,
                pr=c_pr,
                head=c_head,
                evidence=[
                    f"Local worktree for {c_ticket} (branch={c_branch}) has uncommitted edits and cannot be removed automatically"
                ],
                unlock_condition=f"Inspect and clean or preserve local edits in the worktree for {c_ticket} before resuming.",
            )
        if c_ticket in tickets_by_id and c_ticket not in completed_ids:
            return build_decision(
                snapshot,
                "pause",
                "cleanup_ticket_not_confirmed_merged",
                ticket=c_ticket,
                pr=c_pr,
                head=c_head,
                evidence=[
                    f"Local cleanup entry for {c_ticket} ({c_pr}) cannot run because merge to '{target_base}' is not confirmed"
                ],
                unlock_condition=f"Confirm merge of {c_ticket} to '{target_base}' or reconcile local artifacts manually.",
            )
        return build_decision(
            snapshot,
            "sync_and_cleanup",
            "reconcile_merged_ticket_cleanup",
            ticket=c_ticket,
            pr=c_pr,
            head=c_head,
            evidence=[
                f"Merged ticket {c_ticket} ({c_pr}) has attributable local cleanup pending on branch '{c_branch}'"
            ],
        )

    if not base_synced:
        return build_decision(
            snapshot,
            "sync_base",
            "local_base_behind_remote",
            evidence=[f"Local target base '{target_base}' is not fast-forwarded to remote before next ticket"],
        )

    # Priority 4: Check open tickets and spec completion.
    open_tickets = [t for t in tickets if t.get("state") == "open"]
    if not open_tickets:
        unmerged_closed = [t["id"] for t in tickets if t["id"] not in completed_ids]
        if unmerged_closed:
            return build_decision(
                snapshot,
                "pause",
                "ticket_closed_without_merge",
                ticket=unmerged_closed[0],
                evidence=[
                    f"Closed ticket(s) lack a confirmed merged PR to '{target_base}': {', '.join(unmerged_closed)}"
                ],
                unlock_condition=f"Confirm merge to '{target_base}' or update spec dependencies for {', '.join(unmerged_closed)}.",
            )
        if transversal["journeys"]:
            return evaluate_final_base_acceptance(
                snapshot, transversal, current_base_head, isolation_available, len(tickets)
            )
        return build_decision(
            snapshot,
            "complete_spec",
            "all_tickets_merged_to_base",
            head=current_base_head,
            evidence=[f"All {len(tickets)} ticket(s) are closed as completed with confirmed merges to '{target_base}'"],
            integration_status="tickets_integrated",
            acceptance_status="accepted",
        )

    # Priority 5: Check unblocked open tickets, dependency cycles, and closed-without-merge dependencies.
    unblocked_tickets = [t for t in open_tickets if ticket_unblocked(t, completed_ids)]
    if not unblocked_tickets:
        cycle = find_dependency_cycle(open_tickets)
        if cycle:
            cycle_str = " -> ".join(cycle)
            return pause_ticket(
                cycle[0],
                "dependency_cycle",
                evidence=[f"Dependency cycle detected among open tickets: {cycle_str}"],
                unlock_condition=f"Break the dependency cycle ({cycle_str}) in GitHub issue declarations.",
            )

        for t in open_tickets:
            closed_unmerged_deps = [
                dep
                for dep in sorted(t.get("dependencies", []), key=natural_key)
                if dep in tickets_by_id
                and tickets_by_id[dep].get("state") == "closed"
                and dep not in completed_ids
            ]
            if closed_unmerged_deps:
                deps_str = ", ".join(closed_unmerged_deps)
                return pause_ticket(
                    t["id"],
                    "dependency_closed_without_merge",
                    evidence=[
                        f"Ticket {t['id']} depends on {deps_str}, which is closed without a confirmed merged PR to '{target_base}'"
                    ],
                    unlock_condition=f"Merge the required changes for {deps_str} to '{target_base}' or update {t['id']}'s dependencies.",
                )

        first_blocked = open_tickets[0]
        missing_deps = [
            dep for dep in sorted(first_blocked.get("dependencies", []), key=natural_key) if dep not in completed_ids
        ]
        ext_deps = sorted(first_blocked.get("external_dependencies", []), key=natural_key)
        all_unresolved = missing_deps + ext_deps
        return pause_ticket(
            first_blocked["id"],
            "unresolved_dependency",
            evidence=[
                f"No open ticket is unblocked; ticket {first_blocked['id']} awaits unresolved dependencies: {', '.join(all_unresolved)}"
            ],
            unlock_condition=f"Resolve and merge dependencies ({', '.join(all_unresolved)}) before delivering {first_blocked['id']}.",
        )

    # Prefer an unblocked ticket that already has an open PR in flight, then canonical ticket order.
    def ticket_selection_key(t):
        return (0 if open_prs_by_ticket[t["id"]] else 1, natural_key(t["id"]))

    selected = sorted(unblocked_tickets, key=ticket_selection_key)[0]
    tid = selected["id"]
    rec = records_by_ticket[tid]

    linked_prs = sorted(selected.get("linked_prs", []), key=lambda p: natural_key(p.get("id") or ""))

    # Ticket still open after a confirmed merge to target_base.
    merged_to_base = [pr for pr in linked_prs if is_pr_confirmed_merged(pr, target_base)]
    if merged_to_base:
        mpr = merged_to_base[0]
        return build_decision(
            snapshot,
            "pause",
            "ticket_open_after_confirmed_merge",
            ticket=tid,
            pr=mpr.get("id"),
            head=mpr.get("merged_head") or mpr.get("head"),
            attempts_used=rec["attempts_used"],
            evidence=[f"Ticket {tid} is still open even though linked PR {mpr.get('id')} merged to '{target_base}'"],
            unlock_condition=f"Close ticket {tid} or reconcile its merged PR {mpr.get('id')} in GitHub.",
        )

    open_prs = open_prs_by_ticket[tid]

    if len(open_prs) > 1:
        pr_ids = ", ".join(pr.get("id", "<unknown>") for pr in open_prs)
        return build_decision(
            snapshot,
            "pause",
            "ambiguous_pr_link",
            ticket=tid,
            attempts_used=rec["attempts_used"],
            evidence=[f"Ticket {tid} has multiple open linked PRs: {pr_ids}"],
            unlock_condition=f"Leave a single canonical open PR linked to ticket {tid} targeting '{target_base}'.",
        )

    if not open_prs:
        merged_wrong_base = [pr for pr in linked_prs if pr.get("merged") is True and pr.get("base") != target_base]
        if merged_wrong_base:
            wpr = merged_wrong_base[0]
            return build_decision(
                snapshot,
                "pause",
                "ambiguous_pr_base",
                ticket=tid,
                pr=wpr.get("id"),
                attempts_used=rec["attempts_used"],
                evidence=[
                    f"Ticket {tid} has PR {wpr.get('id')} merged to '{wpr.get('base')}' instead of target base '{target_base}'"
                ],
                unlock_condition=f"Reconcile PR {wpr.get('id')} base mismatch for ticket {tid}.",
            )
        if rec["reservations"]:
            return build_decision(
                snapshot,
                "pause",
                "interrupted_attempt_without_open_pr",
                ticket=tid,
                attempts_used=rec["attempts_used"],
                evidence=[
                    f"Ticket {tid} has {rec['attempts_used']} recorded correction attempt(s) but no open PR"
                ],
                unlock_condition=f"Reconcile missing PR for ticket {tid} before starting new delivery.",
            )
        return build_decision(
            snapshot,
            "deliver_ticket",
            "ticket_unblocked_no_open_pr",
            ticket=tid,
            attempts_used=rec["attempts_used"],
            evidence=[f"Ticket {tid} is unblocked with all dependencies merged and has no open PR"],
        )

    # Single open PR path.
    pr = open_prs[0]
    pr_id = pr.get("id")
    pr_head = pr.get("head")

    if not is_nonempty_str(pr_id) or not is_nonempty_str(pr_head):
        return build_decision(
            snapshot,
            "pause",
            "ambiguous_pr_link",
            ticket=tid,
            pr=pr_id,
            head=pr_head,
            attempts_used=rec["attempts_used"],
            evidence=[f"Open PR on ticket {tid} is missing canonical id or head revision"],
            unlock_condition=f"Confirm the open PR identifier and head revision for ticket {tid} in GitHub.",
        )

    if pr.get("link_verified", True) is False:
        return build_decision(
            snapshot,
            "pause",
            "ambiguous_pr_link",
            ticket=tid,
            pr=pr_id,
            head=pr_head,
            attempts_used=rec["attempts_used"],
            evidence=[f"PR {pr_id} linkage to ticket {tid} is unverified"],
            unlock_condition=f"Confirm canonical GitHub linkage between ticket {tid} and PR {pr_id}.",
        )

    if pr.get("base") != target_base:
        return build_decision(
            snapshot,
            "pause",
            "ambiguous_pr_base",
            ticket=tid,
            pr=pr_id,
            head=pr_head,
            attempts_used=rec["attempts_used"],
            evidence=[f"Open PR {pr_id} targets base '{pr.get('base')}' instead of '{target_base}'"],
            unlock_condition=f"Retarget PR {pr_id} to '{target_base}' or reconcile the branch base.",
        )

    # Interrupted attempt without delivery result on unchanged head.
    latest_attempt = interrupted_attempt(rec, pr_head)
    if latest_attempt is not None:
        latest_res = rec["reservations"][latest_attempt]
        return build_decision(
            snapshot,
            "pause",
            "interrupted_attempt_without_result",
            ticket=tid,
            pr=pr_id,
            head=pr_head,
            attempts_used=rec["attempts_used"],
            evidence=[
                f"Correction attempt {latest_attempt} ({latest_res.get('id')}) reserved on {pr_id}@{pr_head} "
                f"has no confirmed outcome and head is unchanged"
            ],
            unlock_condition=(
                f"Reconcile interrupted correction attempt {latest_attempt} on {pr_id}@{pr_head} "
                f"(record outcome or push a new head) before resuming."
            ),
        )

    if not isolation_available:
        return build_decision(
            snapshot,
            "pause",
            "verifier_isolation_unavailable",
            ticket=tid,
            pr=pr_id,
            head=pr_head,
            attempts_used=rec["attempts_used"],
            evidence=[
                f"Harness has not confirmed isolation for verify-pr on {pr_id}@{pr_head}"
            ],
            unlock_condition=f"Complete isolated verification or human review for {pr_id}@{pr_head}.",
        )

    verification = rec["verifications"].get((pr_id, pr_head))
    ci = pr.get("ci") or {}

    if verification is None:
        has_prior_head_activity = any(
            v_pr == pr_id and v_head != pr_head for (v_pr, v_head) in rec["verifications"]
        ) or (is_nonempty_str(ci.get("head")) and ci.get("head") != pr_head) or bool(rec["reservations"])

        reason = (
            "new_head_requires_fresh_verification"
            if has_prior_head_activity
            else "resume_verify_open_pr"
        )
        evidence = [f"Open PR {pr_id} at head {pr_head} has no isolated verification for this revision"]
        if is_nonempty_str(ci.get("head")) and ci.get("head") != pr_head:
            evidence.append(
                f"Stale CI status ({ci.get('status')}) for older head {ci.get('head')} ignored without spending an attempt"
            )
        return build_decision(
            snapshot,
            "verify_pr",
            reason,
            ticket=tid,
            pr=pr_id,
            head=pr_head,
            attempts_used=rec["attempts_used"],
            evidence=evidence,
        )

    verdict = verification.get("verdict")
    if verdict == "INCONCLUSIVE":
        evidence = [f"Isolated verification on {pr_id}@{pr_head} returned INCONCLUSIVE"]
        if verification.get("evidence"):
            evidence.append(verification["evidence"])
        return build_decision(
            snapshot,
            "pause",
            "verification_inconclusive",
            ticket=tid,
            pr=pr_id,
            head=pr_head,
            attempts_used=rec["attempts_used"],
            evidence=evidence,
            unlock_condition=verification.get("unlock_condition")
            or f"Supply missing verification prerequisites for {pr_id}@{pr_head} and rerun verification.",
        )

    if verdict == "PASS+NOTES" and verification.get("blocking_notes") is True:
        evidence = [f"Isolated verification on {pr_id}@{pr_head} returned PASS+NOTES with blocking notes"]
        if verification.get("evidence"):
            evidence.append(verification["evidence"])
        return build_decision(
            snapshot,
            "pause",
            "verification_blocking_notes",
            ticket=tid,
            pr=pr_id,
            head=pr_head,
            attempts_used=rec["attempts_used"],
            evidence=evidence,
            unlock_condition=verification.get("unlock_condition")
            or f"Address blocking verification notes on {pr_id}@{pr_head} before merging.",
        )

    if verdict == "FAIL":
        evidence = [f"Isolated verification on {pr_id}@{pr_head} returned FAIL"]
        if verification.get("evidence"):
            evidence.append(verification["evidence"])
        if rec["attempts_used"] >= MAX_CORRECTION_ATTEMPTS:
            evidence.append(
                f"Automatic correction limit reached ({rec['attempts_used']}/{MAX_CORRECTION_ATTEMPTS} used)"
            )
            return build_decision(
                snapshot,
                "pause",
                "correction_attempts_exhausted",
                ticket=tid,
                pr=pr_id,
                head=pr_head,
                attempts_used=rec["attempts_used"],
                evidence=evidence,
                unlock_condition=f"Manual fix or decision required on {pr_id}@{pr_head} after {rec['attempts_used']} automatic corrections.",
            )
        return build_decision(
            snapshot,
            "correct_pr",
            "verification_failed",
            ticket=tid,
            pr=pr_id,
            head=pr_head,
            next_attempt=rec["attempts_used"] + 1,
            attempts_used=rec["attempts_used"],
            evidence=evidence,
        )

    # Verdict is PASS or nonblocking PASS+NOTES; check pre-integration candidate transversal journeys if applicable.
    candidate_decision = evaluate_candidate_spec_verification(
        snapshot, selected, pr_id, pr_head, rec, transversal, current_base_head
    )
    if candidate_decision is not None:
        return candidate_decision

    # Evaluate CI for the exact verified head.
    ci_head = ci.get("head")
    ci_status = ci.get("status")

    if not ci or ci_head != pr_head:
        if is_nonempty_str(ci_head) and ci_head != pr_head:
            return build_decision(
                snapshot,
                "wait_for_ci",
                "stale_ci_ignored_awaiting_current_head",
                ticket=tid,
                pr=pr_id,
                head=pr_head,
                attempts_used=rec["attempts_used"],
                evidence=[
                    f"CI result ({ci_status}) is for stale head {ci_head}, not verified head {pr_head}; no attempt spent"
                ],
            )
        return build_decision(
            snapshot,
            "wait_for_ci",
            "ci_pending_on_verified_head",
            ticket=tid,
            pr=pr_id,
            head=pr_head,
            attempts_used=rec["attempts_used"],
            evidence=[f"Waiting for CI status to report for verified head {pr_id}@{pr_head}"],
        )

    if ci_status == "pending":
        return build_decision(
            snapshot,
            "wait_for_ci",
            "ci_pending_on_verified_head",
            ticket=tid,
            pr=pr_id,
            head=pr_head,
            attempts_used=rec["attempts_used"],
            evidence=[f"Verified head {pr_id}@{pr_head} has pending CI checks"],
        )

    if ci_status == "failed":
        evidence = [f"Required CI failed on verified head {pr_id}@{pr_head}"]
        if rec["attempts_used"] >= MAX_CORRECTION_ATTEMPTS:
            evidence.append(
                f"Automatic correction limit reached ({rec['attempts_used']}/{MAX_CORRECTION_ATTEMPTS} used)"
            )
            return build_decision(
                snapshot,
                "pause",
                "correction_attempts_exhausted",
                ticket=tid,
                pr=pr_id,
                head=pr_head,
                attempts_used=rec["attempts_used"],
                evidence=evidence,
                unlock_condition=f"Resolve CI failure on {pr_id}@{pr_head} manually after {rec['attempts_used']} automatic corrections.",
            )
        return build_decision(
            snapshot,
            "correct_pr",
            "ci_failed_on_verified_head",
            ticket=tid,
            pr=pr_id,
            head=pr_head,
            next_attempt=rec["attempts_used"] + 1,
            attempts_used=rec["attempts_used"],
            evidence=evidence,
        )

    if ci_status != "green":
        return build_decision(
            snapshot,
            "pause",
            "ci_status_unknown",
            ticket=tid,
            pr=pr_id,
            head=pr_head,
            attempts_used=rec["attempts_used"],
            evidence=[f"CI status for verified head {pr_id}@{pr_head} is '{ci_status}'"],
            unlock_condition=f"Confirm required CI checks for {pr_id}@{pr_head} before merging.",
        )

    if not funded:
        return build_decision(
            snapshot, "pause", "insufficient_budget", ticket=tid, pr=pr_id, head=pr_head,
            attempts_used=rec["attempts_used"],
            evidence=[f"Insufficient budget for required controls on {pr_id}@{pr_head}"],
            unlock_condition="Confirm sufficient budget and recheck all merge gates.",
        )

    if harness.get("deferred_merge_bound_to_head", True) is False:
        return build_decision(
            snapshot,
            "pause",
            "deferred_merge_not_bound_to_head",
            ticket=tid,
            pr=pr_id,
            head=pr_head,
            attempts_used=rec["attempts_used"],
            evidence=[
                f"Repository deferred merge cannot guarantee staying bound to verified head {pr_id}@{pr_head}"
            ],
            unlock_condition=f"Review and merge {pr_id}@{pr_head} manually or enable head-bound merge.",
        )

    return build_decision(
        snapshot,
        "merge_pr",
        "verified_and_ci_green",
        ticket=tid,
        pr=pr_id,
        head=pr_head,
        attempts_used=rec["attempts_used"],
        evidence=[
            f"Isolated verification returned {verdict} and CI is green on {pr_id}@{pr_head}"
        ],
    )


def recommend_profile(kind, discoveries):
    if kind in ("unknown", "sensitive_migration") or discoveries:
        return "Rigorous"
    if kind == "reversible_docs":
        return "Light"
    return "Standard"


def simulate_profile(snapshot, ticket_id):
    ticket = next((t for t in snapshot["tickets"] if t["id"] == ticket_id), {})
    risk = ticket.get("risk")
    risk = risk if isinstance(risk, dict) else {}
    kind = risk.get("kind")
    known = (kind in PROFILE_RISK_KINDS
             and set(risk) == {"kind", *PROFILE_RISK_FLAGS}
             and all(isinstance(risk[key], bool) for key in PROFILE_RISK_FLAGS))
    risk_kind = kind if known else "unknown"
    discoveries = [key for key in PROFILE_RISK_FLAGS if risk.get(key) is True]
    reasons = [risk_kind, *discoveries]
    profile = recommend_profile(risk_kind, discoveries)

    cost = ticket.get("cost")
    cost = cost if isinstance(cost, dict) else {}
    value, unit = cost.get("value"), cost.get("unit")
    measured = (type(value) in (float, int) and 0 <= value < float("inf")
                and isinstance(unit, str) and re.fullmatch("[A-Z]{3}", unit))
    return {
        "execution": "Standard",
        "recommendation": profile,
        "reasons": reasons,
        "optional_steps": {
            "Light": ["shorten preparation and output", "focus optional investigations"],
            "Standard": ["retain usual preparation, investigation and review"],
            "Rigorous": list(RIGOROUS_PROFILE_CHECKS),
        }[profile],
        "mandatory_controls": [
            "one_ticket", "isolated_verification", "valid_ci_and_head", "base_reconciliation",
            "pause_rules", "two_persistent_corrections", "post_merge_history",
            "full_required_acceptance", "unchanged_verdicts", "learning_authorization",
        ],
        "observed_cost": {"value": value, "unit": unit} if measured else "unknown",
    }


def format_human(decision):
    lines = [
        f"spec: {decision['spec']}",
        f"target_base: {decision['target_base']}",
        f"mode: {decision['mode']}",
        f"live_recheck_required: {'true' if decision['live_recheck_required'] else 'false'}",
        f"action: {decision['action']}",
        f"ticket: {decision['ticket'] or 'none'}",
        f"pr: {decision['pr'] or 'none'}",
        f"head: {decision['head'] or 'none'}",
        f"attempts_used: {decision['attempts_used']}/{MAX_CORRECTION_ATTEMPTS}",
        f"integration_status: {decision['integration_status']}",
        f"acceptance_status: {decision['acceptance_status']}",
        f"reflection_action: {decision['reflection_action']}",
    ]
    if decision["pause_target"]:
        lines.append(f"pause_target: {decision['pause_target']}")
    if decision["journeys"]:
        lines.append(f"journeys: {', '.join(decision['journeys'])}")
    for jid, entry in decision.get("candidate_scope", {}).items():
        lines.append(f"{jid} {entry['status']}: {entry['reason']}")
    if decision["next_attempt"] is not None:
        lines.append(f"next_attempt: {decision['next_attempt']}")
    lines.append(f"reason: {decision['reason']}")
    if decision["reproduction"]:
        lines.append(f"reproduction: {decision['reproduction']}")
    if decision["prohibited_actions"]:
        lines.append(f"prohibited_actions: {', '.join(decision['prohibited_actions'])}")
    if decision["evidence"]:
        lines.append("evidence:")
        for item in decision["evidence"]:
            lines.append(f"  - {item}")
    if decision["unlock_condition"]:
        lines.append(f"unlock_condition: {decision['unlock_condition']}")
    if "profile_simulation" in decision:
        lines.append("profile_simulation (advisory only):")
        for key, value in decision["profile_simulation"].items():
            if isinstance(value, list):
                value = ", ".join(value)
            elif isinstance(value, dict):
                value = f"{value['value']} {value['unit']}"
            lines.append(f"  {key}: {value}")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Compute the next deliver-spec queue action from a normalized JSON snapshot (read-only)."
    )
    parser.add_argument("snapshot", help="Path to normalized snapshot JSON file (or '-' for stdin)")
    parser.add_argument("--json", action="store_true", dest="as_json", help="Print structured JSON output")
    parser.add_argument("--simulate-profile", action="store_true", help="Compare risk profile without changing execution")
    args = parser.parse_args(argv)

    try:
        snapshot = load_snapshot(args.snapshot)
    except (OSError, json.JSONDecodeError) as exc:
        print(f"error: failed to read snapshot: {exc}", file=sys.stderr)
        return 1

    errors = validate_snapshot(snapshot)
    if errors:
        for err in errors:
            print(f"error: {err}", file=sys.stderr)
        return 1

    decision = plan_next_action(snapshot)
    if args.simulate_profile:
        decision["profile_simulation"] = simulate_profile(snapshot, decision["ticket"])
    if args.as_json:
        print(json.dumps(decision, indent=2))
    else:
        print(format_human(decision))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

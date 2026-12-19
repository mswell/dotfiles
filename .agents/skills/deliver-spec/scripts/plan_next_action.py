"""Plan the next deliver-spec queue action in deterministic read-only mode."""

import argparse
import json
from pathlib import Path
import re
import sys


MAX_CORRECTION_ATTEMPTS = 2
VALID_VERDICTS = ("PASS", "PASS+NOTES", "FAIL", "INCONCLUSIVE")
VALID_CI_STATUSES = ("green", "pending", "failed", "unknown")


def is_nonempty_str(value):
    return isinstance(value, str) and bool(value.strip())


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

    return errors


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
):
    clean_evidence = sorted(set(str(item) for item in (evidence or []) if item))
    return {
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
        if c_pr is not None and linked_pr_ids and c_pr not in linked_pr_ids:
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
    verifications = {}
    delivery_outcomes = {}
    merge_intents = []
    active_pauses = []
    blocked_outcomes = []
    max_attempt = 0

    for c in comments:
        kind = c.get("kind")
        cid = c.get("id", "<no-id>")

        if kind == "merge_intent":
            merge_intents.append(c)

        elif kind == "pause":
            if c.get("resolved", False) is not True:
                active_pauses.append(c)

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

        elif kind == "correction_reservation":
            attempt = c.get("attempt")
            if not isinstance(attempt, int) or isinstance(attempt, bool) or attempt < 1 or attempt > MAX_CORRECTION_ATTEMPTS:
                conflicts.append(
                    f"Invalid correction_reservation attempt '{attempt}' on ticket {ticket['id']} ({cid})"
                )
                continue
            max_attempt = max(max_attempt, attempt)
            if attempt in reservations:
                prev = reservations[attempt]
                if prev.get("input_head") != c.get("input_head") or prev.get("pr") != c.get("pr"):
                    conflicts.append(
                        f"Conflicting correction_reservation for attempt {attempt} on ticket {ticket['id']}: "
                        f"{prev.get('id')} vs {cid}"
                    )
            else:
                reservations[attempt] = c

        elif kind == "correction_outcome":
            attempt = c.get("attempt")
            if not isinstance(attempt, int) or isinstance(attempt, bool) or attempt < 1 or attempt > MAX_CORRECTION_ATTEMPTS:
                conflicts.append(
                    f"Invalid correction_outcome attempt '{attempt}' on ticket {ticket['id']} ({cid})"
                )
                continue
            max_attempt = max(max_attempt, attempt)
            if attempt in outcomes:
                prev = outcomes[attempt]
                if (
                    prev.get("disposition") != c.get("disposition")
                    or prev.get("resulting_head") != c.get("resulting_head")
                    or prev.get("pr") != c.get("pr")
                ):
                    conflicts.append(
                        f"Conflicting correction_outcome for attempt {attempt} on ticket {ticket['id']}: "
                        f"{prev.get('id')} vs {cid}"
                    )
            else:
                outcomes[attempt] = c
            if c.get("disposition") == "blocked" and c.get("resolved", False) is not True:
                blocked_outcomes.append(c)

        elif kind == "verification":
            verdict = c.get("verdict")
            if verdict not in VALID_VERDICTS:
                conflicts.append(
                    f"Invalid verification verdict '{verdict}' on ticket {ticket['id']} ({cid})"
                )
                continue
            if c.get("verifier_isolated", True) is not True:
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

    for attempt, outcome in sorted(outcomes.items()):
        if attempt not in reservations:
            conflicts.append(
                f"correction_outcome for attempt {attempt} on ticket {ticket['id']} has no matching reservation"
            )

    for pause in active_pauses:
        p_attempts = pause.get("attempts_used")
        if isinstance(p_attempts, int) and not isinstance(p_attempts, bool) and p_attempts < max_attempt:
            conflicts.append(
                f"Pause comment {pause.get('id')} reports attempts_used={p_attempts} "
                f"but recorded reservations show {max_attempt}"
            )

    return {
        "comments": comments,
        "conflicts": sorted(set(conflicts)),
        "reservations": reservations,
        "outcomes": outcomes,
        "verifications": verifications,
        "merge_intents": merge_intents,
        "active_pauses": active_pauses,
        "blocked_outcomes": blocked_outcomes,
        "attempts_used": max_attempt,
    }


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


def plan_next_action(snapshot):
    target_base = snapshot["target_base"]
    harness = snapshot.get("harness") or {}
    local_state = snapshot.get("local_state") or {}

    tickets = sorted(snapshot.get("tickets", []), key=lambda t: natural_key(t["id"]))
    tickets_by_id = {t["id"]: t for t in tickets}
    completed_ids = {t["id"] for t in tickets if is_ticket_completed(t, target_base)}
    records_by_ticket = {t["id"]: analyze_records(snapshot, t) for t in tickets}

    if snapshot.get("records_unreadable") is True:
        return build_decision(
            snapshot,
            "pause",
            "orchestration_records_unreadable",
            evidence=["Orchestration records could not be read reliably from GitHub"],
            unlock_condition="Restore read access to GitHub spec, ticket, and PR comments before resuming.",
        )

    # Priority 1: Pending merge / merge queue reconciliation across ALL tickets (even blocked ones).
    for ticket in tickets:
        tid = ticket["id"]
        rec = records_by_ticket[tid]
        open_prs = sorted(
            [pr for pr in ticket.get("linked_prs", []) if pr.get("state") == "open" and not pr.get("merged")],
            key=lambda p: natural_key(p.get("id") or ""),
        )
        for pr in open_prs:
            mr = pr.get("merge_request") or {}
            if mr.get("pending") is not True:
                continue
            pr_id = pr.get("id")
            pr_head = pr.get("head")
            expected_head = mr.get("expected_head")
            matching_intents = sorted(
                [mi for mi in rec["merge_intents"] if mi.get("pr") == pr_id],
                key=lambda c: (
                    str(c.get("created_at") or ""),
                    natural_key(c.get("id") or ""),
                ),
            )
            if expected_head is None and matching_intents:
                expected_head = matching_intents[-1].get("head")

            if mr.get("attributable") is False:
                attributable = False
            elif mr.get("attributable") is True or bool(matching_intents):
                attributable = True
            else:
                attributable = False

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
            ci = pr.get("ci") or {}
            ci_green_current = ci.get("head") == pr_head and ci.get("status") == "green"
            bound_to_head = mr.get("bound_to_head", True) is not False and harness.get("deferred_merge_bound_to_head", True) is not False
            head_matches = expected_head is not None and expected_head == pr_head

            if (
                attributable
                and unblocked
                and pr_valid_for_base
                and ticket.get("records_unreadable") is not True
                and not rec["active_pauses"]
                and not rec["blocked_outcomes"]
                and not rec["conflicts"]
                and head_matches
                and bound_to_head
                and verified_ok
                and ci_green_current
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

            if mr.get("cancelable", True) is False:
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

            if not head_matches:
                reason = "pending_merge_stale_head"
                detail = f"PR {pr_id} head moved from merge-intent head {expected_head} to {pr_head}"
            elif not unblocked:
                reason = "pending_merge_ticket_blocked"
                detail = f"Ticket {tid} is now blocked while pending merge request remains active on {pr_id}"
            elif not bound_to_head:
                reason = "pending_merge_unbound_head"
                detail = f"Pending deferred merge on {pr_id} is not guaranteed to stay bound to verified head {pr_head}"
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
        if rec["conflicts"]:
            return build_decision(
                snapshot,
                "pause",
                "conflicting_orchestration_records",
                ticket=tid,
                pr=rec["comments"][0].get("pr") if rec["comments"] else None,
                attempts_used=rec["attempts_used"],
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
            return build_decision(
                snapshot,
                "pause",
                "attributable_pause_active",
                ticket=tid,
                pr=pause.get("pr"),
                head=pause.get("head"),
                attempts_used=rec["attempts_used"],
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
            return build_decision(
                snapshot,
                "pause",
                "blocked_outcome_pending_pause",
                ticket=tid,
                pr=blocked.get("pr"),
                head=blocked.get("head") or blocked.get("input_head"),
                attempts_used=rec["attempts_used"],
                evidence=evidence,
                unlock_condition=blocked.get("unlock_condition")
                or f"Resolve the blocked delivery outcome on ticket {tid} before resuming.",
            )
        open_prs_for_ticket = sorted(
            [pr for pr in ticket.get("linked_prs", []) if pr.get("state") == "open" and not pr.get("merged")],
            key=lambda p: natural_key(p.get("id") or ""),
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

    if local_state.get("base_synced_to_remote", True) is False:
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
        return build_decision(
            snapshot,
            "complete_spec",
            "all_tickets_merged_to_base",
            evidence=[f"All {len(tickets)} ticket(s) are closed as completed with confirmed merges to '{target_base}'"],
        )

    # Priority 5: Check unblocked open tickets, dependency cycles, and closed-without-merge dependencies.
    unblocked_tickets = [t for t in open_tickets if ticket_unblocked(t, completed_ids)]
    if not unblocked_tickets:
        cycle = find_dependency_cycle(open_tickets)
        if cycle:
            cycle_str = " -> ".join(cycle)
            return build_decision(
                snapshot,
                "pause",
                "dependency_cycle",
                ticket=cycle[0],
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
                return build_decision(
                    snapshot,
                    "pause",
                    "dependency_closed_without_merge",
                    ticket=t["id"],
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
        return build_decision(
            snapshot,
            "pause",
            "unresolved_dependency",
            ticket=first_blocked["id"],
            evidence=[
                f"No open ticket is unblocked; ticket {first_blocked['id']} awaits unresolved dependencies: {', '.join(all_unresolved)}"
            ],
            unlock_condition=f"Resolve and merge dependencies ({', '.join(all_unresolved)}) before delivering {first_blocked['id']}.",
        )

    # Prefer an unblocked ticket that already has an open PR in flight, then canonical ticket order.
    def ticket_selection_key(t):
        has_open_pr = any(
            pr.get("state") == "open" and not pr.get("merged") for pr in t.get("linked_prs", [])
        )
        return (0 if has_open_pr else 1, natural_key(t["id"]))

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

    open_prs = [pr for pr in linked_prs if pr.get("state") == "open" and not pr.get("merged")]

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
    if rec["reservations"]:
        latest_attempt = max(rec["reservations"].keys())
        latest_res = rec["reservations"][latest_attempt]
        if latest_attempt not in rec["outcomes"] and pr_head == latest_res.get("input_head"):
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

    if harness.get("verifier_isolation_available", True) is False:
        return build_decision(
            snapshot,
            "pause",
            "verifier_isolation_unavailable",
            ticket=tid,
            pr=pr_id,
            head=pr_head,
            attempts_used=rec["attempts_used"],
            evidence=[
                f"Harness cannot launch an isolated verify-pr session for {pr_id}@{pr_head}; auto-merge blocked"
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

    # Verdict is PASS or nonblocking PASS+NOTES; evaluate CI for the exact verified head.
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
    ]
    if decision["next_attempt"] is not None:
        lines.append(f"next_attempt: {decision['next_attempt']}")
    lines.append(f"reason: {decision['reason']}")
    if decision["evidence"]:
        lines.append("evidence:")
        for item in decision["evidence"]:
            lines.append(f"  - {item}")
    if decision["unlock_condition"]:
        lines.append(f"unlock_condition: {decision['unlock_condition']}")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Compute the next deliver-spec queue action from a normalized JSON snapshot (read-only)."
    )
    parser.add_argument("snapshot", help="Path to normalized snapshot JSON file (or '-' for stdin)")
    parser.add_argument("--json", action="store_true", dest="as_json", help="Print structured JSON output")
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
    if args.as_json:
        print(json.dumps(decision, indent=2))
    else:
        print(format_human(decision))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

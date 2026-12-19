"""Route deliver-spec dossier evidence to executable guards, written rules, or human decisions in read-only mode."""

import argparse
import json
from pathlib import Path
import re
import sys


VALID_RUN_STATES = ("completed", "paused")
MECHANISM_PRIORITY = (
    "api",
    "type",
    "lint",
    "test",
    "verifier",
    "written_rule",
    "human_decision",
)
STRUCTURAL_MECHANISMS = frozenset({"api", "type", "lint", "test", "verifier"})
IMPACT_RANK = {"low": 1, "medium": 2, "high": 3, "critical": 4}
DEFAULT_APPROVED_SCOPES = ("project_rule", "reusable_skill")

PROHIBITED_ACTIONS = (
    "edit_brain",
    "run_correct_plugin",
    "modify_code",
    "create_commit",
    "open_pr",
    "apply_proposals_without_authorization",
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

MECHANISM_EXPLANATIONS = {
    "api": (
        "Chosen 'api' over weaker rules or tests because narrowing the interface makes "
        "the invalid call unrepresentable at the boundary."
    ),
    "type": (
        "Chosen 'type' over runtime tests or written rules because the invariant can be "
        "enforced statically at typecheck/compile time."
    ),
    "lint": (
        "Chosen 'lint' over written rules because the defect is a repeatable static pattern "
        "that automated linting can reject before review."
    ),
    "test": (
        "Chosen 'test' over a written rule because the failure is deterministic runtime behavior "
        "that an automated test can reliably reproduce and block."
    ),
    "verifier": (
        "Chosen 'verifier' over local unit tests or written rules because the defect crosses "
        "ticket/component boundaries and requires independent end-to-end verification."
    ),
    "written_rule": (
        "Chosen 'written_rule' because this workflow convention cannot be reliably enforced "
        "by an API, type, lint, test, or automated verifier alone."
    ),
    "human_decision": (
        "Chosen 'human_decision' because the failure stems from an unresolved product, policy, "
        "or architectural trade-off that neither automated guards nor unilateral rules can decide."
    ),
}


def is_nonempty_str(value):
    return isinstance(value, str) and bool(value.strip())


def as_clean_str(value):
    return value.strip() if isinstance(value, str) else ""


def is_str_list(value, require_nonempty=False):
    if not isinstance(value, list):
        return False
    if require_nonempty and not value:
        return False
    return all(is_nonempty_str(item) for item in value)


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


def sanitize_entry(entry, hygiene):
    cleaned = {}
    for key, value in entry.items():
        if key in FORBIDDEN_PRIVATE_KEYS:
            if value not in (None, "", [], {}):
                hygiene["private_data_omitted"] = True
                hygiene["omitted_item_count"] += 1
            continue
        if isinstance(value, str):
            cleaned[key] = sanitize_text(value, hygiene)
        elif isinstance(value, list):
            cleaned[key] = [sanitize_text(item, hygiene) if isinstance(item, str) else item for item in value]
        else:
            cleaned[key] = value
    return cleaned


def has_substantive_text(value):
    if not is_nonempty_str(value):
        return False
    stripped = value.replace("[omitted-private-data]", "").strip(" ()[],;:-.")
    return bool(stripped)


def is_attributable(entry, spec, identities_set):
    if identities_set is not None:
        author = entry.get("author")
        if author not in identities_set:
            return False
    entry_spec = entry.get("spec")
    if entry_spec is not None and entry_spec != spec:
        return False
    return True


def select_mechanism(cluster_entries):
    if any(entry.get("requires_human_policy") is True for entry in cluster_entries):
        return "human_decision"

    candidates = set()
    for entry in cluster_entries:
        preventable = entry.get("preventable_by")
        if isinstance(preventable, str) and preventable in MECHANISM_PRIORITY:
            candidates.add(preventable)
        elif isinstance(preventable, list):
            for item in preventable:
                if item in MECHANISM_PRIORITY:
                    candidates.add(item)

    if candidates:
        for mech in MECHANISM_PRIORITY:
            if mech in candidates:
                return mech

    stages = {entry.get("stage") for entry in cluster_entries}
    if "pause" in stages:
        return "human_decision"
    if "spec_verification" in stages:
        return "verifier"
    if "verification" in stages:
        return "test"
    return "written_rule"


def infer_scope_kind(cluster_entries, mechanism):
    if mechanism == "human_decision":
        return "human_decision"
    explicit_scopes = {
        as_clean_str(entry.get("scope"))
        for entry in cluster_entries
        if as_clean_str(entry.get("scope")) in ("local_project", "reusable_skill")
    }
    if "reusable_skill" in explicit_scopes:
        return "reusable_skill"
    if "local_project" in explicit_scopes:
        return "local_project"
    for entry in cluster_entries:
        artifact = as_clean_str(entry.get("target_artifact"))
        if artifact.startswith("mswell/dotfiles:") or ".agents/skills/" in artifact:
            return "reusable_skill"
    return "local_project"


def infer_destination(mechanism, scope_kind):
    if mechanism == "human_decision":
        return "human_decision"
    if mechanism in STRUCTURAL_MECHANISMS:
        return "structural_proposal"
    if scope_kind == "reusable_skill":
        return "reusable_skill"
    return "project_rule"


def infer_target_artifact(cluster_entries, destination):
    for entry in cluster_entries:
        artifact = entry.get("target_artifact")
        if has_substantive_text(artifact):
            return artifact.strip()
    if destination == "reusable_skill":
        return "mswell/dotfiles:.agents/skills/deliver-spec/SKILL.md"
    if destination == "project_rule":
        return "AGENTS.md"
    if destination == "human_decision":
        return "parent-spec-decision"
    return "target-repository-implementation"


def build_rationale(mechanism, occurrence_count, revisions, max_impact):
    rev_list = ", ".join(revisions)
    if occurrence_count >= 2:
        trigger = (
            f"Recurrence ({occurrence_count} occurrences across revisions {rev_list}) "
            f"with {max_impact} impact justifies a durable guard."
        )
    else:
        trigger = (
            f"Isolated {max_impact}-impact failure on revision {rev_list} "
            f"warrants prevention without waiting for a second occurrence."
        )
    return f"{trigger} {MECHANISM_EXPLANATIONS[mechanism]}"


def first_substantive(cluster_entries, key, fallback):
    for entry in cluster_entries:
        value = entry.get(key)
        if has_substantive_text(value):
            return value.strip()
    return fallback


def route_learnings(case):
    errors = []
    if not isinstance(case, dict):
        return None, ["top-level JSON must be an object"]

    spec = case.get("spec")
    if not is_nonempty_str(spec):
        errors.append("spec: required non-empty string")

    run_state = case.get("run_state")
    if run_state not in VALID_RUN_STATES:
        errors.append(f"run_state: expected one of {VALID_RUN_STATES}")

    identities = case.get("orchestration_identities")
    if identities is None:
        identities_set = None
    elif is_str_list(identities, require_nonempty=True):
        identities_set = set(identities)
    else:
        errors.append("orchestration_identities: expected non-empty list of strings when provided")
        identities_set = set()

    invocation = case.get("invocation") or {}
    if not isinstance(invocation, dict):
        errors.append("invocation: expected object")
        invocation = {}

    partial_reflection_requested = invocation.get("partial_reflection_requested", False)
    apply_proposals_authorized = invocation.get("apply_proposals_authorized", False)
    if not isinstance(partial_reflection_requested, bool):
        errors.append("invocation.partial_reflection_requested: expected boolean")
    if not isinstance(apply_proposals_authorized, bool):
        errors.append("invocation.apply_proposals_authorized: expected boolean")

    approved_scopes_raw = invocation.get("approved_application_scopes")
    if approved_scopes_raw is None:
        approved_scopes = set(DEFAULT_APPROVED_SCOPES)
    elif is_str_list(approved_scopes_raw):
        approved_scopes = set(approved_scopes_raw)
    else:
        errors.append("invocation.approved_application_scopes: expected list of strings")
        approved_scopes = set(DEFAULT_APPROVED_SCOPES)

    raw_entries = case.get("entries")
    if raw_entries is None:
        raw_entries = case.get("dossier_entries")
    if not isinstance(raw_entries, list):
        errors.append("entries: expected list")
        return None, errors

    if errors:
        return None, errors

    hygiene = {"private_data_omitted": False, "omitted_item_count": 0}
    partial_run = run_state == "paused"
    pause_remains_in_effect = run_state == "paused"

    if apply_proposals_authorized:
        application_gate = "authorized_for_in_scope_proposals_only"
    else:
        application_gate = "approval_required"

    if run_state == "paused" and not partial_reflection_requested:
        return (
            {
                "mode": "read_only",
                "spec": spec,
                "run_state": run_state,
                "reflection_status": "skipped_paused_round",
                "partial_run": True,
                "pause_remains_in_effect": True,
                "authorization": {
                    "partial_reflection_requested": False,
                    "apply_proposals_authorized": apply_proposals_authorized,
                    "approved_application_scopes": sorted(approved_scopes),
                },
                "application_gate": application_gate,
                "external_plugins_required": False,
                "external_plugins_executed": [],
                "side_effects_executed": [],
                "prohibited_actions": list(PROHIBITED_ACTIONS),
                "hygiene": hygiene,
                "counts": {
                    "input_entries": len(raw_entries),
                    "attributable_entries": 0,
                    "ignored_unattributed": 0,
                    "deduplicated": 0,
                    "proposals": 0,
                    "insufficient_evidence": 0,
                },
                "proposals": [],
                "insufficient_evidence": [],
            },
            [],
        )

    ignored_unattributed = 0
    attributable_count = 0
    deduplicated = 0
    seen_entry_keys = set()
    insufficient_evidence = []
    clusters = {}

    for index, raw_entry in enumerate(raw_entries):
        if not isinstance(raw_entry, dict):
            insufficient_evidence.append(
                {
                    "entry_id": f"entries[{index}]",
                    "reason": "invalid_entry_object",
                    "missing_fields": ["entry"],
                }
            )
            continue

        if not is_attributable(raw_entry, spec, identities_set):
            ignored_unattributed += 1
            continue

        attributable_count += 1
        entry = sanitize_entry(raw_entry, hygiene)
        entry_id = entry.get("id") or f"entries[{index}]"
        verdict = entry.get("verdict")

        if verdict == "PASS":
            continue

        failure_class = entry.get("failure_class")
        revision = entry.get("revision") or entry.get("head")
        evidence = entry.get("evidence")

        if not has_substantive_text(failure_class):
            insufficient_evidence.append(
                {
                    "entry_id": entry_id,
                    "revision": revision,
                    "reason": "missing_failure_class",
                    "missing_fields": ["failure_class"],
                }
            )
            continue

        if not has_substantive_text(revision):
            insufficient_evidence.append(
                {
                    "entry_id": entry_id,
                    "failure_class": failure_class,
                    "reason": "missing_revision",
                    "missing_fields": ["revision"],
                }
            )
            continue

        if not has_substantive_text(evidence):
            insufficient_evidence.append(
                {
                    "entry_id": entry_id,
                    "failure_class": failure_class,
                    "revision": revision,
                    "reason": "missing_evidence",
                    "missing_fields": ["evidence"],
                }
            )
            continue

        if verdict == "INCONCLUSIVE":
            insufficient_evidence.append(
                {
                    "entry_id": entry_id,
                    "failure_class": failure_class,
                    "revision": revision,
                    "reason": "inconclusive_without_confirmed_defect",
                    "missing_fields": ["confirmed_failure_verdict"],
                }
            )
            continue

        dedup_key = (
            as_clean_str(entry.get("ticket")),
            revision.strip(),
            as_clean_str(entry.get("stage")),
            as_clean_str(verdict),
            failure_class.strip(),
            evidence.strip(),
        )
        if dedup_key in seen_entry_keys:
            deduplicated += 1
            continue
        seen_entry_keys.add(dedup_key)

        clusters.setdefault(failure_class.strip(), []).append(entry)

    proposals = []
    for idx, failure_class in enumerate(sorted(clusters.keys()), start=1):
        cluster_entries = clusters[failure_class]
        revisions = sorted({(e.get("revision") or e.get("head")).strip() for e in cluster_entries})
        distinct_occurrences = {
            (as_clean_str(e.get("ticket")), (e.get("revision") or e.get("head")).strip())
            for e in cluster_entries
        }
        occurrence_count = len(distinct_occurrences)
        tickets = sorted({as_clean_str(e.get("ticket")) for e in cluster_entries if is_nonempty_str(e.get("ticket"))})
        prs = sorted({as_clean_str(e.get("pr")) for e in cluster_entries if is_nonempty_str(e.get("pr"))})

        impacts = [e.get("impact") for e in cluster_entries if e.get("impact") in IMPACT_RANK]
        max_impact = max(impacts, key=lambda lvl: IMPACT_RANK[lvl]) if impacts else "low"
        mechanism = select_mechanism(cluster_entries)

        high_impact = max_impact in ("high", "critical")
        if occurrence_count < 2 and not high_impact:
            insufficient_evidence.append(
                {
                    "entry_id": cluster_entries[0].get("id") or failure_class,
                    "failure_class": failure_class,
                    "revisions": revisions,
                    "occurrence_count": occurrence_count,
                    "impact": max_impact,
                    "reason": (
                        "isolated_low_impact_insufficient_signal"
                        if max_impact == "low"
                        else "isolated_medium_impact_without_recurrence"
                    ),
                    "missing_fields": ["recurrence_or_high_impact"],
                }
            )
            continue

        scope_kind = infer_scope_kind(cluster_entries, mechanism)
        destination = infer_destination(mechanism, scope_kind)
        target_artifact = infer_target_artifact(cluster_entries, destination)
        if mechanism == "human_decision":
            within_approved_scope = False
        else:
            within_approved_scope = destination in approved_scopes

        if not within_approved_scope:
            proposal_status = "proposal_only"
            requires_separate_approval = True
        elif apply_proposals_authorized:
            proposal_status = "eligible_for_apply"
            requires_separate_approval = False
        else:
            proposal_status = "awaiting_approval"
            requires_separate_approval = True

        primary_evidence = cluster_entries[0]["evidence"].strip()
        failing_example = first_substantive(
            cluster_entries,
            "failing_example",
            f"Reproduce {failure_class} on revision {revisions[0]}: {primary_evidence}",
        )
        valid_control = first_substantive(
            cluster_entries,
            "valid_control",
            f"Valid control for {failure_class} passes without triggering the {mechanism} guard",
        )
        proof_of_guard = first_substantive(
            cluster_entries,
            "proof_of_guard",
            f"Verify {mechanism} guard rejects failing_example and passes valid_control",
        )

        evidence_summary = [
            {
                "id": e.get("id"),
                "ticket": e.get("ticket"),
                "pr": e.get("pr"),
                "revision": (e.get("revision") or e.get("head")).strip(),
                "stage": e.get("stage"),
                "verdict": e.get("verdict"),
                "evidence": e["evidence"].strip(),
            }
            for e in cluster_entries
        ]

        proposals.append(
            {
                "id": f"prop-{idx}-{failure_class}",
                "failure_class": failure_class,
                "revisions": revisions,
                "tickets": tickets,
                "prs": prs,
                "occurrence_count": occurrence_count,
                "impact": max_impact,
                "mechanism": mechanism,
                "mechanism_rationale": build_rationale(mechanism, occurrence_count, revisions, max_impact),
                "failing_example": failing_example,
                "valid_control": valid_control,
                "destination": destination,
                "scope_kind": scope_kind,
                "target_artifact": target_artifact,
                "proof_of_guard": proof_of_guard,
                "within_approved_scope": within_approved_scope,
                "proposal_status": proposal_status,
                "requires_separate_approval": requires_separate_approval,
                "evidence_summary": evidence_summary,
            }
        )

    if partial_run:
        reflection_status = "partial_reflection" if proposals else "no_actionable_proposals"
    else:
        reflection_status = "full_reflection" if proposals else "no_actionable_proposals"

    result = {
        "mode": "read_only",
        "spec": spec,
        "run_state": run_state,
        "reflection_status": reflection_status,
        "partial_run": partial_run,
        "pause_remains_in_effect": pause_remains_in_effect,
        "authorization": {
            "partial_reflection_requested": partial_reflection_requested,
            "apply_proposals_authorized": apply_proposals_authorized,
            "approved_application_scopes": sorted(approved_scopes),
        },
        "application_gate": application_gate,
        "external_plugins_required": False,
        "external_plugins_executed": [],
        "side_effects_executed": [],
        "prohibited_actions": list(PROHIBITED_ACTIONS),
        "hygiene": hygiene,
        "counts": {
            "input_entries": len(raw_entries),
            "attributable_entries": attributable_count,
            "ignored_unattributed": ignored_unattributed,
            "deduplicated": deduplicated,
            "proposals": len(proposals),
            "insufficient_evidence": len(insufficient_evidence),
        },
        "proposals": proposals,
        "insufficient_evidence": insufficient_evidence,
    }
    return result, []


def format_summary(result):
    lines = [
        f"mode: {result['mode']} spec: {result['spec']} run_state: {result['run_state']} status: {result['reflection_status']}",
        (
            f"authorization: partial_reflection_requested={str(result['authorization']['partial_reflection_requested']).lower()}, "
            f"apply_proposals_authorized={str(result['authorization']['apply_proposals_authorized']).lower()}, "
            f"application_gate={result['application_gate']}"
        ),
        (
            f"counts: proposals={result['counts']['proposals']}, "
            f"insufficient_evidence={result['counts']['insufficient_evidence']}, "
            f"ignored_unattributed={result['counts']['ignored_unattributed']}"
        ),
    ]
    for proposal in result["proposals"]:
        lines.append(
            f"- {proposal['failure_class']}: mechanism={proposal['mechanism']} "
            f"destination={proposal['destination']} status={proposal['proposal_status']} "
            f"occurrences={proposal['occurrence_count']} impact={proposal['impact']}"
        )
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dossier", type=Path)
    parser.add_argument("--json", action="store_true", dest="as_json", help="Emit routing report as JSON")
    args = parser.parse_args()
    try:
        case = json.loads(args.dossier.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        print(str(error), file=sys.stderr)
        return 1

    result, errors = route_learnings(case)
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

"""Pure deterministic GTM routing engine (M4-B).

This module contains no database access, no network I/O, and no AI calls.
Identical inputs and RoutingRulesConfig always yield identical routing decisions.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.schemas.settings import RoutingRulesConfig

KNOWN_ROUTING_ACTIONS: frozenset[str] = frozenset(
    {
        "human_evidence_review",
        "ae_discovery_prep",
        "sdr_research_followup",
        "nurture_monitor",
    }
)


@dataclass(frozen=True)
class RoutingDecision:
    """Deterministic routing outcome and explainability metadata."""

    assigned_owner: str
    routing_queue: str
    matched_rule: str
    rule_version: str
    safeguard_triggered: bool
    safeguard_reason: str | None
    source_report_missing: bool
    source_report_unavailable: bool
    source_report_unavailable_reason: str | None
    source_report_status: str | None
    unknown_employee_fallback: bool
    explanation: str


def evaluate_routing_decision(
    *,
    recommended_action: str,
    employee_count: int | None,
    report_insufficient_evidence: bool | None,
    source_report_missing: bool,
    score_priority_tier: str | None,
    score_total: float | None,
    config: RoutingRulesConfig,
    source_report_status: str | None = None,
) -> RoutingDecision:
    """Determine GTM owner, queue, safeguard status, and explanation from pure inputs."""
    source_report_unavailable = source_report_missing or (
        source_report_status is not None and source_report_status != "completed"
    )
    source_report_unavailable_reason: str | None = None
    if source_report_missing:
        source_report_unavailable_reason = "originating ResearchReport is missing or deleted"
    elif source_report_status is not None and source_report_status != "completed":
        source_report_unavailable_reason = (
            f"originating ResearchReport status is {source_report_status!r} "
            "(must be 'completed')"
        )

    unknown_action = recommended_action not in KNOWN_ROUTING_ACTIONS

    safeguard_reasons: list[str] = []
    if source_report_unavailable_reason is not None:
        safeguard_reasons.append(f"{source_report_unavailable_reason} (fail-closed safeguard)")
    if report_insufficient_evidence is True:
        safeguard_reasons.append("ResearchReport flagged insufficient_evidence=true")
    if recommended_action == "human_evidence_review":
        safeguard_reasons.append("recommended_action is human_evidence_review")
    if unknown_action:
        safeguard_reasons.append(
            f"unrecognized recommended_action={recommended_action!r} (fail-closed safeguard)"
        )

    safeguard_triggered = bool(safeguard_reasons)
    safeguard_reason = "; ".join(safeguard_reasons) if safeguard_reasons else None
    unknown_employee_fallback = False

    if safeguard_triggered:
        assigned_owner = config.evidence_review_owner
        routing_queue = config.evidence_review_queue
        if source_report_missing:
            matched_rule = "missing_report_fail_closed_safeguard"
        elif source_report_unavailable:
            matched_rule = "unavailable_report_fail_closed_safeguard"
        elif report_insufficient_evidence is True or recommended_action == "human_evidence_review":
            matched_rule = "insufficient_evidence_safeguard"
        else:
            matched_rule = "unknown_action_safe_fallback"
        base_explanation = (
            f"Safeguard routed action to {assigned_owner} ({routing_queue}) because "
            f"{safeguard_reason}."
        )
    elif recommended_action == "ae_discovery_prep":
        if employee_count is not None and employee_count >= config.enterprise_employee_threshold:
            assigned_owner = config.enterprise_ae_owner
            routing_queue = config.enterprise_ae_queue
            matched_rule = "ae_enterprise_rule"
            base_explanation = (
                f"Matched ae_discovery_prep with employee_count={employee_count} >= "
                f"enterprise_employee_threshold={config.enterprise_employee_threshold}; "
                f"routed to {assigned_owner} ({routing_queue})."
            )
        elif employee_count is not None:
            assigned_owner = config.midmarket_ae_owner
            routing_queue = config.midmarket_ae_queue
            matched_rule = "ae_midmarket_rule"
            base_explanation = (
                f"Matched ae_discovery_prep with employee_count={employee_count} < "
                f"enterprise_employee_threshold={config.enterprise_employee_threshold}; "
                f"routed to {assigned_owner} ({routing_queue})."
            )
        else:
            assigned_owner = config.midmarket_ae_owner
            routing_queue = config.midmarket_ae_queue
            matched_rule = "ae_unknown_employee_fallback"
            unknown_employee_fallback = True
            base_explanation = (
                "Matched ae_discovery_prep with missing employee_count; applied safe "
                f"Mid-Market fallback to {assigned_owner} ({routing_queue})."
            )
    elif recommended_action == "sdr_research_followup":
        assigned_owner = config.sdr_owner
        routing_queue = config.sdr_queue
        matched_rule = "sdr_followup_rule"
        base_explanation = (
            f"Matched sdr_research_followup; routed to {assigned_owner} ({routing_queue})."
        )
    else:
        assigned_owner = config.nurture_owner
        routing_queue = config.nurture_queue
        matched_rule = "nurture_monitor_rule"
        base_explanation = (
            f"Matched nurture_monitor; routed to {assigned_owner} ({routing_queue})."
        )

    if score_priority_tier is not None:
        score_suffix = f" (score={score_total:.2f})" if score_total is not None else ""
        tier_context = f" Account score priority tier context: {score_priority_tier}{score_suffix}."
    else:
        tier_context = " Account score priority tier context: unavailable."

    return RoutingDecision(
        assigned_owner=assigned_owner,
        routing_queue=routing_queue,
        matched_rule=matched_rule,
        rule_version=config.rule_version,
        safeguard_triggered=safeguard_triggered,
        safeguard_reason=safeguard_reason,
        source_report_missing=source_report_missing,
        source_report_unavailable=source_report_unavailable,
        source_report_unavailable_reason=source_report_unavailable_reason,
        source_report_status=source_report_status,
        unknown_employee_fallback=unknown_employee_fallback,
        explanation=f"{base_explanation}{tier_context}",
    )

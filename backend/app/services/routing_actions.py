"""Service layer for M4-A GTM action materialization and human review lifecycle."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Literal

from sqlalchemy import asc, case, desc, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.accounts import Account
from app.models.intelligence import AccountScore, ResearchReport, RoutingAction
from app.schemas.common import PaginatedResponse
from app.schemas.research import ResearchStructuredOutput
from app.schemas.routing import (
    ActionPriority,
    ReviewStatus,
    RoutingActionMaterializeResult,
    RoutingActionOut,
    RoutingActionReviewRequest,
    RoutingActionRouteRequest,
)
from app.services.accounts import AccountNotFoundError
from app.services.audit import record_audit_log
from app.services.routing_rules import evaluate_routing_decision
from app.services.settings import get_routing_rules
from app.services.webhook_events import record_routing_action_event

EVIDENCE_REVIEW_DESTINATION = "evidence-review-queue"
PENDING_ROUTING_OWNER = "pending-routing"


class ResearchReportNotFoundError(LookupError):
    """Raised when no matching ResearchReport exists for an account."""


class ResearchReportNotCompletedError(RuntimeError):
    """Raised when attempting to materialize actions from a non-completed report."""


class RoutingActionNotFoundError(LookupError):
    """Raised when a RoutingAction does not exist."""


class InvalidReviewTransitionError(RuntimeError):
    """Raised when an approve/dismiss transition violates pending_review preconditions."""


class InvalidRoutingStateError(RuntimeError):
    """Raised when attempting to route an action whose review_status is not approved."""


class InsufficientEvidenceSafeguardError(RuntimeError):
    """Raised when an owner override attempts to bypass the insufficient-evidence safeguard."""


def _resolve_target_report(
    db: Session,
    account_id: uuid.UUID,
    *,
    research_report_id: uuid.UUID | None,
) -> ResearchReport:
    if research_report_id is not None:
        report = db.get(ResearchReport, research_report_id)
        if report is None or report.account_id != account_id:
            raise ResearchReportNotFoundError(
                f"ResearchReport {research_report_id} not found for account {account_id}"
            )
        if report.status != "completed":
            raise ResearchReportNotCompletedError(
                f"ResearchReport {report.id} has status {report.status!r} and cannot generate actions"
            )
        return report

    completed = db.scalar(
        select(ResearchReport)
        .where(
            ResearchReport.account_id == account_id,
            ResearchReport.status == "completed",
        )
        .order_by(desc(ResearchReport.created_at), desc(ResearchReport.id))
        .limit(1)
    )
    if completed is not None:
        return completed

    latest_any = db.scalar(
        select(ResearchReport)
        .where(ResearchReport.account_id == account_id)
        .order_by(desc(ResearchReport.created_at), desc(ResearchReport.id))
        .limit(1)
    )
    if latest_any is not None:
        raise ResearchReportNotCompletedError(
            f"Latest ResearchReport {latest_any.id} has status {latest_any.status!r}; "
            "only completed reports can generate actions"
        )
    raise ResearchReportNotFoundError(f"No ResearchReport found for account {account_id}")


def materialize_actions_from_report(
    db: Session,
    account_id: uuid.UUID,
    *,
    research_report_id: uuid.UUID | None = None,
    actor: str = "operator",
) -> RoutingActionMaterializeResult:
    """Idempotently persist suggested_next_actions from a completed ResearchReport."""
    if db.get(Account, account_id) is None:
        raise AccountNotFoundError(f"Account {account_id} not found")

    report = _resolve_target_report(
        db, account_id, research_report_id=research_report_id
    )
    structured = ResearchStructuredOutput.model_validate(report.structured_output)
    suggestions = structured.suggested_next_actions

    resulting_actions: list[RoutingAction] = []
    created_actions: list[RoutingAction] = []
    existing_count = 0

    for idx, suggestion in enumerate(suggestions):
        idem_key = f"report:{report.id}:idx:{idx}"
        existing = db.scalar(
            select(RoutingAction).where(RoutingAction.idempotency_key == idem_key)
        )
        if existing is not None:
            resulting_actions.append(existing)
            existing_count += 1
            continue

        initial_owner = (
            EVIDENCE_REVIEW_DESTINATION
            if report.insufficient_evidence or suggestion.action_type == "human_evidence_review"
            else PENDING_ROUTING_OWNER
        )
        candidate = RoutingAction(
            account_id=account_id,
            research_report_id=report.id,
            recommended_owner=initial_owner,
            recommended_action=suggestion.action_type,
            priority=suggestion.priority,
            rationale=suggestion.rationale,
            review_status="pending_review",
            dispatch_status="not_dispatched",
            idempotency_key=idem_key,
        )
        try:
            with db.begin_nested():
                db.add(candidate)
                db.flush()
            resulting_actions.append(candidate)
            created_actions.append(candidate)
        except IntegrityError:
            recovered = db.scalar(
                select(RoutingAction).where(RoutingAction.idempotency_key == idem_key)
            )
            if recovered is None:
                raise
            resulting_actions.append(recovered)
            existing_count += 1

    if created_actions:
        for created_action in created_actions:
            record_routing_action_event(
                db,
                action=created_action,
                event_type="routing_action.created",
            )
        record_audit_log(
            db,
            actor=actor,
            event_type="routing_actions_generated",
            entity_type="research_report",
            entity_id=str(report.id),
            account_id=account_id,
            details={
                "research_report_id": str(report.id),
                "created_count": len(created_actions),
                "existing_count": existing_count,
                "created_action_ids": [str(a.id) for a in created_actions],
                "insufficient_evidence": report.insufficient_evidence,
            },
        )
        db.commit()
        for action in created_actions:
            db.refresh(action)

    return RoutingActionMaterializeResult(
        research_report_id=report.id,
        account_id=account_id,
        created_count=len(created_actions),
        existing_count=existing_count,
        actions=[RoutingActionOut.model_validate(a) for a in resulting_actions],
    )


def list_routing_actions(
    db: Session,
    *,
    review_status: ReviewStatus | None = None,
    priority: ActionPriority | None = None,
    account_id: uuid.UUID | None = None,
    recommended_action: str | None = None,
    search: str | None = None,
    sort_by: Literal["created_at", "priority"] = "created_at",
    sort_dir: Literal["asc", "desc"] = "desc",
    page: int = 1,
    page_size: int = 20,
) -> PaginatedResponse[RoutingActionOut]:
    """Return filtered, sorted, paginated RoutingActions."""
    conditions = []
    if review_status is not None:
        conditions.append(RoutingAction.review_status == review_status)
    if priority is not None:
        conditions.append(RoutingAction.priority == priority)
    if account_id is not None:
        conditions.append(RoutingAction.account_id == account_id)
    if recommended_action:
        conditions.append(RoutingAction.recommended_action == recommended_action.strip())

    base_stmt = select(RoutingAction).join(Account, RoutingAction.account_id == Account.id)
    count_stmt = select(func.count(RoutingAction.id)).join(
        Account, RoutingAction.account_id == Account.id
    )

    if search and search.strip():
        pattern = f"%{search.strip()}%"
        conditions.append(
            or_(
                RoutingAction.recommended_action.ilike(pattern),
                RoutingAction.recommended_owner.ilike(pattern),
                RoutingAction.rationale.ilike(pattern),
                Account.company_name.ilike(pattern),
                Account.normalized_domain.ilike(pattern),
            )
        )

    total = db.scalar(count_stmt.where(*conditions)) or 0
    total_pages = max(1, (total + page_size - 1) // page_size)
    offset = (page - 1) * page_size

    order_fn = asc if sort_dir == "asc" else desc
    if sort_by == "priority":
        priority_rank = case(
            {"high": 3, "medium": 2, "low": 1},
            value=RoutingAction.priority,
            else_=0,
        )
        order_clauses = [order_fn(priority_rank), desc(RoutingAction.created_at), RoutingAction.id]
    else:
        order_clauses = [order_fn(RoutingAction.created_at), RoutingAction.id]

    rows = db.scalars(
        base_stmt.where(*conditions)
        .order_by(*order_clauses)
        .offset(offset)
        .limit(page_size)
    ).all()

    return PaginatedResponse[RoutingActionOut](
        items=[RoutingActionOut.model_validate(r) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


def get_routing_action(db: Session, action_id: uuid.UUID) -> RoutingActionOut:
    """Return a single RoutingAction or raise RoutingActionNotFoundError."""
    action = db.get(RoutingAction, action_id)
    if action is None:
        raise RoutingActionNotFoundError(f"RoutingAction {action_id} not found")
    return RoutingActionOut.model_validate(action)


def _review_routing_action(
    db: Session,
    action_id: uuid.UUID,
    *,
    target_status: Literal["approved", "dismissed"],
    payload: RoutingActionReviewRequest,
) -> RoutingActionOut:
    """Atomically transition pending_review -> approved/dismissed using FOR UPDATE row lock."""
    action = db.scalar(
        select(RoutingAction)
        .where(RoutingAction.id == action_id)
        .with_for_update()
    )
    if action is None:
        raise RoutingActionNotFoundError(f"RoutingAction {action_id} not found")

    if action.review_status != "pending_review":
        raise InvalidReviewTransitionError(
            f"Cannot transition RoutingAction {action_id} from "
            f"{action.review_status!r} to {target_status!r}"
        )

    now_utc = datetime.now(UTC)
    action.review_status = target_status
    action.reviewed_by = payload.reviewed_by
    action.review_notes = payload.review_notes
    action.reviewed_at = now_utc

    record_audit_log(
        db,
        actor=payload.reviewed_by,
        event_type=f"routing_action_{target_status}",
        entity_type="routing_action",
        entity_id=str(action.id),
        account_id=action.account_id,
        details={
            "previous_status": "pending_review",
            "new_status": target_status,
            "recommended_action": action.recommended_action,
            "priority": action.priority,
            "research_report_id": (
                str(action.research_report_id) if action.research_report_id else None
            ),
            "review_notes": payload.review_notes,
        },
    )
    record_routing_action_event(
        db,
        action=action,
        event_type=(
            "routing_action.approved"
            if target_status == "approved"
            else "routing_action.dismissed"
        ),
    )
    db.commit()
    db.refresh(action)
    return RoutingActionOut.model_validate(action)


def approve_routing_action(
    db: Session,
    action_id: uuid.UUID,
    payload: RoutingActionReviewRequest,
) -> RoutingActionOut:
    """Approve a pending_review RoutingAction without running routing logic (M4-A scope)."""
    return _review_routing_action(db, action_id, target_status="approved", payload=payload)


def dismiss_routing_action(
    db: Session,
    action_id: uuid.UUID,
    payload: RoutingActionReviewRequest,
) -> RoutingActionOut:
    """Dismiss a pending_review RoutingAction."""
    return _review_routing_action(db, action_id, target_status="dismissed", payload=payload)


def route_approved_action(
    db: Session,
    action_id: uuid.UUID,
    payload: RoutingActionRouteRequest | None = None,
) -> RoutingActionOut:
    """Deterministically route an approved RoutingAction with atomic persistence and audit.

    Loads or initializes RoutingRulesConfig before acquiring the row lock so no
    intermediate settings commit can release the SELECT FOR UPDATE lock prematurely.
    """
    req = payload or RoutingActionRouteRequest()
    config = get_routing_rules(db).config

    action = db.scalar(
        select(RoutingAction)
        .where(RoutingAction.id == action_id)
        .with_for_update()
    )
    if action is None:
        raise RoutingActionNotFoundError(f"RoutingAction {action_id} not found")

    if action.review_status != "approved":
        raise InvalidRoutingStateError(
            f"Cannot route RoutingAction {action_id} with review_status "
            f"{action.review_status!r}; action must be 'approved' first"
        )

    account = db.get(Account, action.account_id)
    if account is None:
        raise AccountNotFoundError(f"Account {action.account_id} not found")

    report = (
        db.get(ResearchReport, action.research_report_id)
        if action.research_report_id is not None
        else None
    )
    source_report_missing = report is None
    source_report_status = report.status if report is not None else None
    report_insufficient_evidence = (
        report.insufficient_evidence
        if (report is not None and report.status == "completed")
        else None
    )

    current_score = db.scalar(
        select(AccountScore)
        .where(
            AccountScore.account_id == account.id,
            AccountScore.is_current.is_(True),
        )
        .order_by(desc(AccountScore.scored_at), desc(AccountScore.id))
        .limit(1)
    )

    decision = evaluate_routing_decision(
        recommended_action=action.recommended_action,
        employee_count=account.employee_count,
        report_insufficient_evidence=report_insufficient_evidence,
        source_report_missing=source_report_missing,
        score_priority_tier=current_score.priority_tier if current_score else None,
        score_total=current_score.total_score if current_score else None,
        config=config,
        source_report_status=source_report_status,
    )

    if (
        decision.safeguard_triggered
        and req.override_owner is not None
        and req.override_owner != config.evidence_review_owner
    ):
        raise InsufficientEvidenceSafeguardError(
            f"Insufficient-evidence safeguard prevents overriding owner to "
            f"{req.override_owner!r}; action must remain routed to "
            f"{config.evidence_review_owner!r}"
        )

    override_applied = req.override_owner is not None
    final_owner = req.override_owner if override_applied else decision.assigned_owner
    final_queue = decision.routing_queue

    is_reroute = action.routing_queue is not None or bool(action.routing_explanation)
    previous_owner = action.recommended_owner
    previous_queue = action.routing_queue
    previous_explanation = (
        dict(action.routing_explanation) if action.routing_explanation else None
    )

    now_utc = datetime.now(UTC)
    explanation_text = decision.explanation
    if override_applied:
        explanation_text = (
            f"{explanation_text} Manual owner override applied by {req.routed_by} "
            f"to {final_owner!r} (reason: {req.override_reason})."
        )

    explanation_snapshot: dict[str, object] = {
        "assigned_owner": final_owner,
        "routing_queue": final_queue,
        "rule_owner": decision.assigned_owner,
        "rule_queue": decision.routing_queue,
        "matched_rule": decision.matched_rule,
        "rule_version": decision.rule_version,
        "recommended_action": action.recommended_action,
        "source_report_missing": decision.source_report_missing,
        "source_report_unavailable": decision.source_report_unavailable,
        "source_report_unavailable_reason": decision.source_report_unavailable_reason,
        "source_report_status": decision.source_report_status,
        "unknown_employee_fallback": decision.unknown_employee_fallback,
        "inputs": {
            "employee_count": account.employee_count,
            "enterprise_employee_threshold": config.enterprise_employee_threshold,
            "score_priority_tier": current_score.priority_tier if current_score else None,
            "score_total": current_score.total_score if current_score else None,
            "insufficient_evidence": report_insufficient_evidence,
            "research_report_id": (
                str(action.research_report_id) if action.research_report_id else None
            ),
            "research_report_status": decision.source_report_status,
        },
        "safeguard": {
            "triggered": decision.safeguard_triggered,
            "reason": decision.safeguard_reason,
        },
        "override": {
            "applied": override_applied,
            "owner": req.override_owner if override_applied else None,
            "reason": req.override_reason if override_applied else None,
        },
        "rerouted": is_reroute,
        "routed_by": req.routed_by,
        "routed_at": now_utc.isoformat(),
        "explanation": explanation_text,
    }

    action.recommended_owner = final_owner
    action.routing_queue = final_queue
    action.routing_explanation = explanation_snapshot

    audit_details: dict[str, object] = {
        "previous_owner": previous_owner,
        "previous_queue": previous_queue,
        "assigned_owner": final_owner,
        "routing_queue": final_queue,
        "matched_rule": decision.matched_rule,
        "rule_version": decision.rule_version,
        "safeguard_triggered": decision.safeguard_triggered,
        "source_report_missing": decision.source_report_missing,
        "source_report_unavailable": decision.source_report_unavailable,
        "source_report_status": decision.source_report_status,
        "score_priority_tier": current_score.priority_tier if current_score else None,
        "override_applied": override_applied,
        "override_reason": req.override_reason if override_applied else None,
        "rerouted": is_reroute,
    }
    if is_reroute and previous_explanation is not None:
        audit_details["previous_explanation"] = previous_explanation

    record_audit_log(
        db,
        actor=req.routed_by,
        event_type="routing_action_rerouted" if is_reroute else "routing_action_routed",
        entity_type="routing_action",
        entity_id=str(action.id),
        account_id=action.account_id,
        details=audit_details,
    )
    record_routing_action_event(
        db,
        action=action,
        event_type="routing_action.rerouted" if is_reroute else "routing_action.routed",
    )
    db.commit()
    db.refresh(action)
    return RoutingActionOut.model_validate(action)

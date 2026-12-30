"""Deterministic offline mock AI provider (default when no API keys are configured)."""

from __future__ import annotations

from app.schemas.research import (
    ProviderEvidenceItem,
    ProviderResearchOutput,
    SuggestedNextAction,
)
from app.services.ai.base import ResearchContext


class MockAIProvider:
    """Deterministic research generator requiring zero external API calls or keys."""

    provider_name = "mock"
    model_name = "deterministic-mock-v1"

    def generate_research(self, context: ResearchContext) -> ProviderResearchOutput:
        """Synthesize structured, citation-grounded research purely from ResearchContext."""
        signals = context.eligible_signals
        cited = signals[:5]
        cited_ids = [s.signal_id for s in cited]

        industry_label = context.industry or "unspecified industry"
        country_label = context.country or "unspecified country"
        emp_label = (
            f"{context.employee_count} employees"
            if context.employee_count is not None
            else "unspecified headcount"
        )

        if not signals:
            summary = (
                f"{context.company_name} ({context.normalized_domain}) is in {industry_label} "
                f"with {emp_label} in {country_label}. No valid buying signals are currently "
                "recorded for this account, so commercial readiness cannot be established."
            )
        else:
            top_types = ", ".join(dict.fromkeys(s.signal_type for s in cited))
            newest = signals[0]
            summary = (
                f"{context.company_name} ({context.normalized_domain}) exhibits {len(signals)} "
                f"recorded signal(s) ({top_types}), most recently {newest.signal_type} observed "
                f"{newest.age_days:.1f} day(s) ago with confidence {newest.confidence:.2f}."
            )

        if context.current_score is not None:
            icp_relevance = (
                f"Deterministic score is {context.current_score.total_score:.2f}/100 "
                f"(Tier: {context.current_score.priority_tier}; ICP Fit {context.current_score.icp_fit_score:.2f}, "
                f"Signal Strength {context.current_score.signal_strength_score:.2f}, "
                f"Recency {context.current_score.recency_score:.2f}) against target ICP industries "
                f"{', '.join(context.icp_profile.target_industries)}."
            )
        else:
            icp_relevance = (
                f"Account profile ({industry_label}, {emp_label}, {country_label}) evaluated "
                f"against target ICP industries ({', '.join(context.icp_profile.target_industries)}) "
                f"and employee band [{context.icp_profile.min_employees}, {context.icp_profile.max_employees}]; "
                "no deterministic AccountScore snapshot has been persisted yet."
            )

        key_evidence = [
            ProviderEvidenceItem(
                signal_id=s.signal_id,
                relevance_note=(
                    f"Observed {s.signal_type} ({s.age_days:.1f}d ago, confidence {s.confidence:.2f}) "
                    "supporting account timing evaluation."
                ),
            )
            for s in cited
        ]

        insufficient = context.precheck_insufficient_evidence
        gaps = list(context.precheck_gaps)

        if insufficient:
            actions = [
                SuggestedNextAction(
                    action_type="human_evidence_review",
                    rationale=(
                        "Evidence is insufficient or stale; route for human verification before "
                        "allocating outbound effort."
                    ),
                    priority="medium",
                )
            ]
        elif context.current_score is not None and context.current_score.priority_tier == "High":
            actions = [
                SuggestedNextAction(
                    action_type="ae_discovery_prep",
                    rationale=(
                        "High deterministic alignment backed by recent high-confidence signals; "
                        "prepare human-reviewed AE discovery brief."
                    ),
                    priority="high",
                )
            ]
        elif context.current_score is not None and context.current_score.priority_tier == "Medium":
            actions = [
                SuggestedNextAction(
                    action_type="sdr_research_followup",
                    rationale=(
                        "Moderate alignment and active signals warrant targeted human SDR research."
                    ),
                    priority="medium",
                )
            ]
        else:
            actions = [
                SuggestedNextAction(
                    action_type="nurture_monitor",
                    rationale=(
                        "Monitor for additional high-confidence signals before active outreach."
                    ),
                    priority="low",
                )
            ]

        return ProviderResearchOutput(
            summary=summary,
            icp_relevance=icp_relevance,
            cited_signal_ids=cited_ids,
            key_evidence=key_evidence,
            suggested_next_actions=actions,
            insufficient_evidence=insufficient,
            evidence_gaps=gaps,
        )

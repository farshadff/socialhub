"""Goal fit through the AI gateway (E03-S02 rules 14–17 and the AI section)."""

import logging
from collections import Counter
from dataclasses import dataclass
from datetime import timedelta

from django.db.models import Q

from apps.core import clock
from apps.core.jobs import JobError

from .. import conf

logger = logging.getLogger(__name__)

TASK = "selection.score_goal_fit"
RECENT_DAYS = 30
MAX_RECENT_IN_PROMPT = 40
RATIONALE_MAX = 600

FORMAT_GUIDE = [
    {"key": "reel", "description": "Short vertical video; best for reach, teaching a quick routine or showing a process."},
    {"key": "story", "description": "24-hour vertical image or video; best for timely updates, behind the scenes and direct interaction."},
    {"key": "feed_post", "description": "Single 4:5 image with a caption; best for proof, key facts and content worth saving."},
]


@dataclass
class FitResult:
    goal_fit_score: int
    rationale: str
    suggested_formats: list[str]
    suggested_role: str
    duplicate_of_content_item_id: int | None


# --- AI task registration and the fake provider ---------------------------------------------


def ensure_provider() -> None:
    """Raise `503 provider_not_configured` before a person's request creates a job."""
    from apps.ai import gateway
    from apps.core.errors import ProviderNotConfiguredError

    if not gateway.is_configured("text"):
        raise ProviderNotConfiguredError()


# --- variables ------------------------------------------------------------------------------


def recent_content_q(now) -> Q:
    """Rule 18: not cancelled, and created or published in the last 30 days."""
    since = now - timedelta(days=RECENT_DAYS)
    return Q(created_at__gte=since) | Q(publication__published_at__gte=since)


def recent_content(account, now):
    from apps.content.models import ContentItem

    return (
        ContentItem.objects.filter(account=account)
        .exclude(status=ContentItem.Status.CANCELLED)
        .filter(recent_content_q(now))
        .distinct()
        .order_by("-created_at", "-id")
    )


def plan_variables(plan) -> dict:
    return {
        "objective": plan.objective,
        "audience_summary": plan.audience_summary,
        "audience_segments": list(plan.audience_segments or []),
        "success_metrics": list(plan.success_metrics or []),
        "goals": [
            {
                "metric": g.metric,
                "scope": g.scope,
                "format": g.format,
                "target_value": g.target_value,
            }
            for g in plan.goals.all().order_by("id")
        ],
        "carried_findings": [
            f.get("title", "") for f in (plan.carried_findings or []) if isinstance(f, dict)
        ],
    }


def slot_mix(plan) -> dict:
    slots = list(plan.slots.filter(status="open", scheduled_at__gt=clock.now()))
    return {
        "by_format": dict(Counter(s.format for s in slots)),
        "by_role": dict(Counter(s.role or "none" for s in slots)),
    }


def candidate_variables(candidate) -> dict:
    return {
        "candidate_id": candidate.pk,
        "kind": candidate.kind,
        "title": candidate.title,
        "summary": candidate.summary,
        "suggested_formats": list(getattr(candidate, "own_formats", candidate.suggested_formats)),
    }


# --- batches --------------------------------------------------------------------------------


def _call(base_variables: dict, batch, *, account_id, job_id) -> dict[int, FitResult]:
    from apps.ai import gateway

    variables = {**base_variables, "candidates": [candidate_variables(c) for c in batch]}
    result = gateway.run_text(
        TASK, variables=variables, schema=_schema(), account_id=account_id, job_id=job_id
    )
    wanted = {c.pk for c in batch}
    accepted: dict[int, FitResult] = {}
    for row in result.data.results:
        if row.candidate_id not in wanted or row.candidate_id in accepted:
            continue  # rule 15: results for unknown IDs are dropped
        accepted[row.candidate_id] = FitResult(
            goal_fit_score=max(0, min(100, int(row.goal_fit_score))),
            rationale=(row.rationale or "").strip()[:RATIONALE_MAX],
            suggested_formats=list(dict.fromkeys(row.suggested_formats))[:3],
            suggested_role=row.suggested_role,
            duplicate_of_content_item_id=row.duplicate_of_content_item_id,
        )
    return accepted


def _schema():
    from apps.ai.registry import schema_for

    return schema_for(TASK)


def score(plan, candidates, recent_items, *, job_id=None, on_batch=None) -> dict[int, FitResult]:
    """Score candidates in batches (rule 14) with one repeat for missing IDs (AI section).

    Raises `JobError("provider_error", …)` when a batch still lacks results after the repeat;
    gateway `AIError`s propagate (their code is `provider_error` or `provider_not_configured`).
    """
    size = conf.batch_size()
    base = {
        "plan": plan_variables(plan),
        "slot_mix": slot_mix(plan),
        "recent_content": [
            {"id": item.pk, "title": item.title, "format": item.format}
            for item in recent_items[:MAX_RECENT_IN_PROMPT]
        ],
        "formats": FORMAT_GUIDE,
    }
    batches = [candidates[i : i + size] for i in range(0, len(candidates), size)]
    results: dict[int, FitResult] = {}
    for number, batch in enumerate(batches, start=1):
        if on_batch:
            on_batch(number, len(batches))
        got = _call(base, batch, account_id=plan.account_id, job_id=job_id)
        missing = [c for c in batch if c.pk not in got]
        if missing:
            logger.info("goal_fit_repeat plan=%s missing=%s", plan.pk, [c.pk for c in missing])
            got.update(_call(base, missing, account_id=plan.account_id, job_id=job_id))
            still = [c.pk for c in batch if c.pk not in got]
            if still:
                raise JobError("provider_error", "missing_results")
        results.update(got)
    return results

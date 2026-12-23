"""Ranking (E03-S02 rules 1–3, 18–28): request, run, rank, reject and restore."""

import logging

from django.db import transaction

from apps.core import clock, jobs
from apps.core.exceptions import InvalidTransition
from apps.planning.models import WeeklyPlan

from ..models import Candidate
from ..text import normalize_title
from . import candidates as builder
from . import confirm, goal_fit, proposal, scoring
from .locks import lock_plan

logger = logging.getLogger(__name__)

JOB_KIND = "selection.rank"
RANKABLE_PLAN_STATUSES = (WeeklyPlan.Status.DRAFT, WeeklyPlan.Status.ACTIVE)
ACTIVE = builder.ACTIVE


def check_plan_rankable(plan) -> None:
    if plan.status not in RANKABLE_PLAN_STATUSES:
        raise InvalidTransition(
            {"status": plan.status, "allowed_statuses": [str(s) for s in RANKABLE_PLAN_STATUSES]}
        )


def start_rank(plan, *, user, request_id=None):
    """A person's "Rank candidates" (API): checks, then one job per plan (rules 1–3)."""
    check_plan_rankable(plan)
    goal_fit.ensure_provider()
    return jobs.start_job(
        JOB_KIND,
        target_id=plan.pk,
        account=plan.account,
        user=user,
        request_id=request_id,
        payload={"reason": "manual"},
    )


def request_rank(plan, reason: str):
    """Ranking requested by code (E02-S02 rule 27). Returns the active job if one exists.

    No provider pre-check: a missing key fails the job with `provider_not_configured`.
    """
    check_plan_rankable(plan)
    try:
        return jobs.start_job(
            JOB_KIND, target_id=plan.pk, account=plan.account, payload={"reason": reason}
        )
    except jobs.JobInProgress as exc:
        return exc.job


# --- ranking --------------------------------------------------------------------------------


def renumber(plan) -> None:
    """Ranks 1..n over scored active candidates; rejected → null; selected keep theirs (rule 24)."""
    Candidate.objects.filter(plan=plan, status=Candidate.Status.REJECTED).exclude(
        rank=None
    ).update(rank=None)
    scored = list(
        Candidate.objects.filter(plan=plan, status__in=ACTIVE, ranked_at__isnull=False)
    )
    scored.sort(key=scoring.rank_key)
    for position, candidate in enumerate(scored, start=1):
        if candidate.rank != position:
            Candidate.objects.filter(pk=candidate.pk).update(rank=position)
    Candidate.objects.filter(plan=plan, status__in=ACTIVE, ranked_at__isnull=True).exclude(
        rank=None
    ).update(rank=None)


def _duplicates(candidates, fits, recent_items) -> dict[int, int | None]:
    """Rules 19–21: code title check, AI flag limited to the prompt list, repurpose exemption."""
    by_title: dict[str, int] = {}
    for item in recent_items:  # newest first: the newest match wins
        by_title.setdefault(normalize_title(item.title), item.pk)
    prompt_ids = {item.pk for item in recent_items[: goal_fit.MAX_RECENT_IN_PROMPT]}
    result = {}
    for candidate in candidates:
        duplicate = by_title.get(normalize_title(candidate.title))
        if duplicate is None:
            flagged = fits[candidate.pk].duplicate_of_content_item_id
            duplicate = flagged if flagged in prompt_ids else None
        if duplicate is not None and candidate.kind == Candidate.Kind.REPURPOSE:
            source_item_id = candidate.repurpose_task.source_publication.content_item_id
            if duplicate == source_item_id:
                duplicate = None
        result[candidate.pk] = duplicate
    return result


def run(plan, ctx) -> dict:
    """The `selection.rank` job body (rules 4–26)."""
    if plan.status not in RANKABLE_PLAN_STATUSES:
        raise jobs.JobError("invalid_transition", f"The plan is {plan.status}.")
    now = clock.now()

    ctx.progress(10, "Collecting candidates")
    built = builder.build(plan)
    to_score = sorted(
        built.to_score,
        key=lambda c: (-scoring.pre_score(c.evidence_score, c.freshness_score), c.pk),
    )

    ctx.progress(25, "Scoring evidence and freshness")
    recent = list(goal_fit.recent_content(plan.account, now))
    fits = {}
    if to_score:
        fits = goal_fit.score(
            plan,
            to_score,
            recent,
            job_id=ctx.job.pk,
            on_batch=lambda n, total: ctx.progress(
                30 + (55 * (n - 1)) // total, f"Scoring goal fit (batch {n} of {total})"
            ),
        )

    ctx.progress(90, "Ranking")
    duplicates = _duplicates(to_score, fits, recent) if to_score else {}
    written = 0
    with transaction.atomic():
        lock_plan(plan.pk)
        current = {
            c.pk: c
            for c in Candidate.objects.select_for_update().filter(pk__in=[c.pk for c in to_score])
        }
        for scored in to_score:
            row = current.get(scored.pk)
            if row is None or row.status not in ACTIVE:
                continue  # rejected or removed while the AI was working
            fit = fits[scored.pk]
            row.evidence_score = scored.evidence_score
            row.freshness_score = scored.freshness_score
            row.goal_fit_score = fit.goal_fit_score
            row.rationale = fit.rationale
            row.suggested_role = fit.suggested_role
            if not scored.own_formats:
                row.suggested_formats = fit.suggested_formats  # rule 16
            row.duplicate_of_id = duplicates.get(scored.pk)
            row.total_score = scoring.total(
                row.evidence_score,
                row.goal_fit_score,
                row.freshness_score,
                duplicate=row.duplicate_of_id is not None,
            )
            row.ranked_at = now
            row.save()
            written += 1
        renumber(plan)

    ctx.progress(95, "Building proposal")
    proposed = proposal.build(plan)

    result = {
        "candidates": len(to_score),
        "created": built.created,
        "rescored": built.rescored,
        "removed": built.removed,
        "not_scored": built.not_scored,
        "duplicates": sum(1 for d in duplicates.values() if d is not None),
        "proposed": proposed.proposed,
        "auto_confirmed": 0,
    }
    warnings = []
    try:
        result["auto_confirmed"] = confirm.auto_confirm(plan)
    except Exception as exc:  # rule: a failed auto-confirm never fails the ranking job
        code = getattr(exc, "error_code", None) or getattr(exc, "default_code", None)
        code = code or type(exc).__name__
        logger.warning("auto_confirm_failed plan=%s code=%s", plan.pk, code)
        warnings.append(f"auto_confirm_failed:{code}")
    if warnings:
        result["warnings"] = warnings
    return result


# --- reject and restore (rule 27) -----------------------------------------------------------

_MOVES = {
    Candidate.Status.CANDIDATE: {Candidate.Status.REJECTED},
    Candidate.Status.PROPOSED: {Candidate.Status.REJECTED},
    Candidate.Status.REJECTED: {Candidate.Status.CANDIDATE},
    Candidate.Status.SELECTED: set(),
}


def change_status(candidate, to_status: str) -> Candidate:
    with transaction.atomic():
        lock_plan(candidate.plan_id)
        row = Candidate.objects.select_for_update().get(pk=candidate.pk)
        allowed = _MOVES.get(row.status, set())
        if to_status not in allowed:
            raise InvalidTransition(
                {"status": row.status, "allowed_statuses": sorted(str(s) for s in allowed)}
            )
        if to_status == Candidate.Status.REJECTED:
            row.rank = None
            row.proposed_slot = None
        row.status = to_status
        row.save(update_fields=["status", "rank", "proposed_slot", "updated_at"])
        renumber(row.plan)
        proposal.build(row.plan)
    row.refresh_from_db()
    return row

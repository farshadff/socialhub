"""Confirming the selection: the only way a content item is created (E03-S03 rules 9–27)."""

from dataclasses import dataclass
from zoneinfo import ZoneInfo

from django.db import transaction
from rest_framework.exceptions import ErrorDetail, ValidationError

from apps.content import formats
from apps.content.services import pipeline
from apps.core import clock
from apps.core.conflicts import StateConflict
from apps.core.exceptions import InvalidTransition
from apps.planning.models import PlanSlot, WeeklyPlan

from ..models import Candidate, FeedItem, RepurposeTask
from . import proposal, sources
from .locks import lock_plan

MAX_ASSIGNMENTS = 50
SELECTABLE = (Candidate.Status.CANDIDATE, Candidate.Status.PROPOSED)
_FORMAT_WORDS = {"reel": "reel", "story": "story", "feed_post": "feed post"}


@dataclass(frozen=True)
class Assignment:
    candidate: int
    slot: int


def _error(errors: dict, index: int, field: str, code: str) -> None:
    errors.setdefault(str(index), {}).setdefault(field, []).append(ErrorDetail(code, code=code))


def _check_plan(plan) -> None:
    if plan.status != WeeklyPlan.Status.ACTIVE:
        raise InvalidTransition({"status": plan.status, "allowed_statuses": ["active"]})


def validate(plan, assignments: list[Assignment]) -> None:
    """All-or-nothing validation; every invalid assignment is reported by index (rule 14)."""
    if not assignments:
        raise ValidationError({"assignments": [ErrorDetail("min_length", code="min_length")]})
    if len(assignments) > MAX_ASSIGNMENTS:
        raise ValidationError({"assignments": [ErrorDetail("max_length", code="max_length")]})
    now = clock.now()
    candidates = Candidate.objects.in_bulk([a.candidate for a in assignments])
    slots = PlanSlot.objects.in_bulk([a.slot for a in assignments])
    errors: dict = {}
    seen_candidates, seen_slots = set(), set()
    for index, a in enumerate(assignments):
        if a.candidate in seen_candidates:
            _error(errors, index, "candidate", "duplicate")
        else:
            c = candidates.get(a.candidate)
            if c is None or c.plan_id != plan.pk:
                _error(errors, index, "candidate", "does_not_exist")
            elif c.status not in SELECTABLE:
                _error(errors, index, "candidate", "not_selectable")
        if a.slot in seen_slots:
            _error(errors, index, "slot", "duplicate")
        else:
            s = slots.get(a.slot)
            if s is None or s.plan_id != plan.pk:
                _error(errors, index, "slot", "does_not_exist")
            elif s.status != PlanSlot.Status.OPEN:
                _error(errors, index, "slot", "slot_not_open")
            elif s.scheduled_at <= now:
                _error(errors, index, "slot", "slot_in_past")
        seen_candidates.add(a.candidate)
        seen_slots.add(a.slot)
    if errors:
        raise ValidationError({"assignments": errors})


def _selected_message(slot, account) -> str:
    local = slot.scheduled_at.astimezone(ZoneInfo(account.timezone))
    when = f"{local:%a} {local.day} {local:%b}, {local:%H:%M}"
    return f"Selected for the {_FORMAT_WORDS.get(slot.format, slot.format)} slot on {when}"


def _mark_source_used(candidate: Candidate) -> None:
    if candidate.topic_id is not None:
        sources.mark_topic_used(candidate.topic_id)
    if candidate.feed_item_id is not None:
        updated = FeedItem.objects.filter(
            pk=candidate.feed_item_id, status=FeedItem.Status.ELIGIBLE
        ).update(status=FeedItem.Status.USED, updated_at=clock.now())
        if not updated:
            raise StateConflict({"reason": "source_no_longer_eligible", "candidate": candidate.pk})
    if candidate.repurpose_task_id is not None:
        now = clock.now()
        updated = RepurposeTask.objects.filter(
            pk=candidate.repurpose_task_id, expires_at__gt=now,
            status__in=[RepurposeTask.Status.OPEN, RepurposeTask.Status.IN_SELECTION],
        ).update(status=RepurposeTask.Status.USED, updated_at=now)
        if not updated:
            raise StateConflict({"reason": "source_no_longer_eligible", "candidate": candidate.pk})


def confirm(plan, assignments: list[Assignment], *, actor):
    """Create one content item per assignment (rule 15). Returns the new items."""
    _check_plan(plan)
    validate(plan, assignments)
    now = clock.now()
    with transaction.atomic():
        lock_plan(plan.pk)
        plan = WeeklyPlan.objects.select_related("account").get(pk=plan.pk)
        _check_plan(plan)
        slots = PlanSlot.objects.select_for_update().in_bulk([a.slot for a in assignments])
        candidates = Candidate.objects.select_for_update().in_bulk(
            [a.candidate for a in assignments]
        )
        conflicts = []
        for index, a in enumerate(assignments):
            slot, candidate = slots.get(a.slot), candidates.get(a.candidate)
            if slot is None or slot.status != PlanSlot.Status.OPEN:
                conflicts.append({"index": index, "slot": a.slot, "reason": "slot_not_open"})
            elif slot.scheduled_at <= now:
                conflicts.append({"index": index, "slot": a.slot, "reason": "slot_in_past"})
            if candidate is None or candidate.status not in SELECTABLE:
                conflicts.append(
                    {"index": index, "candidate": a.candidate, "reason": "not_selectable"}
                )
        if conflicts:
            raise StateConflict({"reason": "selection_changed", "conflicts": conflicts})

        items = []
        for a in assignments:
            slot, candidate = slots[a.slot], candidates[a.candidate]
            media_kind, production_mode = formats.defaults_for(slot.format)
            item = pipeline.create_item(
                account=plan.account,
                plan=plan,
                slot=slot,
                candidate=candidate,
                title=candidate.title,
                format=slot.format,
                media_kind=media_kind,
                production_mode=production_mode,
                role=slot.role or candidate.suggested_role or None,
                actor=actor,
                message=_selected_message(slot, plan.account),
                data={
                    "candidate_id": candidate.pk,
                    "slot_id": slot.pk,
                    "rank": candidate.rank,
                    "total_score": (
                        None if candidate.total_score is None else f"{candidate.total_score:.2f}"
                    ),
                },
            )
            slot.status = PlanSlot.Status.RESERVED
            slot.save(update_fields=["status", "updated_at"])
            candidate.status = Candidate.Status.SELECTED
            candidate.proposed_slot = slot
            candidate.save(update_fields=["status", "proposed_slot", "updated_at"])
            _mark_source_used(candidate)
            items.append(item)

        proposal.build(plan)  # rule 16: re-match what is left
        item_ids = [item.pk for item in items]
        transaction.on_commit(lambda: [pipeline.advance(pk) for pk in item_ids])
    return items


def open_slots_remaining(plan) -> int:
    return proposal.eligible_slots(plan).count()


def auto_confirm(plan) -> int:
    """Autopilot (rules 24–27): confirm every proposed assignment without a person."""
    plan.refresh_from_db()
    if plan.status != WeeklyPlan.Status.ACTIVE:
        return 0
    if not (plan.account.autopilot or {}).get("selection"):
        return 0
    assignments = [
        Assignment(candidate=c.pk, slot=c.proposed_slot_id)
        for c in Candidate.objects.filter(
            plan=plan, status=Candidate.Status.PROPOSED, proposed_slot__isnull=False
        ).order_by("rank", "id")
    ]
    if not assignments:
        return 0
    return len(confirm(plan, assignments, actor=None))

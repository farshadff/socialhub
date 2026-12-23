"""The proposal: ranked candidates matched to open slots (E03-S03 rules 1–8).

`match` is a pure, deterministic function; `build` persists its result on
`Candidate.status` / `proposed_slot`; `read` assembles the GET response without writing.
"""

from dataclasses import dataclass
from datetime import datetime

from django.db import transaction
from django.db.models import Max

from apps.core import clock
from apps.planning.models import PlanSlot

from .. import conf
from ..models import Candidate

FORMAT_POINTS = (3, 2, 1)


@dataclass(frozen=True)
class SlotInfo:
    id: int
    scheduled_at: datetime
    format: str
    role: str | None


@dataclass(frozen=True)
class CandidateInfo:
    id: int
    suggested_formats: tuple[str, ...]
    suggested_role: str | None


@dataclass(frozen=True)
class Match:
    candidate_id: int
    slot_id: int
    format_points: int
    role_points: int


def format_points(suggested_formats, slot_format) -> int | None:
    """3/2/1 by position in the list; None when incompatible; 1 for an empty list (rule 4)."""
    formats = list(suggested_formats or [])
    if not formats:
        return 1
    if slot_format not in formats[:3]:
        return None
    return FORMAT_POINTS[formats.index(slot_format)]


def role_points(slot_role, suggested_role) -> int:
    if slot_role is None:
        return 1
    return 2 if slot_role == suggested_role else 0


def match(slots: list[SlotInfo], candidates: list[CandidateInfo]) -> list[Match]:
    """Each candidate, in rank order, takes the free compatible slot with the most points;
    ties go to the earliest slot (rules 4–7)."""
    free = sorted(slots, key=lambda s: (s.scheduled_at, s.id))
    matches: list[Match] = []
    for candidate in candidates:
        best: tuple[int, SlotInfo, int, int] | None = None
        for slot in free:
            fp = format_points(candidate.suggested_formats, slot.format)
            if fp is None:
                continue
            rp = role_points(slot.role, candidate.suggested_role)
            if best is None or fp + rp > best[0]:
                best = (fp + rp, slot, fp, rp)
        if best is not None:
            _, slot, fp, rp = best
            free.remove(slot)
            matches.append(Match(candidate.id, slot.id, fp, rp))
        if not free:
            break
    return matches


# --- persistence ----------------------------------------------------------------------------


@dataclass
class BuildSummary:
    proposed: int
    unfilled: int


def eligible_slots(plan):
    return PlanSlot.objects.filter(
        plan=plan, status=PlanSlot.Status.OPEN, scheduled_at__gt=clock.now()
    ).order_by("scheduled_at", "id")


def build(plan) -> BuildSummary:
    with transaction.atomic():
        Candidate.objects.filter(plan=plan, status=Candidate.Status.PROPOSED).update(
            status=Candidate.Status.CANDIDATE, proposed_slot=None, updated_at=clock.now()
        )
        slots = [SlotInfo(s.pk, s.scheduled_at, s.format, s.role) for s in eligible_slots(plan)]
        candidates = [
            CandidateInfo(c.pk, tuple(c.suggested_formats or ()), c.suggested_role)
            for c in Candidate.objects.filter(
                plan=plan,
                status=Candidate.Status.CANDIDATE,
                duplicate_of__isnull=True,
                rank__isnull=False,
                total_score__gte=conf.min_score(),
            ).order_by("rank", "id")
        ]
        matches = match(slots, candidates)
        for m in matches:
            Candidate.objects.filter(pk=m.candidate_id).update(
                status=Candidate.Status.PROPOSED, proposed_slot_id=m.slot_id, updated_at=clock.now()
            )
    return BuildSummary(proposed=len(matches), unfilled=len(slots) - len(matches))


# --- reading --------------------------------------------------------------------------------


def _iso(value):
    from rest_framework.fields import DateTimeField

    return DateTimeField().to_representation(value)


def slot_dict(slot) -> dict:
    return {
        "id": slot.pk,
        "scheduled_at": _iso(slot.scheduled_at),
        "format": slot.format,
        "role": slot.role,
        "status": slot.status,
    }


def candidate_dict(c) -> dict:
    duplicate = None
    if c.duplicate_of_id:
        d = c.duplicate_of
        duplicate = {"id": d.pk, "title": d.title, "status": d.status}
    return {
        "id": c.pk,
        "kind": c.kind,
        "title": c.title,
        "rank": c.rank,
        "total_score": None if c.total_score is None else f"{c.total_score:.2f}",
        "suggested_formats": c.suggested_formats,
        "suggested_role": c.suggested_role,
        "duplicate_of": duplicate,
    }


def read(plan) -> dict:
    now = clock.now()
    warnings: list[str] = []
    ranked_at = Candidate.objects.filter(plan=plan).aggregate(m=Max("ranked_at"))["m"]
    if ranked_at is None:
        warnings.append("never_ranked")

    assignments, taken_slots = [], set()
    proposed = (
        Candidate.objects.filter(plan=plan, status=Candidate.Status.PROPOSED)
        .select_related("proposed_slot", "duplicate_of")
        .order_by("proposed_slot__scheduled_at", "rank")
    )
    for c in proposed:
        slot = c.proposed_slot
        if slot is None or slot.status != PlanSlot.Status.OPEN or slot.scheduled_at <= now:
            if "slots_changed" not in warnings:
                warnings.append("slots_changed")
            continue
        taken_slots.add(slot.pk)
        fp = format_points(c.suggested_formats, slot.format)
        rp = role_points(slot.role, c.suggested_role)
        assignments.append(
            {
                "slot": slot_dict(slot),
                "candidate": candidate_dict(c),
                "fit": {
                    "format_points": fp or 0,
                    "role_points": rp,
                    "format_match": fp is not None,
                    "role_match": slot.role is not None and slot.role == c.suggested_role,
                },
            }
        )

    open_slots = list(eligible_slots(plan))
    if not open_slots:
        warnings.append("no_open_slots")
    unfilled = [slot_dict(s) for s in open_slots if s.pk not in taken_slots]

    unassigned = [
        candidate_dict(c)
        for c in Candidate.objects.filter(plan=plan, status=Candidate.Status.CANDIDATE)
        .select_related("duplicate_of")
        .order_by("rank", "id")[:50]
    ]
    unassigned.sort(key=lambda c: (c["rank"] is None, c["rank"] or 0, c["id"]))

    reserved = []
    for slot in (
        PlanSlot.objects.filter(plan=plan, content_item__isnull=False)
        .select_related("content_item")
        .order_by("scheduled_at", "id")
    ):
        item = slot.content_item
        reserved.append(
            {**slot_dict(slot), "content_item": {"id": item.pk, "title": item.title, "status": item.status}}
        )

    return {
        "plan": {
            "id": plan.pk,
            "status": plan.status,
            "week_start": plan.week_start.isoformat(),
            "week_end": plan.week_end.isoformat(),
        },
        "ranked_at": _iso(ranked_at) if ranked_at else None,
        "autopilot": bool((plan.account.autopilot or {}).get("selection")),
        "assignments": assignments,
        "unfilled_slots": unfilled,
        "unassigned_candidates": unassigned,
        "reserved_slots": reserved,
        "warnings": warnings,
    }

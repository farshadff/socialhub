"""Candidate builder (E03-S02 rules 4–8).

`build(plan)` upserts one candidate per (plan, source record), saves the copied fields at
once, deletes stale candidates, and returns the candidates to score with evidence and
freshness computed in memory. Scores are written later, in the rank job's final transaction.
New candidate kinds are one more `_collect_*` function and a `Candidate.kind` value.
"""

from dataclasses import dataclass, field
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Q

from apps.core import clock

from .. import conf
from ..models import Candidate, FeedItem, RepurposeTask
from . import scoring

ACTIVE = (Candidate.Status.CANDIDATE, Candidate.Status.PROPOSED)
MAX_TREND_SOURCES = 8


@dataclass
class Draft:
    kind: str
    record: object
    title: str
    summary: str
    suggested_formats: list
    sources: list
    evidence: int
    freshness: int
    candidate: Candidate | None = None

    @property
    def pre_score(self) -> float:
        return scoring.pre_score(self.evidence, self.freshness)

    @property
    def fk(self) -> dict:
        name = {"trend": "topic", "feed_item": "feed_item", "repurpose": "repurpose_task"}[self.kind]
        return {name: self.record}


@dataclass
class BuildResult:
    to_score: list[Candidate] = field(default_factory=list)
    created: int = 0
    rescored: int = 0
    removed: int = 0
    not_scored: int = 0


def _trim(value: str | None, limit: int) -> str:
    value = (value or "").strip()
    return value[:limit]


def _join(*parts) -> str:
    return "\n".join(p.strip() for p in parts if p and p.strip())


# --- collecting -----------------------------------------------------------------------------


def included_topics(account, now):
    from apps.research.models import TrendTopic

    cutoff = now - timedelta(days=conf.topic_max_age_days())
    topics = (
        TrendTopic.objects.filter(
            account=account, status__in=["new", "shortlisted"], created_at__gte=cutoff
        )
        .prefetch_related("signals")
        .order_by("id")
    )
    if settings.SOCIALHUB_AI_TEXT_PROVIDER != "fake":
        from apps.research.services.synthesis import fixture_runs, fixture_signals

        topics = topics.exclude(run__job_id__in=fixture_runs("research.synthesize_topics"))
        topics = topics.exclude(signals__in=fixture_signals())
    return topics


def _trend_reference_time(topic):
    signals = list(topic.signals.all())
    published = [s.published_at for s in signals if s.published_at]
    if published:
        return max(published)
    captured = [s.captured_at for s in signals if s.captured_at]
    return max(captured) if captured else topic.created_at


def _trend_sources(topic) -> list[dict]:
    signals = [s for s in topic.signals.all() if s.url]
    signals.sort(key=lambda s: s.published_at or s.captured_at or topic.created_at, reverse=True)
    return [{"title": s.title or s.url, "url": s.url} for s in signals[:MAX_TREND_SOURCES]]


def _collect_trends(topics, now) -> list[Draft]:
    half_life = conf.half_life_days()["trend"]
    return [
        Draft(
            kind=Candidate.Kind.TREND,
            record=topic,
            title=_trim(topic.title, 200),
            summary=_trim(_join(topic.summary, topic.why_now), 1500),
            suggested_formats=list(topic.suggested_formats or []),
            sources=_trend_sources(topic),
            evidence=scoring.trend_evidence(topic.evidence_score),
            freshness=scoring.freshness(_trend_reference_time(topic), now, half_life),
        )
        for topic in topics
    ]


def _collect_feed_items(account, keywords, now) -> list[Draft]:
    half_life = conf.half_life_days()["feed_item"]
    items = FeedItem.objects.filter(account=account, status=FeedItem.Status.ELIGIBLE).order_by("id")
    return [
        Draft(
            kind=Candidate.Kind.FEED_ITEM,
            record=item,
            title=_trim(item.title, 200),
            summary=_trim(item.summary, 1500),
            suggested_formats=[],
            sources=[{"title": item.title, "url": item.url}] if item.url else [],
            evidence=scoring.feed_item_evidence(
                url=item.url, summary=item.summary, title=item.title, trend_keywords=keywords
            ),
            freshness=scoring.freshness(item.published_at or item.created_at, now, half_life),
        )
        for item in items
    ]


def _repurpose_sources(task) -> list[dict]:
    publication = task.source_publication
    content_item = publication.content_item
    sources: list[dict] = []
    brief = getattr(content_item, "current_brief", None)  # added by E04
    for ref in getattr(brief, "references", None) or []:
        if isinstance(ref, dict) and ref.get("url"):
            sources.append({"title": ref.get("title") or ref["url"], "url": ref["url"]})
    if publication.permalink:
        sources.append({"title": "Original post", "url": publication.permalink})
    return sources


def _collect_repurpose(account, now) -> list[Draft]:
    half_life = conf.half_life_days()["repurpose"]
    tasks = (
        RepurposeTask.objects.filter(
            account=account,
            status__in=[RepurposeTask.Status.OPEN, RepurposeTask.Status.IN_SELECTION],
            expires_at__gt=now,
        )
        .select_related("source_publication__content_item", "evaluation")
        .order_by("id")
    )
    drafts = []
    for task in tasks:
        content_item = task.source_publication.content_item
        ratio = task.evaluation.baseline_ratio if task.evaluation else None
        drafts.append(
            Draft(
                kind=Candidate.Kind.REPURPOSE,
                record=task,
                title=_trim(f"Repurpose: {content_item.title}", 200),
                summary=_trim(_join(task.reason, task.suggested_angle), 1500),
                suggested_formats=list(task.suggested_formats or []),
                sources=_repurpose_sources(task),
                evidence=scoring.repurpose_evidence(ratio),
                freshness=scoring.freshness(task.created_at, now, half_life),
            )
        )
    return drafts


def collect(plan, now) -> list[Draft]:
    topics = list(included_topics(plan.account, now))
    keywords = [kw for topic in topics for kw in (topic.keywords or [])]
    return [
        *_collect_trends(topics, now),
        *_collect_feed_items(plan.account, keywords, now),
        *_collect_repurpose(plan.account, now),
    ]


# --- building -------------------------------------------------------------------------------


def _source_q(drafts: list[Draft]) -> Q:
    by_kind: dict[str, list[int]] = {"topic": [], "feed_item": [], "repurpose_task": []}
    for draft in drafts:
        (name, record), = draft.fk.items()
        by_kind[name].append(record.pk)
    return (
        Q(topic_id__in=by_kind["topic"])
        | Q(feed_item_id__in=by_kind["feed_item"])
        | Q(repurpose_task_id__in=by_kind["repurpose_task"])
    )


def _existing_key(candidate: Candidate):
    return (candidate.kind, candidate.topic_id or candidate.feed_item_id or candidate.repurpose_task_id)


def build(plan) -> BuildResult:
    now = clock.now()
    drafts = collect(plan, now)
    result = BuildResult()

    with transaction.atomic():
        # Rule 6: an active candidate whose source is no longer included is deleted.
        stale = Candidate.objects.filter(plan=plan, status__in=ACTIVE).exclude(
            topic__isnull=True, feed_item__isnull=True, repurpose_task__isnull=True,
        ).exclude(content_items__isnull=False)
        if drafts:
            stale = stale.exclude(_source_q(drafts))
        result.removed = stale.count()
        stale.delete()

        existing = {
            _existing_key(c): c
            for c in Candidate.objects.filter(plan=plan).select_for_update()
        }
        scorable: list[Draft] = []
        for draft in drafts:
            candidate = existing.get((draft.kind, draft.record.pk))
            if candidate is not None and candidate.status not in ACTIVE:
                continue  # selected and rejected candidates are left untouched (rule 5)
            draft.candidate = candidate
            scorable.append(draft)

        # Rule 8: keep the best by pre-score; existing candidates first on ties.
        scorable.sort(key=lambda d: (-d.pre_score, d.candidate is None, d.kind, d.record.pk))
        cap = conf.max_candidates()
        kept, result.not_scored = scorable[:cap], max(0, len(scorable) - cap)

        for draft in kept:
            copied = {
                "title": draft.title,
                "summary": draft.summary,
                "suggested_formats": draft.suggested_formats,
                "sources": draft.sources,
            }
            if draft.candidate is None:
                candidate = Candidate.objects.create(
                    account=plan.account, plan=plan, kind=draft.kind, **draft.fk, **copied
                )
                result.created += 1
                if (
                    draft.kind == Candidate.Kind.REPURPOSE
                    and draft.record.status == RepurposeTask.Status.OPEN
                ):
                    RepurposeTask.objects.filter(
                        pk=draft.record.pk, status=RepurposeTask.Status.OPEN
                    ).update(status=RepurposeTask.Status.IN_SELECTION, updated_at=now)
            else:
                candidate = draft.candidate
                if not draft.suggested_formats:
                    # The source has no formats of its own: keep the AI's from the last run
                    # until this run's goal-fit result replaces them (rule 16).
                    copied.pop("suggested_formats")
                for name, value in copied.items():
                    setattr(candidate, name, value)
                candidate.save(update_fields=[*copied, "updated_at"])
                result.rescored += 1
            candidate.evidence_score = draft.evidence
            candidate.freshness_score = draft.freshness
            candidate.own_formats = list(draft.suggested_formats)
            result.to_score.append(candidate)
    return result

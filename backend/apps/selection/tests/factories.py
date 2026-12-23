"""Test factories shared by selection and content tests; later epics reuse `make_item`."""

import hashlib
import itertools
from datetime import timedelta

from django.contrib.auth import get_user_model

from apps.accounts.models import InstagramAccount
from apps.content.models import ContentItem
from apps.content.services import pipeline
from apps.core import clock
from apps.planning.models import PlanSlot, WeeklyPlan
from apps.planning.services import current_week_start
from apps.publishing.models import Publication
from apps.research.models import TrendSignal, TrendTopic
from apps.selection.models import Candidate, FeedItem, FeedSource, RepurposeTask

_seq = itertools.count(1)


def n() -> int:
    return next(_seq)


def make_user(username=None, *, superuser=False):
    User = get_user_model()
    username = username or f"user{n()}"
    if superuser:
        return User.objects.create_superuser(username=username, password="x", first_name="Ada")
    return User.objects.create_user(username=username, password="x", first_name="Sara")


def make_account(handle=None, **fields) -> InstagramAccount:
    return InstagramAccount.objects.create(
        handle=handle or f"brand{n()}", display_name="Brand", **fields
    )


def make_plan(account=None, *, status="active", weeks_ahead=0, user=None, **fields) -> WeeklyPlan:
    account = account or make_account()
    start = current_week_start(account) + timedelta(weeks=weeks_ahead)
    return WeeklyPlan.objects.create(
        account=account,
        week_start=start,
        week_end=start + timedelta(days=6),
        status=status,
        title=f"Week of {start}",
        objective=fields.pop("objective", "Grow saves with practical home-office tips."),
        audience_summary=fields.pop("audience_summary", "People working from home."),
        created_by=user or make_user(),
        **fields,
    )


def make_slot(plan, *, at=None, hours=24, format="reel", role=None, status="open") -> PlanSlot:
    at = at or clock.now() + timedelta(hours=hours, minutes=n())
    return PlanSlot.objects.create(
        plan=plan, scheduled_at=at, format=format, role=role, status=status
    )


def make_signal(account, *, url=None, title="Signal", published_at=None, captured_at=None):
    url = f"https://example.org/s/{n()}" if url is None else url
    return TrendSignal.objects.create(
        account=account,
        kind="manual",
        url=url,
        title=title,
        published_at=published_at,
        captured_at=captured_at or clock.now(),
        fingerprint=hashlib.sha256(f"{url}{n()}".encode()).hexdigest(),
    )


def make_topic(
    account,
    title=None,
    *,
    status="shortlisted",
    evidence=70,
    keywords=(),
    formats=("reel",),
    signals=None,
    plan=None,
) -> TrendTopic:
    topic = TrendTopic.objects.create(
        account=account,
        plan=plan,
        title=title or f"Topic {n()}",
        summary="A trend worth covering.",
        why_now="Interest doubled this week.",
        suggested_formats=list(formats),
        keywords=list(keywords),
        evidence_score=evidence,
        status=status,
        origin="manual",
    )
    for signal in signals if signals is not None else [make_signal(account)]:
        topic.signals.add(signal)
    return topic


def make_source(account, *, kind="rss", name=None, url="https://example.com/feed.xml", config=None):
    config = config if config is not None else {"auto_eligible": True, "max_age_days": 14}
    return FeedSource.objects.create(
        account=account,
        kind=kind,
        name=name or f"Source {n()}",
        url="" if kind == "manual" else url,
        config=config,
    )


def make_feed_item(
    account,
    title=None,
    *,
    source=None,
    status="eligible",
    url="",
    summary="",
    published_at=None,
) -> FeedItem:
    source = source or make_source(account)
    return FeedItem.objects.create(
        account=account,
        source=source,
        external_id=f"ext-{n()}",
        title=title or f"Feed item {n()}",
        summary=summary,
        url=url,
        published_at=published_at,
        status=status,
    )


def make_candidate(plan, *, kind="feed_item", record=None, status="candidate", **fields):
    if record is None:
        if kind == "trend":
            record = make_topic(plan.account)
        elif kind == "feed_item":
            # A selected candidate's feed item is `used`, so it never re-enters ranking.
            record = make_feed_item(
                plan.account, status="used" if status == "selected" else "eligible"
            )
        else:
            record = make_repurpose_task(plan.account)
    fk = {"trend": "topic", "feed_item": "feed_item", "repurpose": "repurpose_task"}[kind]
    fields.setdefault("title", getattr(record, "title", None) or f"Candidate {n()}")
    return Candidate.objects.create(
        account=plan.account, plan=plan, kind=kind, status=status, **{fk: record}, **fields
    )


_UNSET = object()


def make_item(status="selected", *, plan=None, slot=_UNSET, candidate=None, **fields) -> ContentItem:
    """A content item in any status, with the account, plan, slot and candidate it needs.

    Pass `slot=None` for an item without a slot.
    """
    plan = plan or (candidate.plan if candidate else make_plan())
    slot = make_slot(plan, status="reserved") if slot is _UNSET else slot
    candidate = candidate or make_candidate(plan, status="selected")
    item = pipeline.create_item(
        account=plan.account,
        plan=plan,
        slot=slot,
        candidate=candidate,
        title=fields.pop("title", candidate.title),
        format=fields.pop("format", slot.format if slot else "reel"),
        media_kind=fields.pop("media_kind", "video"),
        production_mode=fields.pop("production_mode", "motion"),
        role=fields.pop("role", None),
        actor=fields.pop("actor", None),
    )
    if status != "selected" or fields:
        ContentItem.objects.filter(pk=item.pk).update(status=status, **fields)
        item.refresh_from_db()
    return item


def make_publication(item, *, published_at=None, permalink="https://www.instagram.com/p/abc/"):
    return Publication.objects.create(
        content_item=item,
        account=item.account,
        format=item.format,
        scheduled_at=published_at or clock.now(),
        status="published" if published_at else "scheduled",
        permalink=permalink,
        published_at=published_at,
    )


def make_repurpose_task(account, *, ratio=None, status="open", formats=("reel",)) -> RepurposeTask:
    from apps.analytics.models import PerformanceEvaluation

    old_plan = make_plan(account, status="closed", weeks_ahead=-2)
    source_item = make_item("published", plan=old_plan, title=f"Three packing mistakes {n()}")
    publication = make_publication(source_item, published_at=clock.now() - timedelta(days=40))
    evaluation = None
    if ratio is not None:
        evaluation = PerformanceEvaluation.objects.create(
            publication=publication,
            checkpoint="7d",
            primary_metric="saves",
            value=200,
            baseline_ratio=ratio,
            verdict="outperforming",
            evaluated_at=clock.now(),
        )
    return RepurposeTask.objects.create(
        account=account,
        source_publication=publication,
        evaluation=evaluation,
        reason="Saves were 2.1× the baseline.",
        suggested_angle="Turn it into a checklist.",
        suggested_formats=list(formats),
        status=status,
        expires_at=clock.now() + timedelta(days=30),
    )

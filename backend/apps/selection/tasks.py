"""Celery tasks for selection. Thin wrappers: load records, call services."""

import logging

from celery import shared_task

from apps.core import jobs
from apps.core.jobs import JobError, job_task
from apps.planning.models import WeeklyPlan

from . import jobs as _kinds  # noqa: F401  registers the job kinds before the decorators run
from .models import FeedSource
from .readers import ReaderError
from .services import feeds, ranking

logger = logging.getLogger(__name__)


@job_task("feeds.sync")
def sync_source(ctx, **payload):
    source = FeedSource.objects.select_related("account").get(pk=ctx.job.target_id)
    ctx.progress(10, "Reading the feed")
    try:
        result = feeds.sync(source)
    except ReaderError as exc:
        raise JobError("feed_sync_failed", exc.code) from exc
    ctx.succeed(result)


@shared_task(name="feeds.sync_active_sources")
def sync_active_sources() -> int:
    """Hourly: one `feeds.sync` job per active feed of an active account (E03-S01)."""
    started = 0
    sources = FeedSource.objects.filter(
        active=True,
        kind__in=[FeedSource.Kind.RSS, FeedSource.Kind.JSON_API],
        account__status="active",
    ).select_related("account")
    for source in sources:
        try:
            jobs.start_job("feeds.sync", target_id=source.pk, account=source.account)
            started += 1
        except jobs.JobInProgress:
            continue
        except Exception:
            logger.exception("feed_sync_schedule_failed source=%s", source.pk)
    return started


@job_task("selection.rank")
def rank(ctx, **payload):
    plan = WeeklyPlan.objects.select_related("account").get(pk=ctx.job.target_id)
    ctx.succeed(ranking.run(plan, ctx))

"""Job kinds owned by selection (E03-S01, E03-S02)."""

from apps.core.jobs import register_job_kind

register_job_kind(
    "feeds.sync",
    task="feeds.sync_source",
    queue="default",
    timeout_seconds=600,
    target_type="feed_source",
    prunable=True,
)
register_job_kind(
    "selection.rank",
    task="selection.rank",
    queue="default",
    timeout_seconds=1800,
    target_type="plan",
)

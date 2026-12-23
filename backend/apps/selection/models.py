"""Selection tables (DATA-MODEL.md section 6): feeds, repurpose tasks and candidates."""

from django.conf import settings
from django.db import models
from django.db.models.functions import Lower

from apps.planning.models import Role
from apps.core.models import TimestampedModel

MAX_SOURCES_PER_ACCOUNT = 20
MANUAL_SOURCE_NAME = "Manual items"


class FeedSource(TimestampedModel):
    class Kind(models.TextChoices):
        RSS = "rss", "RSS or Atom feed"
        JSON_API = "json_api", "JSON endpoint"
        MANUAL = "manual", "Manual"

    account = models.ForeignKey(
        "accounts.InstagramAccount", on_delete=models.CASCADE, related_name="feed_sources"
    )
    kind = models.CharField(max_length=10, choices=Kind.choices)
    name = models.CharField(max_length=80)
    url = models.CharField(max_length=500, blank=True, default="")
    config = models.JSONField(default=dict, blank=True)
    active = models.BooleanField(default=True)
    last_synced_at = models.DateTimeField(null=True, blank=True)
    last_status = models.CharField(max_length=40, null=True, blank=True)

    class Meta:
        ordering = ["name", "id"]
        constraints = [
            models.UniqueConstraint(Lower("name"), "account", name="feed_source_unique_name"),
            models.UniqueConstraint(
                fields=["account"],
                condition=models.Q(kind="manual"),
                name="feed_source_one_manual",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.kind})"


class FeedItem(TimestampedModel):
    class Status(models.TextChoices):
        NEW = "new", "New"
        ELIGIBLE = "eligible", "Eligible"
        IGNORED = "ignored", "Ignored"
        USED = "used", "Used"

    account = models.ForeignKey(
        "accounts.InstagramAccount", on_delete=models.CASCADE, related_name="feed_items"
    )
    source = models.ForeignKey(FeedSource, on_delete=models.CASCADE, related_name="items")
    external_id = models.CharField(max_length=500)
    title = models.CharField(max_length=300)
    summary = models.TextField(max_length=2000, blank=True, default="")
    url = models.TextField(blank=True, default="")
    image_url = models.TextField(blank=True, default="")
    published_at = models.DateTimeField(null=True, blank=True)
    payload = models.JSONField(default=dict, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.NEW)

    class Meta:
        ordering = ["-published_at", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["source", "external_id"], name="feed_item_unique"),
        ]
        indexes = [
            models.Index(
                "account", "status", models.F("published_at").desc(),
                name="feed_item_account_status_pub",
            ),
        ]

    def __str__(self) -> str:
        return self.title


class RepurposeTask(TimestampedModel):
    """Created by E10-S04; read by ranking (E03-S02) and marked `used` by confirm (E03-S03)."""

    class Status(models.TextChoices):
        OPEN = "open", "Open"
        IN_SELECTION = "in_selection", "In selection"
        USED = "used", "Used"
        DISMISSED = "dismissed", "Dismissed"

    account = models.ForeignKey(
        "accounts.InstagramAccount", on_delete=models.CASCADE, related_name="repurpose_tasks"
    )
    source_publication = models.ForeignKey(
        "publishing.Publication", on_delete=models.PROTECT, related_name="repurpose_tasks"
    )
    evaluation = models.ForeignKey(
        "analytics.PerformanceEvaluation",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="repurpose_tasks",
    )
    reason = models.TextField(blank=True, default="")
    suggested_angle = models.TextField(blank=True, default="")
    suggested_formats = models.JSONField(default=list, blank=True)
    status = models.CharField(max_length=14, choices=Status.choices, default=Status.OPEN)
    dismiss_reason = models.TextField(blank=True, default="")
    expires_at = models.DateTimeField()
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["source_publication"],
                condition=models.Q(status__in=["open", "in_selection"]),
                name="repurpose_one_live_per_publication",
            ),
        ]
        indexes = [models.Index(fields=["account", "status"], name="repurpose_account_status")]


class Candidate(TimestampedModel):
    class Kind(models.TextChoices):
        TREND = "trend", "Trend"
        FEED_ITEM = "feed_item", "Feed item"
        REPURPOSE = "repurpose", "Repurpose"

    class Status(models.TextChoices):
        CANDIDATE = "candidate", "Candidate"
        PROPOSED = "proposed", "Proposed"
        SELECTED = "selected", "Selected"
        REJECTED = "rejected", "Rejected"

    account = models.ForeignKey(
        "accounts.InstagramAccount", on_delete=models.CASCADE, related_name="candidates"
    )
    plan = models.ForeignKey(
        "planning.WeeklyPlan", on_delete=models.CASCADE, related_name="candidates"
    )
    kind = models.CharField(max_length=10, choices=Kind.choices)
    topic = models.ForeignKey(
        "research.TrendTopic",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="candidates",
    )
    feed_item = models.ForeignKey(
        FeedItem, on_delete=models.PROTECT, null=True, blank=True, related_name="candidates"
    )
    repurpose_task = models.ForeignKey(
        RepurposeTask,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="candidates",
    )
    title = models.CharField(max_length=200)
    summary = models.TextField(max_length=1500, blank=True, default="")
    suggested_formats = models.JSONField(default=list, blank=True)
    suggested_role = models.CharField(max_length=12, choices=Role.choices, null=True, blank=True)
    sources = models.JSONField(default=list, blank=True)
    evidence_score = models.PositiveSmallIntegerField(null=True, blank=True)
    goal_fit_score = models.PositiveSmallIntegerField(null=True, blank=True)
    freshness_score = models.PositiveSmallIntegerField(null=True, blank=True)
    total_score = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    rationale = models.TextField(max_length=600, blank=True, default="")
    duplicate_of = models.ForeignKey(
        "content.ContentItem",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    rank = models.PositiveIntegerField(null=True, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.CANDIDATE)
    proposed_slot = models.ForeignKey(
        "planning.PlanSlot",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    ranked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["rank", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["plan", "topic"],
                condition=models.Q(topic__isnull=False),
                name="candidate_unique_topic",
            ),
            models.UniqueConstraint(
                fields=["plan", "feed_item"],
                condition=models.Q(feed_item__isnull=False),
                name="candidate_unique_feed_item",
            ),
            models.UniqueConstraint(
                fields=["plan", "repurpose_task"],
                condition=models.Q(repurpose_task__isnull=False),
                name="candidate_unique_repurpose_task",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(topic__isnull=True, feed_item__isnull=True,
                             repurpose_task__isnull=True)  # candidates created before source links
                    | models.Q(
                        kind="trend",
                        topic__isnull=False,
                        feed_item__isnull=True,
                        repurpose_task__isnull=True,
                    )
                    | models.Q(
                        kind="feed_item",
                        topic__isnull=True,
                        feed_item__isnull=False,
                        repurpose_task__isnull=True,
                    )
                    | models.Q(
                        kind="repurpose",
                        topic__isnull=True,
                        feed_item__isnull=True,
                        repurpose_task__isnull=False,
                    )
                ),
                name="candidate_one_source_matching_kind",
            ),
        ]
        indexes = [models.Index(fields=["plan", "status", "rank"], name="candidate_plan_status_rank")]

    def __str__(self) -> str:
        return f"#{self.rank or '—'} {self.title} ({self.kind}, {self.status})"

    @property
    def source_record(self):
        return self.topic or self.feed_item or self.repurpose_task

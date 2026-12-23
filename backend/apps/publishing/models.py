"""Publication (DATA-MODEL.md section 9), data layer only.

Created ahead of E08 because `RepurposeTask.source_publication` (E03-S02) and the
"published in the last 30 days" duplicate rule need it. E08-S01 adds `content_version`
(FK ContentVersion, created with E06) and all services; the Phase 2 fields come with Phase 2.
"""

from django.db import models

from apps.planning.models import Format
from apps.core.models import TimestampedModel


class Publication(TimestampedModel):
    class Status(models.TextChoices):
        SCHEDULED = "scheduled", "Scheduled"
        PUBLISHED = "published", "Published"
        CANCELLED = "cancelled", "Cancelled"
        # Phase 2, never written in Phase 1.
        PUBLISHING = "publishing", "Publishing"
        VERIFYING = "verifying", "Verifying"
        FAILED = "failed", "Failed"

    class Delivery(models.TextChoices):
        MANUAL = "manual", "Manual"
        PROVIDER = "provider", "Provider"  # Phase 2

    content_item = models.OneToOneField(
        "content.ContentItem", on_delete=models.PROTECT, related_name="publication"
    )
    account = models.ForeignKey(
        "accounts.InstagramAccount", on_delete=models.PROTECT, related_name="publications"
    )
    slot = models.ForeignKey(
        "planning.PlanSlot", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    format = models.CharField(max_length=12, choices=Format.choices)
    scheduled_at = models.DateTimeField()
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.SCHEDULED)
    delivery = models.CharField(max_length=10, choices=Delivery.choices, default=Delivery.MANUAL)
    caption_fingerprint = models.CharField(max_length=32, blank=True, default="")
    remote_media_id = models.CharField(max_length=64, null=True, blank=True)
    remote_shortcode = models.CharField(max_length=64, null=True, blank=True)
    permalink = models.TextField(null=True, blank=True)
    published_at = models.DateTimeField(null=True, blank=True)
    published_via = models.CharField(max_length=10, null=True, blank=True)
    next_metrics_checkpoint = models.CharField(max_length=6, null=True, blank=True)
    next_metrics_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["scheduled_at", "id"]
        indexes = [
            models.Index(fields=["status", "scheduled_at"], name="pub_status_time"),
            models.Index(fields=["account", "status", "scheduled_at"], name="pub_account_status_time"),
            models.Index(fields=["account", "published_at"], name="pub_account_published"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["remote_shortcode"],
                condition=models.Q(remote_shortcode__isnull=False),
                name="pub_unique_shortcode",
            ),
        ]

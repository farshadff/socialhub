"""PerformanceEvaluation (DATA-MODEL.md section 10), data layer only.

Created ahead of E10 because `RepurposeTask.evaluation` and the repurpose evidence score
(E03-S02 rule 11, `baseline_ratio`) need it. E10-S01 adds the services and the other tables.
"""

from django.db import models

from apps.planning.models import Metric
from apps.core.models import TimestampedModel


class PerformanceEvaluation(TimestampedModel):
    class GoalSource(models.TextChoices):
        PER_POST_FORMAT = "per_post_format", "Per-post goal for the format"
        PER_POST_ALL = "per_post_all", "Per-post goal for all formats"
        WEEK_TOTAL_SHARE = "week_total_share", "Share of the week total"
        NONE = "none", "None"

    class GoalResult(models.TextChoices):
        MET = "met", "Met"
        MISSED = "missed", "Missed"
        NO_GOAL = "no_goal", "No goal"
        NOT_MEASURED = "not_measured", "Not measured"

    class Verdict(models.TextChoices):
        OUTPERFORMING = "outperforming", "Outperforming"
        ON_PAR = "on_par", "On par"
        UNDERPERFORMING = "underperforming", "Underperforming"
        INSUFFICIENT_DATA = "insufficient_data", "Insufficient data"

    publication = models.ForeignKey(
        "publishing.Publication", on_delete=models.CASCADE, related_name="evaluations"
    )
    checkpoint = models.CharField(max_length=6)
    primary_metric = models.CharField(max_length=20, choices=Metric.choices)
    value = models.IntegerField(null=True, blank=True)
    goal_target = models.IntegerField(null=True, blank=True)
    goal_source = models.CharField(max_length=20, choices=GoalSource.choices, default="none")
    goal_result = models.CharField(max_length=14, choices=GoalResult.choices, default="no_goal")
    baseline_value = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    baseline_sample_size = models.PositiveIntegerField(default=0)
    baseline_samples = models.JSONField(default=list, blank=True)
    baseline_ratio = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    verdict = models.CharField(max_length=20, choices=Verdict.choices)
    metrics = models.JSONField(default=dict, blank=True)
    evaluated_at = models.DateTimeField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["publication", "checkpoint"], name="evaluation_unique_checkpoint"
            ),
        ]
        indexes = [models.Index(fields=["verdict", "evaluated_at"], name="evaluation_verdict_time")]

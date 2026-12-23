from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import URLValidator
from rest_framework import serializers
from rest_framework.exceptions import ErrorDetail

from apps.accounts.models import InstagramAccount

from .models import MAX_SOURCES_PER_ACCOUNT, Candidate, FeedItem, FeedSource
from .services import feeds
from .services.proposal import slot_dict

_url = URLValidator(schemes=["http", "https"])


def _fail(field: str, code: str):
    return serializers.ValidationError({field: [ErrorDetail(code, code=code)]})


def _check_url(value: str, field: str = "url") -> None:
    try:
        _url(value)
    except DjangoValidationError:
        raise _fail(field, "invalid") from None


def _score(value):
    return None if value is None else f"{value:.2f}"


# --- feed sources ---------------------------------------------------------------------------


class FeedSourceSerializer(serializers.ModelSerializer):
    account = serializers.PrimaryKeyRelatedField(queryset=InstagramAccount.objects.all())
    kind = serializers.ChoiceField(choices=FeedSource.Kind.choices)
    name = serializers.CharField(min_length=1, max_length=80, trim_whitespace=True)
    url = serializers.CharField(max_length=500, allow_blank=True, required=False, default="")
    config = serializers.JSONField(required=False, default=dict)
    item_counts = serializers.SerializerMethodField()

    class Meta:
        model = FeedSource
        fields = [
            "id",
            "account",
            "kind",
            "name",
            "url",
            "config",
            "active",
            "last_synced_at",
            "last_status",
            "item_counts",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["last_synced_at", "last_status", "created_at", "updated_at"]
        # Name uniqueness and the one-manual-source rule are checked in validate() with the
        # codes the API defines (`unique` on name, `limit_reached` on account).
        validators = []

    def get_item_counts(self, source):
        if hasattr(source, "count_new"):
            return {status: getattr(source, f"count_{status}") for status in FeedItem.Status.values}
        counts = {status: 0 for status in FeedItem.Status.values}
        for status in source.items.values_list("status", flat=True):
            counts[status] += 1
        return counts

    def to_representation(self, source):
        data = super().to_representation(source)
        if source.kind == FeedSource.Kind.JSON_API:
            data["config"] = {
                **data["config"],
                "auth_header_present": bool(feeds.auth_header_present(source.config)),
            }
        return data

    def validate(self, attrs):
        instance = self.instance
        if instance is not None:
            for field in ("kind", "account"):
                if field in attrs and attrs[field] != getattr(instance, field):
                    raise _fail(field, "immutable")
        kind = attrs.get("kind", instance.kind if instance else None)
        account = attrs.get("account", instance.account if instance else None)

        url = attrs.get("url", instance.url if instance else "")
        if kind == FeedSource.Kind.MANUAL:
            if url:
                raise _fail("url", "invalid")
        else:
            if not url:
                raise _fail("url", "required")
            _check_url(url)

        if "config" in attrs or instance is None:
            attrs["config"] = feeds.clean_config(kind, attrs.get("config") or {})

        name = attrs.get("name")
        if name is not None:
            clash = FeedSource.objects.filter(account=account, name__iexact=name)
            if instance is not None:
                clash = clash.exclude(pk=instance.pk)
            if clash.exists():
                raise _fail("name", "unique")

        if instance is None:
            existing = FeedSource.objects.filter(account=account)
            if existing.count() >= MAX_SOURCES_PER_ACCOUNT or (
                kind == FeedSource.Kind.MANUAL and existing.filter(kind=kind).exists()
            ):
                raise _fail("account", "limit_reached")
        return attrs


# --- feed items -----------------------------------------------------------------------------


class FeedItemSerializer(serializers.ModelSerializer):
    source = serializers.SerializerMethodField()
    content_item = serializers.SerializerMethodField()

    class Meta:
        model = FeedItem
        fields = [
            "id",
            "account",
            "source",
            "external_id",
            "title",
            "summary",
            "url",
            "image_url",
            "published_at",
            "status",
            "content_item",
            "created_at",
            "updated_at",
        ]

    def get_source(self, item):
        return {"id": item.source_id, "name": item.source.name, "kind": item.source.kind}

    def get_content_item(self, item):
        item_id = getattr(item, "latest_content_item_id", None)
        if item_id is None:
            return None
        return {"id": item_id, "status": item.latest_content_item_status}


_TEXT_FIELDS = ("title", "summary", "url", "image_url", "published_at")


class FeedItemTextSerializer(serializers.Serializer):
    title = serializers.CharField(min_length=3, max_length=300, trim_whitespace=True)
    summary = serializers.CharField(max_length=2000, allow_blank=True, required=False, default="")
    url = serializers.CharField(max_length=2000, allow_blank=True, required=False, default="")
    image_url = serializers.CharField(
        max_length=2000, allow_blank=True, required=False, default=""
    )
    published_at = serializers.DateTimeField(allow_null=True, required=False, default=None)

    def validate_url(self, value):
        if value:
            _check_url(value, "url")
        return value

    def validate_image_url(self, value):
        if value:
            _check_url(value, "image_url")
        return value


class ManualFeedItemSerializer(FeedItemTextSerializer):
    account = serializers.PrimaryKeyRelatedField(queryset=InstagramAccount.objects.all())


class FeedItemPatchSerializer(FeedItemTextSerializer):
    title = serializers.CharField(min_length=3, max_length=300, trim_whitespace=True, required=False)
    summary = serializers.CharField(max_length=2000, allow_blank=True, required=False)
    url = serializers.CharField(max_length=2000, allow_blank=True, required=False)
    image_url = serializers.CharField(max_length=2000, allow_blank=True, required=False)
    published_at = serializers.DateTimeField(allow_null=True, required=False)
    status = serializers.ChoiceField(choices=FeedItem.Status.choices, required=False)

    def validate(self, attrs):
        item = self.instance
        if item.source.kind != FeedSource.Kind.MANUAL:
            errors = {
                name: [ErrorDetail("read_only", code="read_only")]
                for name in _TEXT_FIELDS
                if name in self.initial_data
            }
            if errors:
                raise serializers.ValidationError(errors)
        return attrs


# --- candidates -----------------------------------------------------------------------------


class CandidateSerializer(serializers.ModelSerializer):
    topic = serializers.SerializerMethodField()
    feed_item = serializers.SerializerMethodField()
    repurpose_task = serializers.SerializerMethodField()
    total_score = serializers.SerializerMethodField()
    duplicate_of = serializers.SerializerMethodField()
    proposed_slot = serializers.SerializerMethodField()

    class Meta:
        model = Candidate
        fields = [
            "id",
            "account",
            "plan",
            "kind",
            "topic",
            "feed_item",
            "repurpose_task",
            "title",
            "summary",
            "suggested_formats",
            "suggested_role",
            "sources",
            "evidence_score",
            "goal_fit_score",
            "freshness_score",
            "total_score",
            "rationale",
            "duplicate_of",
            "rank",
            "status",
            "proposed_slot",
            "ranked_at",
            "created_at",
            "updated_at",
        ]

    def get_topic(self, c):
        t = c.topic
        return None if t is None else {"id": t.pk, "title": t.title, "status": t.status}

    def get_feed_item(self, c):
        f = c.feed_item
        return None if f is None else {"id": f.pk, "title": f.title, "status": f.status}

    def get_repurpose_task(self, c):
        task = c.repurpose_task
        if task is None:
            return None
        pub = task.source_publication
        return {
            "id": task.pk,
            "status": task.status,
            "source_publication": {"id": pub.pk, "permalink": pub.permalink},
        }

    def get_total_score(self, c):
        return _score(c.total_score)

    def get_duplicate_of(self, c):
        d = c.duplicate_of
        return None if d is None else {"id": d.pk, "title": d.title, "status": d.status}

    def get_proposed_slot(self, c):
        s = c.proposed_slot
        if s is None:
            return None
        data = slot_dict(s)
        data.pop("status")
        return data


class CandidatePatchSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=Candidate.Status.choices)

    def validate(self, attrs):
        extra = {
            name: [ErrorDetail("read_only", code="read_only")]
            for name in self.initial_data
            if name != "status"
        }
        if extra:
            raise serializers.ValidationError(extra)
        return attrs


# --- rank, proposal, confirm ----------------------------------------------------------------


class RankRequestSerializer(serializers.Serializer):
    plan = serializers.IntegerField()


class AssignmentSerializer(serializers.Serializer):
    candidate = serializers.IntegerField()
    slot = serializers.IntegerField()


class ConfirmSerializer(serializers.Serializer):
    plan = serializers.IntegerField()
    assignments = AssignmentSerializer(many=True, allow_empty=True)


def created_item_dict(item) -> dict:
    slot = item.slot
    return {
        "id": item.pk,
        "title": item.title,
        "format": item.format,
        "media_kind": item.media_kind,
        "production_mode": item.production_mode,
        "role": item.role,
        "status": item.status,
        "slot": None
        if slot is None
        else {"id": slot.pk, "scheduled_at": slot_dict(slot)["scheduled_at"]},
        "candidate": item.candidate_id,
    }

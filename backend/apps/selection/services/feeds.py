"""Feed sources and feed items (E03-S01): config validation, sync, item status rules."""

import logging
import time
import uuid
from datetime import timedelta
from typing import Annotated

from django.db import transaction
from django.db.models import Count, Q
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    ValidationError,
    field_validator,
)
from rest_framework.exceptions import ErrorDetail
from rest_framework.exceptions import ValidationError as DRFValidationError

from apps.core import clock
from apps.core.conflicts import StateConflict
from apps.core.exceptions import InvalidTransition

from ..models import MANUAL_SOURCE_NAME, FeedItem, FeedSource
from ..readers import ReaderError, reader_for
from ..readers.base import MAX_ITEMS

logger = logging.getLogger(__name__)

AUTH_ENV_PREFIX = "SOCIALHUB_FEED_"
# Read-only keys the panel may echo back inside `config`; they are never stored.
_READ_ONLY_CONFIG_KEYS = {"auth_header_present"}

# Rule 18: what an operator may change a feed item's status to.
OPERATOR_MOVES = {
    FeedItem.Status.NEW: {FeedItem.Status.ELIGIBLE, FeedItem.Status.IGNORED},
    FeedItem.Status.ELIGIBLE: {FeedItem.Status.IGNORED},
    FeedItem.Status.IGNORED: {FeedItem.Status.ELIGIBLE},
    FeedItem.Status.USED: {FeedItem.Status.ELIGIBLE},
}

RETRY_PAUSES = (10, 60)
_sleep = time.sleep  # replaced in tests


# --- config ---------------------------------------------------------------------------------

Path = Annotated[str, Field(max_length=200)]


class FieldMap(BaseModel):
    model_config = ConfigDict(extra="forbid")

    external_id: Annotated[str, Field(min_length=1, max_length=200)]
    title: Annotated[str, Field(min_length=1, max_length=200)]
    summary: Path = ""
    url: Path = ""
    image_url: Path = ""
    published_at: Path = ""


class FeedSourceConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    auto_eligible: StrictBool = True
    max_age_days: Annotated[StrictInt, Field(ge=1, le=365)] = 14


class JSONSourceConfig(FeedSourceConfig):
    items_path: Path = ""
    fields: FieldMap
    auth_header_env: Annotated[str, Field(max_length=100)] = ""

    @field_validator("auth_header_env")
    @classmethod
    def _prefix(cls, value: str) -> str:
        if value and (not value.startswith(AUTH_ENV_PREFIX) or not value.replace("_", "").isalnum()):
            raise ValueError("must name a SOCIALHUB_FEED_ variable")
        return value


_PYDANTIC_CODES = {
    "missing": "required",
    "string_too_short": "required",
    "string_too_long": "max_length",
    "greater_than_equal": "min_value",
    "less_than_equal": "max_value",
    "extra_forbidden": "invalid",
}


def clean_config(kind: str, raw) -> dict:
    """Validate `config` for a kind and fill defaults (rules 5–6).

    Errors are raised as a DRF validation error on `config.<path>`.
    """
    data = dict(raw or {}) if isinstance(raw, dict) else raw
    if not isinstance(data, dict):
        raise DRFValidationError({"config": [ErrorDetail("invalid", code="invalid")]})
    for key in _READ_ONLY_CONFIG_KEYS:
        data.pop(key, None)
    model = JSONSourceConfig if kind == FeedSource.Kind.JSON_API else FeedSourceConfig
    if model is JSONSourceConfig and not isinstance(data.get("fields"), dict):
        data["fields"] = {}
    try:
        return model.model_validate(data).model_dump()
    except ValidationError as exc:
        detail: dict = {}
        for error in exc.errors():
            code = _PYDANTIC_CODES.get(error["type"], "invalid")
            node = detail.setdefault("config", {})
            loc = [str(part) for part in error["loc"]]
            for part in loc[:-1]:
                node = node.setdefault(part, {})
            node.setdefault(loc[-1] if loc else "non_field_errors", []).append(
                ErrorDetail(code, code=code)
            )
        raise DRFValidationError(detail) from None


def auth_header_present(config: dict) -> bool | None:
    import os

    name = (config or {}).get("auth_header_env")
    if not name:
        return None
    return bool(os.environ.get(name))


def with_item_counts(queryset):
    return queryset.annotate(
        **{
            f"count_{status}": Count("items", filter=Q(items__status=status))
            for status in FeedItem.Status.values
        }
    )


# --- delete guard ---------------------------------------------------------------------------


def delete_source(source: FeedSource) -> None:
    """Rule 7: delete with items unless a candidate references one; the manual source stays."""
    if source.kind == FeedSource.Kind.MANUAL:
        raise StateConflict({"reason": "manual_source"})
    from ..models import Candidate

    with transaction.atomic():
        referenced = Candidate.objects.filter(feed_item__source=source).count()
        if referenced:
            raise StateConflict({"reason": "referenced_by_candidates", "candidates": referenced})
        source.delete()


# --- sync -----------------------------------------------------------------------------------


def _is_eligible_at_first_sight(source: FeedSource, published_at, now) -> bool:
    config = source.config or {}
    if not config.get("auto_eligible", True):
        return False
    if published_at is None:
        return True
    return published_at >= now - timedelta(days=int(config.get("max_age_days", 14)))


def _newest_first(items):
    dated = sorted((i for i in items if i.published_at), key=lambda i: i.published_at, reverse=True)
    return dated + [i for i in items if i.published_at is None]


def record_failure(source: FeedSource, code: str) -> None:
    FeedSource.objects.filter(pk=source.pk).update(
        last_synced_at=clock.now(), last_status=f"error:{code}", updated_at=clock.now()
    )
    source.last_status = f"error:{code}"


def read_with_retries(source: FeedSource):
    """Read the feed; timeouts, connection errors and 5xx are retried twice (10 s, 60 s)."""
    reader = reader_for(source.kind)
    for attempt in range(len(RETRY_PAUSES) + 1):
        try:
            return reader.read(source)
        except ReaderError as exc:
            if not exc.retryable or attempt == len(RETRY_PAUSES):
                raise
            logger.info(
                "feed_sync_retry source=%s code=%s attempt=%s", source.pk, exc.code, attempt + 1
            )
            _sleep(RETRY_PAUSES[attempt])
    raise AssertionError("unreachable")


def sync(source: FeedSource) -> dict:
    """Fetch, map and upsert (rules 9–17). Raises `ReaderError` after recording the failure."""
    if source.kind == FeedSource.Kind.MANUAL:
        raise ValueError("A manual source cannot be synced.")
    try:
        result = read_with_retries(source)
    except ReaderError as exc:
        record_failure(source, exc.code)
        raise

    now = clock.now()
    seen: set[str] = set()
    unique = []
    for raw in result.items:
        if raw.external_id not in seen:
            seen.add(raw.external_id)
            unique.append(raw)
    items = _newest_first(unique)[:MAX_ITEMS]
    counts = {"created": 0, "updated": 0, "unchanged": 0, "eligible": 0}

    with transaction.atomic():
        existing = {
            item.external_id: item
            for item in FeedItem.objects.select_for_update().filter(
                source=source, external_id__in=[i.external_id for i in items]
            )
        }
        for raw in items:
            fields = {
                "title": raw.title,
                "summary": raw.summary,
                "url": raw.url,
                "image_url": raw.image_url,
                "published_at": raw.published_at,
                "payload": raw.payload,
            }
            item = existing.get(raw.external_id)
            if item is None:
                eligible = _is_eligible_at_first_sight(source, raw.published_at, now)
                FeedItem.objects.create(
                    account_id=source.account_id,
                    source=source,
                    external_id=raw.external_id,
                    status=FeedItem.Status.ELIGIBLE if eligible else FeedItem.Status.NEW,
                    **fields,
                )
                counts["created"] += 1
                counts["eligible"] += int(eligible)
                continue
            changed = [name for name, value in fields.items() if getattr(item, name) != value]
            if changed:
                for name in changed:
                    setattr(item, name, fields[name])
                item.save(update_fields=[*changed, "updated_at"])  # status never changes here
                counts["updated"] += 1
            else:
                counts["unchanged"] += 1
        status = "ok" if items else "empty"
        FeedSource.objects.filter(pk=source.pk).update(
            last_synced_at=now, last_status=status, updated_at=now
        )
    source.last_synced_at, source.last_status = now, status
    return {**counts, "skipped": result.skipped, "status": status}


# --- feed items -----------------------------------------------------------------------------


def active_content_item_for(item: FeedItem):
    """The latest content item made from this feed item that is not cancelled, or None."""
    from apps.content.models import ContentItem

    return (
        ContentItem.objects.filter(candidate__feed_item=item)
        .exclude(status=ContentItem.Status.CANCELLED)
        .order_by("-id")
        .first()
    )


def change_item_status(item: FeedItem, to_status: str) -> FeedItem:
    """An operator's status change (rule 18). The system's `used` moves go through confirm."""
    if to_status == item.status:
        return item
    allowed = OPERATOR_MOVES.get(item.status, set())
    if to_status not in allowed:
        raise InvalidTransition(
            {"status": item.status, "allowed_statuses": sorted(str(s) for s in allowed)}
        )
    if item.status == FeedItem.Status.USED:
        content_item = active_content_item_for(item)
        if content_item is not None:
            raise InvalidTransition(
                {
                    "status": item.status,
                    "allowed_statuses": [],
                    "reason": "in_use",
                    "content_item": {"id": content_item.pk, "status": content_item.status},
                }
            )
    item.status = to_status
    item.save(update_fields=["status", "updated_at"])
    return item


def manual_source_for(account) -> FeedSource:
    """The account's manual source, created on first use (rule 4)."""
    source, _ = FeedSource.objects.get_or_create(
        account=account,
        kind=FeedSource.Kind.MANUAL,
        defaults={"name": MANUAL_SOURCE_NAME, "url": "", "config": FeedSourceConfig().model_dump()},
    )
    return source


def create_manual_item(account, **fields) -> FeedItem:
    with transaction.atomic():
        source = manual_source_for(account)
        return FeedItem.objects.create(
            account=account,
            source=source,
            external_id=f"manual-{uuid.uuid4()}",
            status=FeedItem.Status.ELIGIBLE,
            **fields,
        )

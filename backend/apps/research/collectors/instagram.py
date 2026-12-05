"""Public Instagram signals from Meta's official Graph API."""

from datetime import UTC, datetime, timedelta

from django.core.cache import cache
from django.db import transaction

from apps.accounts.models import InstagramAccount
from apps.instagram.providers.base import (
    AccountBusy,
    InstagramError,
    NotFound,
    NotSupported,
    PermissionMissing,
    RateLimited,
    TokenInvalid,
)
from apps.instagram.services import report_connection_error
from apps.instagram.session import account_session

from ..models import InstagramHashtagQuery, SignalKind, SourceKind
from .base import CollectContext, CollectorError, SignalDraft

HASHTAG_WINDOW = timedelta(days=7)
HASHTAG_LIMIT = 30
HASHTAG_RESULTS = 9
ACCOUNT_RESULTS = 6
HASHTAG_ID_TTL_SECONDS = 30 * 24 * 60 * 60


def _hashtag_id(provider, token: str, user_id: str, hashtag: str) -> str:
    key = f"ig:hashtag_id:{hashtag}"
    hashtag_id = cache.get(key)
    if hashtag_id:
        return str(hashtag_id)
    hashtag_id = provider.hashtag_search(token, user_id=user_id, hashtag=hashtag)
    cache.set(key, hashtag_id, HASHTAG_ID_TTL_SECONDS)
    return hashtag_id


def _reserve_hashtag(account_id: int, hashtag: str, now: datetime) -> None:
    """Persist Meta's unique-hashtag budget so Redis/container restarts cannot reset it."""
    cutoff = now - HASHTAG_WINDOW
    with transaction.atomic():
        account = InstagramAccount.objects.select_for_update().get(pk=account_id)
        InstagramHashtagQuery.objects.filter(account=account, queried_at__lt=cutoff).delete()
        previous = (InstagramHashtagQuery.objects.select_for_update()
                    .filter(account=account, hashtag=hashtag).first())
        if previous and previous.queried_at >= cutoff:
            return
        used = InstagramHashtagQuery.objects.filter(
            account=account, queried_at__gte=cutoff
        ).count()
        if used >= HASHTAG_LIMIT:
            raise CollectorError("hashtag_limit_reached")
        InstagramHashtagQuery.objects.update_or_create(
            account=account, hashtag=hashtag, defaults={"queried_at": now}
        )


def _date(value) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _number(value) -> int | None:
    if isinstance(value, bool):
        return None
    try:
        number = int(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return max(0, number)


def _draft(item: dict, *, kind: str, fallback_title: str,
           author: str = "") -> SignalDraft | None:
    media_id = str(item.get("id") or "")
    url = str(item.get("permalink") or "").strip()
    if not media_id and not url:
        return None
    caption = item.get("caption") if isinstance(item.get("caption"), str) else ""
    title = next((line.strip() for line in caption.splitlines() if line.strip()), "")
    title = title or fallback_title
    metrics = {}
    for key in ("like_count", "comments_count"):
        number = _number(item.get(key))
        if number is not None:
            metrics["likes" if key == "like_count" else "comments"] = number
    return SignalDraft(
        kind=kind,
        url=url,
        title=title,
        excerpt=caption,
        author=author,
        published_at=_date(item.get("timestamp")),
        metrics=metrics,
        raw={
            "media_id": media_id,
            "media_type": item.get("media_type"),
            "media_product_type": item.get("media_product_type"),
            "edge": item.get("_source_edge"),
        },
    )


def _collector_error(error: InstagramError) -> CollectorError:
    if isinstance(error, (TokenInvalid, PermissionMissing)):
        return CollectorError(error.code)
    if isinstance(error, (RateLimited, AccountBusy)):
        return CollectorError("rate_limited")
    if isinstance(error, NotFound):
        return CollectorError("not_found")
    if isinstance(error, NotSupported):
        return CollectorError("not_supported")
    return CollectorError("provider_error")


class InstagramCollector:
    """Collect Instagram sources through Meta's Graph API."""

    max_signals = HASHTAG_RESULTS

    def collect(self, source, ctx: CollectContext) -> list[SignalDraft]:
        connection = ctx.account.connection
        if (connection.provider != "graph_api" or not connection.ig_user_id
                or not (connection.capabilities or {}).get("research", False)):
            raise CollectorError("not_connected")

        try:
            with account_session(ctx.account) as (provider, token):
                if provider.name != "graph_api" or not token:
                    raise CollectorError("not_connected")
                if source.kind == SourceKind.INSTAGRAM_HASHTAG:
                    return self._hashtag(provider, token, connection.ig_user_id, source, ctx)
                if source.kind == SourceKind.INSTAGRAM_ACCOUNT:
                    return self._account(provider, token, connection.ig_user_id, source, ctx)
                raise CollectorError("not_supported")
        except (TokenInvalid, PermissionMissing) as exc:
            report_connection_error(ctx.account, exc)
            raise _collector_error(exc) from exc
        except InstagramError as exc:
            raise _collector_error(exc) from exc

    def _hashtag(self, provider, token: str, user_id: str, source,
                 ctx: CollectContext) -> list[SignalDraft]:
        _reserve_hashtag(ctx.account.pk, source.value, ctx.now)
        hashtag_id = _hashtag_id(provider, token, user_id, source.value)
        top = provider.hashtag_media(token, user_id=user_id, hashtag_id=hashtag_id,
                                     edge="top_media", limit=HASHTAG_RESULTS)
        cutoff = ctx.now - timedelta(days=ctx.lookback_days)
        items = [
            {**item, "_source_edge": "top_media"}
            for item in top
            if not _date(item.get("timestamp")) or _date(item.get("timestamp")) >= cutoff
        ]
        ids = {str(item.get("id")) for item in items if item.get("id")}
        if len(items) < 3:
            recent = provider.hashtag_media(token, user_id=user_id, hashtag_id=hashtag_id,
                                            edge="recent_media", limit=HASHTAG_RESULTS)
            for item in recent:
                published_at = _date(item.get("timestamp"))
                if published_at and published_at < cutoff:
                    continue
                item_id = str(item.get("id") or "")
                if item_id and item_id not in ids:
                    ids.add(item_id)
                    items.append({**item, "_source_edge": "recent_media"})
                if len(items) >= HASHTAG_RESULTS:
                    break
        return [draft for item in items[:HASHTAG_RESULTS]
                if (draft := _draft(item, kind=SignalKind.INSTAGRAM_HASHTAG,
                                    fallback_title=f"Instagram post using #{source.value}"))]

    def _account(self, provider, token: str, user_id: str, source,
                 ctx: CollectContext) -> list[SignalDraft]:
        if source.value.lower() == ctx.account.handle.lower():
            return []
        result = provider.business_discovery(
            token, user_id=user_id, username=source.value, limit=ACCOUNT_RESULTS
        )
        username = str(result.get("username") or source.value)
        media = result.get("media", {})
        items = media.get("data", []) if isinstance(media, dict) else []
        return [draft for item in items[:ACCOUNT_RESULTS] if isinstance(item, dict)
                if (draft := _draft({**item, "_source_edge": "business_discovery"},
                                    kind=SignalKind.INSTAGRAM_ACCOUNT,
                                    fallback_title=f"Post from @{username}",
                                    author=f"@{username}"))]

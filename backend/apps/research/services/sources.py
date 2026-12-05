"""Watchlist rules (E02-S01): normalization, validation, labels, limits and availability."""

import ipaddress
import re
from urllib.parse import urlsplit, urlunsplit

from django.conf import settings

from apps.accounts.models import AccountConnection

from ..models import ResearchSource, SourceKind
from .text import collapse

ACTIVE_LIMITS = {
    SourceKind.WEB_SEARCH: 8,
    SourceKind.RSS: 15,
    SourceKind.INSTAGRAM_HASHTAG: 5,
    SourceKind.INSTAGRAM_ACCOUNT: 5,
}
QUERY_MIN, QUERY_MAX = 3, 200
FEED_MAX = 500
HASHTAG_RE = re.compile(r"^\w{1,30}$", re.UNICODE)
ACCOUNT_RE = re.compile(r"^[a-z0-9._]{1,30}$")


class SourceValueError(ValueError):
    """Raised with a field code: `invalid`, `min_length` or `max_length`."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def normalize_value(kind: str, raw: str) -> str:
    if kind == SourceKind.WEB_SEARCH:
        return collapse(raw)
    if kind == SourceKind.RSS:
        value = (raw or "").strip()
        try:
            parts = urlsplit(value)
        except ValueError:
            return value
        if not parts.scheme or not parts.netloc:
            return value
        netloc = parts.netloc
        userinfo, at, hostport = netloc.rpartition("@")
        netloc = f"{userinfo}{at}{hostport.lower()}"
        return urlunsplit((parts.scheme.lower(), netloc, parts.path, parts.query, parts.fragment))
    if kind == SourceKind.INSTAGRAM_HASHTAG:
        return (raw or "").strip().removeprefix("#").strip().lower()
    if kind == SourceKind.INSTAGRAM_ACCOUNT:
        value = (raw or "").strip()
        if value.startswith("@"):
            value = value[1:].strip()
        try:
            parts = urlsplit(value)
        except ValueError:
            return value.lower()
        if parts.scheme in ("http", "https") and parts.hostname:
            if parts.hostname.lower() in ("instagram.com", "www.instagram.com"):
                segments = [segment for segment in parts.path.split("/") if segment]
                if len(segments) == 1 and segments[0].lower() not in {
                    "accounts", "explore", "direct", "reels", "p", "stories"
                }:
                    value = segments[0]
        return value.lower()
    return (raw or "").strip()


def validate_value(kind: str, value: str) -> None:
    if kind == SourceKind.WEB_SEARCH:
        if len(value) < QUERY_MIN:
            raise SourceValueError("min_length")
        if len(value) > QUERY_MAX:
            raise SourceValueError("max_length")
        return
    if kind == SourceKind.RSS:
        if len(value) > FEED_MAX:
            raise SourceValueError("max_length")
        try:
            parts = urlsplit(value)
        except ValueError:
            raise SourceValueError("invalid") from None
        host = parts.hostname
        if parts.scheme not in ("http", "https") or not host:
            raise SourceValueError("invalid")
        if host == "localhost" or host.endswith(".localhost") or _is_ip_literal(host):
            raise SourceValueError("invalid")
        return
    if kind == SourceKind.INSTAGRAM_HASHTAG:
        if not HASHTAG_RE.fullmatch(value):
            raise SourceValueError("invalid")
        return
    if kind == SourceKind.INSTAGRAM_ACCOUNT:
        if (not ACCOUNT_RE.fullmatch(value) or value.startswith(".")
                or value.endswith(".")):
            raise SourceValueError("invalid")
        return
    raise SourceValueError("invalid")


def _is_ip_literal(host: str) -> bool:
    try:
        ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        return False
    return True


def default_label(kind: str, value: str) -> str:
    if kind == SourceKind.RSS:
        host = urlsplit(value).hostname or value
        return host[:80]
    if kind == SourceKind.INSTAGRAM_HASHTAG:
        return f"#{value}"[:80]
    if kind == SourceKind.INSTAGRAM_ACCOUNT:
        return f"@{value}"[:80]
    return value[:80]


def active_count(account, kind: str, *, exclude_id: int | None = None) -> int:
    qs = ResearchSource.objects.filter(account=account, kind=kind, active=True)
    if exclude_id:
        qs = qs.exclude(pk=exclude_id)
    return qs.count()


def availability(kind: str, account=None) -> tuple[bool, str | None]:
    """Whether a run can use sources of this kind right now (rule 11)."""
    if kind == SourceKind.WEB_SEARCH:
        from .platform import text_provider_configured

        if not text_provider_configured():
            return False, "provider_not_configured"
    if kind in (SourceKind.INSTAGRAM_HASHTAG, SourceKind.INSTAGRAM_ACCOUNT):
        if not settings.SOCIALHUB_IG_RESEARCH_ENABLED:
            return False, "feature_disabled"
        from apps.instagram.providers.registry import provider_configured

        if not provider_configured("graph_api"):
            return False, "provider_not_configured"
        if account is None:
            return False, "not_connected"
        connection = AccountConnection.objects.filter(account_id=account.pk).first()
        if connection is None:
            return False, "not_connected"
        if connection.provider != AccountConnection.Provider.GRAPH_API:
            return False, "not_connected"
        if connection.status not in AccountConnection.PUBLISHABLE_STATUSES:
            return False, "not_connected"
        if not (connection.capabilities or {}).get("research", False):
            return False, "permission_missing"
    return True, None

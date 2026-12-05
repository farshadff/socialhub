"""Meta Instagram API adapter using Unified Login.

This adapter keeps publishing and insights disabled until their separate API scopes and
workflows are implemented. It supports the account connection lifecycle and public trend
research through hashtag search and business discovery.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from datetime import UTC, datetime, timedelta
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, quote
from urllib.request import ProxyHandler, Request, build_opener

from django.conf import settings

from .base import (
    NotFound,
    NotSupported,
    PermissionMissing,
    RateLimited,
    TokenGrant,
    TokenInvalid,
    TransientError,
    VerifyResult,
)


class GraphAPIProvider:
    """Meta's versioned Graph API implementation for a Unified Login connection."""

    name = "graph_api"
    timeout_seconds = 25
    RATE_LIMIT_CODES = {4, 17, 32, 613, 80002}
    PERMISSION_CODES = {10, 200}

    @property
    def _root(self) -> str:
        return f"https://graph.facebook.com/{settings.SOCIALHUB_IG_API_VERSION}"

    def _opener(self):
        proxy = getattr(settings, "SOCIALHUB_IG_HTTP_PROXY", "")
        if proxy:
            return build_opener(ProxyHandler({"http": proxy, "https": proxy}))
        return build_opener()

    @staticmethod
    def _appsecret_proof(token: str) -> str:
        return hmac.new(settings.SOCIALHUB_META_APP_SECRET.encode(), token.encode(),
                        hashlib.sha256).hexdigest()

    def _request(self, path: str, *, params: dict | None = None, token: str | None = None,
                 method: str = "GET") -> dict:
        values = dict(params or {})
        if token:
            values["access_token"] = token
            values["appsecret_proof"] = self._appsecret_proof(token)
        url = f"{self._root}/{path.lstrip('/')}"
        data = None
        if method == "GET":
            url = f"{url}?{urlencode(values)}"
        else:
            data = urlencode(values).encode()
        request = Request(url, data=data, method=method,
                          headers={"Accept": "application/json"})
        try:
            with self._opener().open(request, timeout=self.timeout_seconds) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            try:
                payload = json.loads(exc.read().decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                payload = {}
            raise self._map_error(payload, exc.code) from None
        except (URLError, TimeoutError, OSError, json.JSONDecodeError):
            raise TransientError() from None
        if not isinstance(payload, dict):
            raise TransientError()
        if payload.get("error"):
            raise self._map_error(payload, 200)
        return payload

    @classmethod
    def _map_error(cls, payload: dict, http_status: int):
        error = payload.get("error") if isinstance(payload, dict) else {}
        error = error if isinstance(error, dict) else {}
        code = error.get("code")
        try:
            code = int(code)
        except (TypeError, ValueError):
            code = None
        trace = error.get("fbtrace_id")
        if code == 190:
            return TokenInvalid(graph_code=code, fbtrace_id=trace)
        if code in cls.PERMISSION_CODES:
            return PermissionMissing(graph_code=code, fbtrace_id=trace)
        if http_status == 429 or code in cls.RATE_LIMIT_CODES:
            return RateLimited(graph_code=code, fbtrace_id=trace)
        if code == 100:
            return NotFound(graph_code=code, fbtrace_id=trace)
        return TransientError(graph_code=code, fbtrace_id=trace)

    @staticmethod
    def _expiry(payload: dict):
        seconds = payload.get("expires_in")
        if seconds in (None, ""):
            return None
        try:
            return datetime.now(UTC) + timedelta(seconds=int(seconds))
        except (TypeError, ValueError):
            return None

    def authorize_url(self, *, state: str, redirect_uri: str,
                      account_id: int | None = None) -> str:
        params = {
            "client_id": settings.SOCIALHUB_META_APP_ID,
            "config_id": settings.SOCIALHUB_META_CONFIG_ID,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "state": state,
            "display": "popup",
            "prompt": "login",
        }
        return f"https://www.facebook.com/dialog/oauth?{urlencode(params)}"

    def exchange_code(self, *, code: str, redirect_uri: str,
                      account_id: int | None = None) -> TokenGrant:
        payload = self._request("oauth/access_token", params={
            "client_id": settings.SOCIALHUB_META_APP_ID,
            "client_secret": settings.SOCIALHUB_META_APP_SECRET,
            "code": code,
            "redirect_uri": redirect_uri,
        })
        token = payload.get("access_token")
        if not isinstance(token, str) or not token:
            raise TransientError()
        return TokenGrant(access_token=token, expires_at=self._expiry(payload),
                          user_id="unified_login", scopes=None)

    def refresh_token(self, token: str) -> TokenGrant:
        payload = self._request("oauth/access_token", params={
            "grant_type": "fb_exchange_token",
            "client_id": settings.SOCIALHUB_META_APP_ID,
            "client_secret": settings.SOCIALHUB_META_APP_SECRET,
            "fb_exchange_token": token,
            "set_token_expires_in_60_days": "true",
        })
        refreshed = payload.get("access_token")
        if not isinstance(refreshed, str) or not refreshed:
            raise TransientError()
        return TokenGrant(access_token=refreshed, expires_at=self._expiry(payload),
                          user_id="unified_login", scopes=None)

    def verify(self, token: str, *, expected_username: str | None = None) -> VerifyResult:
        permissions = self._request("me/permissions", token=token).get("data", [])
        scopes = [str(item.get("permission")) for item in permissions
                  if isinstance(item, dict) and item.get("status") == "granted"
                  and item.get("permission")]
        if "instagram_basic" not in scopes:
            raise PermissionMissing()

        assigned = self._request("me/assigned_instagram_accounts",
                                 params={"fields": "id,username"}, token=token)
        accounts = assigned.get("data", [])
        accounts = [item for item in accounts if isinstance(item, dict)
                    and item.get("id") and item.get("username")]
        if not accounts:
            raise NotFound()
        target = next((item for item in accounts
                       if expected_username and item["username"].lower()
                       == expected_username.lower()), accounts[0])
        profile = self._request(str(target["id"]),
                                params={"fields": "id,username,account_type"}, token=token)
        return VerifyResult(
            ig_user_id=str(profile.get("id") or target["id"]),
            username=str(profile.get("username") or target["username"]),
            # Assigned Instagram assets in Unified Login are Business or Creator accounts.
            account_type=str(profile.get("account_type") or "BUSINESS").upper(),
            scopes=scopes,
        )

    # --- public trend research ---------------------------------------------------------------

    def hashtag_search(self, token: str, *, user_id: str, hashtag: str) -> str:
        data = self._request("ig_hashtag_search", params={"user_id": user_id, "q": hashtag},
                             token=token).get("data", [])
        if not data or not isinstance(data[0], dict) or not data[0].get("id"):
            raise NotFound()
        return str(data[0]["id"])

    def hashtag_media(self, token: str, *, user_id: str, hashtag_id: str,
                      edge: str, limit: int = 9) -> list[dict]:
        if edge not in ("top_media", "recent_media"):
            raise NotFound()
        fields = "id,caption,media_type,media_product_type,permalink,timestamp,like_count,comments_count"
        data = self._request(f"{hashtag_id}/{edge}", params={
            "user_id": user_id,
            "fields": fields,
            "limit": max(1, min(int(limit), 9)),
        }, token=token).get("data", [])
        return [item for item in data if isinstance(item, dict)]

    def business_discovery(self, token: str, *, user_id: str,
                           username: str, limit: int = 6) -> dict:
        safe_username = quote(username, safe="._")
        fields = (f"business_discovery.username({safe_username})"
                  f"{{username,followers_count,media.limit({max(1, min(int(limit), 6))})"
                  "{id,caption,media_type,media_product_type,permalink,timestamp,like_count,"
                  "comments_count}}")
        return self._request(str(user_id), params={"fields": fields}, token=token).get(
            "business_discovery", {})

    # --- publishing and insights remain disabled for this research-only integration ---------

    def _not_supported(self, *args, **kwargs):
        raise NotSupported("This Meta connection is enabled for trend research only.")

    publishing_quota = create_container = container_status = publish_container = _not_supported
    get_media = list_recent_media = list_active_stories = _not_supported
    media_insights = account_stats = _not_supported

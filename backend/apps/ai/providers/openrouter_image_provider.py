"""OpenRouter image-generation adapter using the dedicated Images API."""

from __future__ import annotations

import base64
import binascii
from decimal import Decimal, InvalidOperation

import httpx
from django.conf import settings

from ..errors import ProviderError, ProviderRefused
from .base import ImageRequest, ImageResponse

API_URL = "https://openrouter.ai/api/v1/images"
POLICY_CODES = frozenset({"content_policy_violation", "moderation_blocked",
                          "image_content_policy_violation"})


def build_params(request: ImageRequest) -> dict:
    return {
        "model": request.model,
        "prompt": request.prompt,
        "size": request.size,
        "n": 1,
        "response_format": "b64_json",
    }


def _retry_after(response: httpx.Response) -> float | None:
    raw = response.headers.get("retry-after")
    if raw:
        try:
            return float(raw)
        except ValueError:
            pass
    return None


def _sniff_mime(data: bytes) -> str | None:
    if data.startswith(b"\x89PNG"):
        return "image/png"
    if data.startswith(b"\xff\xd8"):
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def _check_error(response: httpx.Response) -> None:
    if response.status_code < 400:
        return
    try:
        body = response.json()
    except ValueError:
        body = {}
    error = body.get("error") if isinstance(body, dict) else None
    error = error if isinstance(error, dict) else {}
    code = error.get("code")
    message = error.get("message") or ""
    detail = f"OpenRouter image request failed with HTTP {response.status_code}."
    retry_after = _retry_after(response)
    normalized_code = str(code or "").lower()
    normalized_message = str(message).lower()
    if (normalized_code in POLICY_CODES or "content policy" in normalized_message
            or "moderation" in normalized_message):
        raise ProviderRefused()
    if response.status_code == 429:
        raise ProviderError("rate_limited", retry_after=retry_after, message=detail)
    if response.status_code == 408:
        raise ProviderError("timeout", message=detail)
    if response.status_code >= 500:
        raise ProviderError("unavailable", retry_after=retry_after, message=detail)
    raise ProviderError("bad_request", retryable=False, message=detail)


class OpenRouterImageProvider:
    name = "openrouter"

    def image(self, request: ImageRequest) -> ImageResponse:
        try:
            response = httpx.post(
                API_URL,
                headers={"Authorization": f"Bearer {settings.OPENROUTER_API_KEY}"},
                json=build_params(request),
                timeout=request.timeout,
            )
        except httpx.TimeoutException as exc:
            raise ProviderError("timeout") from exc
        except httpx.RequestError as exc:
            raise ProviderError("unavailable") from exc
        _check_error(response)
        try:
            body = response.json()
            if not isinstance(body, dict):
                raise ValueError("image response was not an object")
            items = body.get("data")
            item = items[0] if isinstance(items, list) and items else None
            if not isinstance(item, dict) or not item.get("b64_json"):
                raise ValueError("image response did not include base64 data")
            content = base64.b64decode(item["b64_json"], validate=True)
            if not content:
                raise ValueError("image response was empty")
        except (TypeError, ValueError, binascii.Error, AttributeError) as exc:
            raise ProviderError("unavailable") from exc

        usage = body.get("usage") or {}
        if not isinstance(usage, dict):
            usage = {}
        units = {}
        for key, source in (("image_input_tokens", "prompt_tokens"),
                            ("image_output_tokens", "completion_tokens")):
            value = usage.get(source)
            if value:
                try:
                    units[key] = int(value)
                except (TypeError, ValueError):
                    pass
        cost = usage.get("cost")
        try:
            cost_usd = Decimal(str(cost)) if isinstance(cost, (int, float, str)) else None
        except InvalidOperation:
            cost_usd = None
        if cost_usd is not None and (not cost_usd.is_finite() or cost_usd < 0):
            cost_usd = None
        sniffed_mime = _sniff_mime(content)
        reported_mime = item.get("media_type")
        mime = reported_mime if reported_mime in {"image/png", "image/jpeg", "image/webp"} \
            else sniffed_mime
        if mime is None:
            raise ProviderError("bad_request", retryable=False,
                                message="OpenRouter returned an unsupported image format.")
        return ImageResponse(
            content=content,
            mime=mime,
            model=body.get("model") or request.model,
            request_id=(response.headers.get("x-generation-id") or body.get("id")),
            units=units,
            cost_usd=cost_usd,
        )

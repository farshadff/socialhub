"""OpenRouter Chat Completions with structured output and provider-backed web search."""

import base64
import logging
import re
from decimal import Decimal

import httpx
from django.conf import settings

from ..errors import ProviderError
from .base import (
    OUTCOME_INVALID,
    OUTCOME_REFUSED,
    OUTCOME_TRUNCATED,
    OUTCOME_WEB_SEARCH_FAILED,
    TextRequest,
    TextResponse,
)

API_URL = "https://openrouter.ai/api/v1/chat/completions"
logger = logging.getLogger(__name__)


def _safe_label(value: object, *, limit: int = 100) -> str:
    """Keep provider-controlled identifiers safe for a single structured log line."""
    if not isinstance(value, (str, int, float)):
        return "unknown"
    label = re.sub(r"[^A-Za-z0-9_.:-]+", "_", str(value)).strip("_")
    return label[:limit] or "unknown"


def _error_class(error: dict, status: int) -> str:
    """Classify the failure without logging provider text that might echo user input."""
    parts = [error.get("type"), error.get("message")]
    metadata = error.get("metadata")
    if isinstance(metadata, dict):
        parts.extend(metadata.get(key) for key in ("type", "message", "raw", "limit_source"))
        raw_error = metadata.get("error")
        if isinstance(raw_error, dict):
            parts.extend(raw_error.get(key) for key in ("type", "message"))
    description = " ".join(str(part or "") for part in parts).lower()
    if "openrouter_in_flight_budget" in description:
        return "in_flight_budget"
    if "openrouter_key_limit" in description:
        return "key_limit"
    if "openrouter_credits" in description:
        return "credits"
    if status == 402:
        return "payment_required"
    if "schema" in description or "response_format" in description:
        return "structured_output"
    if "tool" in description or "web_search" in description:
        return "tool_configuration"
    if "context" in description or "token limit" in description:
        return "context_limit"
    if "auth" in description or "api key" in description or "permission" in description:
        return "authentication"
    if "model" in description:
        return "model_configuration"
    if "quota" in description or "rate limit" in description:
        return "quota"
    if "moderation" in description or "content policy" in description:
        return "content_policy"
    if "invalid" in description or "bad request" in description or "validation" in description:
        return "invalid_request"
    return "provider_error"


def _strict_schema(schema: dict) -> dict:
    """Adapt a Pydantic schema to the strict subset used by OpenRouter providers."""
    def normalize(value):
        if isinstance(value, dict):
            value.pop("default", None)
            properties = value.get("properties")
            if isinstance(properties, dict):
                value["additionalProperties"] = False
                # Strict structured output requires every property to be present. Nullable
                # fields keep their null branch in Pydantic's schema, so this also handles
                # optional fields whose default is None.
                value["required"] = list(properties)
            for child in value.values():
                normalize(child)
        elif isinstance(value, list):
            for child in value:
                normalize(child)

    normalize(schema)
    return schema


def _nested_error(error: dict) -> dict:
    metadata = error.get("metadata")
    if not isinstance(metadata, dict):
        return {}
    for key in ("error", "raw"):
        nested = metadata.get(key)
        if isinstance(nested, dict):
            return nested
    return {}


def _log_provider_error(request: TextRequest, status: int, error: object,
                        request_id: object = None) -> None:
    details = error if isinstance(error, dict) else {}
    nested = _nested_error(details)
    metadata = details.get("metadata")
    limit_source = metadata.get("limit_source") if isinstance(metadata, dict) else None
    error_code = details.get("code") or nested.get("code")
    error_type = details.get("type") or nested.get("type")
    logger.warning(
        "openrouter_http_error task=%s model=%s status=%s request_id=%s "
        "error_code=%s error_type=%s limit_source=%s error_class=%s",
        _safe_label(request.task), _safe_label(request.model), status,
        _safe_label(request_id), _safe_label(error_code), _safe_label(error_type),
        _safe_label(limit_source), _error_class(details, status),
    )


def _response_request_id(response: httpx.Response, body: dict | None = None) -> object:
    return (response.headers.get("x-request-id")
            or response.headers.get("x-openrouter-generation-id")
            or response.headers.get("x-generation-id")
            or ((body or {}).get("id")))


def build_params(request: TextRequest) -> dict:
    content = request.user
    if request.images:
        content = [{"type": "text", "text": request.user}]
        for image in request.images:
            encoded = base64.b64encode(image.data).decode("ascii")
            content.append({
                "type": "image_url",
                "image_url": {"url": f"data:{image.media_type};base64,{encoded}"},
            })
    params = {
        "model": request.model,
        "messages": [
            {"role": "system", "content": "\n\n".join(request.system)},
            {"role": "user", "content": content},
        ],
        "max_tokens": request.max_tokens,
        "stream": False,
        "reasoning": {"effort": request.effort},
        "provider": {"require_parameters": True},
    }
    if request.schema is not None:
        params["response_format"] = {
            "type": "json_schema",
            "json_schema": {
                "name": request.schema.__name__,
                "strict": True,
                "schema": _strict_schema(request.schema.model_json_schema()),
            },
        }
    if request.web_search is not None:
        options = request.web_search
        search = {"engine": "exa", "max_uses": options.max_uses, "max_total_results": 12}
        if options.allowed_domains:
            search["allowed_domains"] = list(options.allowed_domains)
        if options.blocked_domains:
            search["excluded_domains"] = list(options.blocked_domains)
        params["tools"] = [{"type": "openrouter:web_search", "parameters": search}]
        params["max_tool_calls"] = options.max_uses
    return params


def _check_error(status: int, retry_after: str | None = None) -> None:
    if status < 400:
        return
    delay = None
    if retry_after:
        try:
            delay = float(retry_after)
        except ValueError:
            pass
    if status == 429:
        raise ProviderError("rate_limited", retry_after=delay)
    if status == 408:
        raise ProviderError("timeout")
    if status >= 500:
        raise ProviderError("unavailable", retry_after=delay)
    raise ProviderError("bad_request")


def _citations(message: dict) -> list[dict]:
    citations = []
    for annotation in message.get("annotations") or []:
        if annotation.get("type") != "url_citation":
            continue
        source = annotation.get("url_citation") or annotation
        if source.get("url"):
            citations.append({"url": source["url"], "title": source.get("title") or ""})
    return citations


class OpenRouterTextProvider:
    name = "openrouter"

    def text(self, request: TextRequest) -> TextResponse:
        try:
            response = httpx.post(
                API_URL,
                headers={"Authorization": f"Bearer {settings.OPENROUTER_API_KEY}"},
                json=build_params(request),
                timeout=request.timeout,
            )
        except httpx.TimeoutException as exc:
            logger.warning("openrouter_transport_error task=%s model=%s failure=timeout",
                           _safe_label(request.task), _safe_label(request.model))
            raise ProviderError("timeout") from exc
        except httpx.RequestError as exc:
            logger.warning("openrouter_transport_error task=%s model=%s failure=request_error",
                           _safe_label(request.task), _safe_label(request.model))
            raise ProviderError("unavailable") from exc
        if response.status_code >= 400:
            try:
                body = response.json()
            except ValueError:
                body = {}
            if not isinstance(body, dict):
                body = {}
            error = body.get("error")
            _log_provider_error(request, response.status_code, error,
                                _response_request_id(response, body))
        _check_error(response.status_code, response.headers.get("retry-after"))
        try:
            body = response.json()
            return self._response(request, body, _response_request_id(response, body))
        except (TypeError, ValueError, AttributeError) as exc:
            raise ProviderError("unavailable") from exc

    def _response(self, request: TextRequest, body: dict,
                  request_id: object = None) -> TextResponse:
        choice = (body.get("choices") or [{}])[0]
        error = body.get("error") or choice.get("error")
        if error or choice.get("finish_reason") == "error":
            details = error if isinstance(error, dict) else {}
            code = details.get("code")
            status = code if isinstance(code, int) and code >= 400 else 502
            _log_provider_error(request, status, details, request_id or body.get("id"))
            _check_error(status)
        message = choice.get("message") or {}
        usage = body.get("usage") or {}
        details = usage.get("prompt_tokens_details") or {}
        searches = usage.get("server_tool_use_details") or {}
        cached = details.get("cached_tokens") or 0
        written = details.get("cache_write_tokens") or 0
        cost = usage.get("cost")
        result = TextResponse(
            text=message.get("content") or "",
            citations=_citations(message) if request.web_search is not None else [],
            model=body.get("model") or request.model,
            request_id=request_id or body.get("id"),
            stop_reason=choice.get("finish_reason"),
            input_tokens=int(usage.get("prompt_tokens") or 0),
            output_tokens=int(usage.get("completion_tokens") or 0),
            cache_read_tokens=cached,
            cache_write_tokens=written,
            web_searches=searches.get("web_search_requests") or 0,
            cost_usd=Decimal(str(cost)) if isinstance(cost, (int, float)) else None,
        )
        if message.get("refusal") or result.stop_reason == "content_filter":
            result.outcome = OUTCOME_REFUSED
        elif result.stop_reason == "length":
            result.outcome = OUTCOME_TRUNCATED
        elif result.stop_reason != "stop" or not isinstance(result.text, str) or not result.text.strip():
            result.outcome = OUTCOME_INVALID
        elif request.web_search is not None and not (result.citations or result.web_searches):
            result.outcome = OUTCOME_WEB_SEARCH_FAILED
        return result

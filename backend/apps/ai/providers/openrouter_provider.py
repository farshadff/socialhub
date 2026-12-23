"""OpenRouter Chat Completions with structured output and provider-backed web search."""

import base64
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
                "schema": request.schema.model_json_schema(),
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
            raise ProviderError("timeout") from exc
        except httpx.RequestError as exc:
            raise ProviderError("unavailable") from exc
        _check_error(response.status_code, response.headers.get("retry-after"))
        try:
            return self._response(request, response.json())
        except (TypeError, ValueError, AttributeError) as exc:
            raise ProviderError("unavailable") from exc

    def _response(self, request: TextRequest, body: dict) -> TextResponse:
        choice = (body.get("choices") or [{}])[0]
        error = body.get("error") or choice.get("error")
        if error or choice.get("finish_reason") == "error":
            code = (error or {}).get("code")
            _check_error(code if isinstance(code, int) and code >= 400 else 502)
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
            request_id=body.get("id"),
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

import json
from decimal import Decimal
from unittest.mock import Mock

import httpx
import pytest
from pydantic import BaseModel

from apps.ai import gateway
from apps.ai.errors import ProviderError, ProviderNotConfigured
from apps.ai.models import AIRun
from apps.ai.providers import openrouter_provider
from apps.ai.providers.base import OUTCOME_WEB_SEARCH_FAILED, TextRequest
from apps.ai.types import WebSearchOptions


class Analysis(BaseModel):
    finding: str


@pytest.fixture
def provider(settings):
    settings.SOCIALHUB_AI_TEXT_PROVIDER = "openrouter"
    settings.SOCIALHUB_AI_TEXT_MODEL = "openai/gpt-5.2"
    settings.OPENROUTER_API_KEY = "test-key"
    return openrouter_provider.OpenRouterTextProvider()


def response(**message):
    return httpx.Response(200, json={
        "id": "generation-test",
        "model": "openai/gpt-5.2",
        "choices": [{"finish_reason": "stop", "message": message}],
        "usage": {"prompt_tokens": 22, "completion_tokens": 9, "cost": 0.000135},
    })


@pytest.mark.django_db
def test_gateway_validates_and_records_openrouter_output(provider, monkeypatch):
    post = Mock(return_value=response(content=json.dumps({"finding": "Evidence summary"})))
    monkeypatch.setattr(openrouter_provider.httpx, "post", post)
    result = gateway.run_text("system.ping", variables={}, schema=Analysis)
    assert result.data.finding == "Evidence summary"
    assert post.call_args.kwargs["headers"]["Authorization"] == "Bearer test-key"
    body = post.call_args.kwargs["json"]
    assert body["provider"] == {"require_parameters": True}
    json_schema = body["response_format"]["json_schema"]
    assert json_schema["strict"] is True
    assert json_schema["schema"] == openrouter_provider._strict_schema(
        Analysis.model_json_schema()
    )
    assert json_schema["schema"]["additionalProperties"] is False
    assert "tools" not in body
    run = AIRun.objects.get(pk=result.ai_run_id)
    assert run.provider == "openrouter"
    assert run.cost_usd == Decimal("0.000135")
    assert run.provider_request_id == "generation-test"


def test_web_search_accepts_provider_citations_only(provider, monkeypatch):
    post = Mock(return_value=response(
        content="https://mentioned-in-text.example",
        annotations=[{
            "type": "url_citation",
            "url_citation": {"url": "https://example.org/source", "title": "Source"},
        }],
    ))
    monkeypatch.setattr(openrouter_provider.httpx, "post", post)
    request = TextRequest(
        task="research.web_search", model="openai/gpt-5.2", system=["Search now"],
        user="Coffee", effort="medium", max_tokens=512,
        web_search=WebSearchOptions(max_uses=3, blocked_domains=["blocked.example"]),
    )
    result = provider.text(request)
    body = post.call_args.kwargs["json"]
    assert body["max_tool_calls"] == 3
    assert body["tools"][0]["parameters"]["excluded_domains"] == ["blocked.example"]
    assert result.citations == [{"url": "https://example.org/source", "title": "Source"}]

    post.return_value = response(content="https://mentioned-in-text.example")
    assert provider.text(request).outcome == OUTCOME_WEB_SEARCH_FAILED


@pytest.mark.django_db
def test_missing_key_fails_without_request(provider, monkeypatch, settings):
    settings.OPENROUTER_API_KEY = ""
    post = Mock()
    monkeypatch.setattr(openrouter_provider.httpx, "post", post)
    with pytest.raises(ProviderNotConfigured, match="OPENROUTER_API_KEY"):
        gateway.run_text("system.ping", variables={})
    post.assert_not_called()


def test_rate_limit_is_retryable(provider, monkeypatch):
    monkeypatch.setattr(openrouter_provider.httpx, "post", Mock(
        return_value=httpx.Response(429, headers={"retry-after": "7"})
    ))
    request = TextRequest("system.ping", "openai/gpt-5.2", [], "Reply", "low", 64)
    with pytest.raises(ProviderError, match="rate_limited") as raised:
        provider.text(request)
    assert raised.value.retryable
    assert raised.value.retry_after == 7

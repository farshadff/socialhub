import pytest

from apps.accounts.tests.factories import make_account
from apps.ai.models import AIRun
from apps.research.collectors.base import SignalDraft
from apps.research.collectors.instagram import InstagramCollector
from apps.research.models import ResearchSource, TrendSignal

pytestmark = pytest.mark.django_db
SEARCH = "/api/v1/research/search/"


def test_topic_search_to_content_draft(operator_api, settings, django_capture_on_commit_callbacks):
    settings.SOCIALHUB_AI_TEXT_PROVIDER = "fake"
    settings.SOCIALHUB_IG_RESEARCH_ENABLED = False
    account = make_account()
    other = make_account()
    scope = {"account": account.pk}
    assert operator_api.get(SEARCH, scope).json() == {"search": None}

    query = "#streetfood"
    for _ in range(2):
        with django_capture_on_commit_callbacks(execute=True):
            response = operator_api.post(SEARCH, {**scope, "query": query}, format="json")
        assert response.status_code == 202
        run = operator_api.get(SEARCH, scope).json()["search"]
        assert run["status"] == "completed"
        assert run["hashtag"] == "streetfood"
        assert run["by_source"]["instagram_hashtag"]["status"] == "error:feature_disabled"
        assert run["by_source"]["web_search"]["status"] == "ok"
        assert len(run["results"]) == 3
        assert {result["kind"] for result in run["results"]} == {"web_search"}

    assert not ResearchSource.objects.exists()
    assert not TrendSignal.objects.exists()
    scenario_url = f"{SEARCH}{run['id']}/scenarios/"
    other_scope = {"account": other.pk}
    assert operator_api.get(SEARCH, other_scope).json() == {"search": None}
    assert operator_api.post(scenario_url, other_scope, format="json").status_code == 404

    with django_capture_on_commit_callbacks(execute=True):
        response = operator_api.post(scenario_url, {**scope, "brief": "For home cooks"},
                                     format="json")
    assert response.status_code == 202
    scenario_job = operator_api.get(SEARCH, scope).json()["search"]["scenarios"]
    assert len(scenario_job["result"]["scenarios"]) == 3
    scenario = {**scenario_job["result"]["scenarios"][0], "direction": "Show a family recipe"}
    with django_capture_on_commit_callbacks(execute=True):
        response = operator_api.post(f"{SEARCH}{run['id']}/content/", {
            **scope, "scenario_job_id": scenario_job["id"], "scenario": scenario,
            "notes": "Close with a question",
        }, format="json")
    assert response.status_code == 202
    draft = operator_api.get(SEARCH, scope).json()["search"]["content"]
    assert draft["result"]["script"] and draft["result"]["caption"]
    assert draft["result"]["scenario_job_id"] == scenario_job["id"]
    prompt = AIRun.objects.get(job_id=draft["id"], task="research.content_draft").payload
    assert "Show a family recipe" in prompt["request"]["user"]
    assert "Close with a question" in prompt["request"]["user"]


def test_topic_search_uses_instagram_when_connected(operator_api, settings, monkeypatch,
                                                    django_capture_on_commit_callbacks):
    settings.SOCIALHUB_AI_TEXT_PROVIDER = "fake"
    settings.SOCIALHUB_IG_RESEARCH_ENABLED = True
    account = make_account(connection={"provider": "graph_api", "status": "connected",
                                       "capabilities": {"research": True}})
    monkeypatch.setattr("apps.instagram.providers.registry.provider_configured", lambda _: True)
    collected = []

    def collect(_self, source, ctx):
        collected.append((source.value, ctx.account.pk))
        return [SignalDraft(kind="instagram_hashtag", url="https://instagram.com/p/abc/",
                            title="A street food post", metrics={"likes": 100})]

    monkeypatch.setattr(InstagramCollector, "collect", collect)
    scope = {"account": account.pk}
    with django_capture_on_commit_callbacks(execute=True):
        response = operator_api.post(SEARCH, {**scope, "query": "Street Food"}, format="json")
    assert response.status_code == 202
    search = operator_api.get(SEARCH, scope).json()["search"]
    assert collected == [("streetfood", account.pk)]
    assert search["hashtag"] == "streetfood"
    assert search["by_source"]["instagram_hashtag"]["status"] == "ok"
    assert search["results"][-1]["metrics"] == {"likes": 100}

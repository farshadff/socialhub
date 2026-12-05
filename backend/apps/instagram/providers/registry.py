"""Provider registry (E00-S04 rule 8).

`get_provider(name)` returns the adapter for a stored `AccountConnection.provider`. `graph_api`
uses Meta's Instagram API with Unified Login and is available when the Meta app settings,
Unified Login configuration, API version and HTTPS callback are present.
"""

from __future__ import annotations

from django.conf import settings

from .base import InstagramProvider, ProviderNotConfigured
from .fake import FakeProvider
from .graph_api import GraphAPIProvider
from .manual import ManualProvider

PROVIDER_NAMES = ("graph_api", "manual", "fake")
META_SETTINGS = ("SOCIALHUB_META_APP_ID", "SOCIALHUB_META_APP_SECRET",
                 "SOCIALHUB_META_CONFIG_ID", "SOCIALHUB_META_REDIRECT_URI",
                 "SOCIALHUB_IG_API_VERSION")

_INSTANCES: dict[str, InstagramProvider] = {}


def allowed_providers() -> list[str]:
    return list(settings.SOCIALHUB_IG_ALLOWED_PROVIDERS)


def missing_settings(name: str) -> list[str]:
    """Settings the provider still needs on this server (only `graph_api` needs any)."""
    if name != "graph_api":
        return []
    missing = [setting for setting in META_SETTINGS if not getattr(settings, setting, "")]
    redirect_uri = getattr(settings, "SOCIALHUB_META_REDIRECT_URI", "")
    if redirect_uri and not redirect_uri.startswith("https://"):
        missing.append("SOCIALHUB_META_REDIRECT_URI (HTTPS required)")
    return missing


def provider_configured(name: str) -> bool:
    """Whether the selected adapter has the settings it needs."""
    if name == "graph_api":
        return not missing_settings(name)
    return name in PROVIDER_NAMES


def ensure_configured(name: str) -> None:
    if name == "graph_api":
        missing = missing_settings("graph_api")
        if missing:
            raise ProviderNotConfigured("graph_api", missing)
    if name not in PROVIDER_NAMES:
        raise ProviderNotConfigured(name, [], reason="unknown_provider")


def get_provider(name: str) -> InstagramProvider:
    ensure_configured(name)
    if name not in _INSTANCES:
        _INSTANCES[name] = {"fake": FakeProvider, "manual": ManualProvider,
                            "graph_api": GraphAPIProvider}[name]()
    return _INSTANCES[name]

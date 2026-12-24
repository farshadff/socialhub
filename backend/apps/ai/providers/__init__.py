"""Provider adapters used by the AI gateway."""

from __future__ import annotations

TEXT_PROVIDERS = ("openrouter", "fake")
IMAGE_PROVIDERS = ("openrouter", "fake")


def text_provider(name: str):
    if name == "openrouter":
        from .openrouter_provider import OpenRouterTextProvider

        return OpenRouterTextProvider()
    if name == "fake":
        from .fake import FakeTextProvider

        return FakeTextProvider()
    raise LookupError(f"Unknown text provider {name!r}.")


def image_provider(name: str):
    if name == "openrouter":
        from .openrouter_image_provider import OpenRouterImageProvider

        return OpenRouterImageProvider()
    if name == "fake":
        from .fake import FakeImageProvider

        return FakeImageProvider()
    raise LookupError(f"Unknown image provider {name!r}.")

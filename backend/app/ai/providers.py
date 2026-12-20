"""AI provider abstraction. The application never depends on a specific vendor: swap providers via AI_PROVIDER.

Providers only rephrase/interpret text. They never compute numbers: every figure handed to a provider comes
from deterministic SQL/Python and the provider is instructed to use only those facts."""
import logging
import time
from dataclasses import dataclass
from typing import Protocol

from app.core.config import settings

log = logging.getLogger("ovelo.ai")


class AIUnavailable(Exception):
    pass


@dataclass
class AIResult:
    text: str
    provider: str
    model: str | None
    latency_ms: int


class AIProvider(Protocol):
    name: str
    model: str | None

    def complete(self, system: str, prompt: str, max_tokens: int = 1024) -> AIResult: ...


class NoProvider:
    name = "none"
    model = None

    def complete(self, system: str, prompt: str, max_tokens: int = 1024) -> AIResult:
        raise AIUnavailable("No AI provider configured")


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, api_key: str | None, model: str):
        import anthropic  # imported lazily so the app runs without the package/credentials

        self._anthropic = anthropic
        # Empty key -> SDK resolves credentials from the environment (ANTHROPIC_API_KEY / `ant auth login` profile)
        self.client = anthropic.Anthropic(api_key=api_key) if api_key else anthropic.Anthropic()
        self.model = model

    def complete(self, system: str, prompt: str, max_tokens: int = 1024) -> AIResult:
        started = time.monotonic()
        try:
            response = self.client.beta.messages.create(
                model=self.model,
                max_tokens=max_tokens,
                system=system,
                output_config={"effort": "low"},
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
                messages=[{"role": "user", "content": prompt}],
            )
        except self._anthropic.RateLimitError as e:
            raise AIUnavailable("AI provider rate limited") from e
        except self._anthropic.APIStatusError as e:
            log.warning("AI provider error %s", e.status_code)
            raise AIUnavailable(f"AI provider error {e.status_code}") from e
        except self._anthropic.APIConnectionError as e:
            raise AIUnavailable("AI provider unreachable") from e
        if response.stop_reason == "refusal":
            raise AIUnavailable("AI provider declined the request")
        text = "".join(b.text for b in response.content if getattr(b, "type", None) == "text").strip()
        if not text:
            raise AIUnavailable("Empty AI response")
        return AIResult(text=text, provider=self.name, model=response.model,
                        latency_ms=int((time.monotonic() - started) * 1000))


_provider: AIProvider | None = None


def get_provider() -> AIProvider:
    global _provider
    if _provider is None:
        if settings.AI_PROVIDER == "anthropic":
            try:
                _provider = AnthropicProvider(settings.AI_API_KEY or None, settings.AI_MODEL)
            except Exception:  # missing package / credentials -> degrade to deterministic only
                log.exception("Could not initialise AI provider; continuing without it")
                _provider = NoProvider()
        else:
            _provider = NoProvider()
    return _provider


def set_provider(p: AIProvider | None) -> None:
    """For tests / runtime reconfiguration."""
    global _provider
    _provider = p

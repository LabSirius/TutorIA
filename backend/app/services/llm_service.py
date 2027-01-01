"""LLM provider layer.

Today TutorIA runs a single local provider (Ollama, via its OpenAI-compatible
API). This module is structured so that adding Claude API in a future phase is
a new provider class + one line in `get_provider` + configuration — with no
change to callers. Providers all expose the same `generate(...)` coroutine, so
the router (router_service) can pick one by name without callers caring how it
is implemented. See RF-23.
"""
import json
import logging
import time

from openai import AsyncOpenAI

from app.config import settings

logger = logging.getLogger(__name__)

# Turns thinking off: on a CPU it delays the reply by minutes, and the student
# must never see it. Models that cannot think ignore it.
_REASONING_EFFORT = "none"


class InvalidStructuredOutput(ValueError):
    """The model did not return complete, valid JSON; the attempt can be retried."""


def _check_json_object(content: str | None, finish_reason: str | None) -> None:
    if finish_reason == "length":
        raise InvalidStructuredOutput("The JSON reply was cut off by the token limit")
    try:
        data = json.loads(content or "")
    except ValueError as exc:
        raise InvalidStructuredOutput(f"The reply is not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise InvalidStructuredOutput("The JSON reply is not an object")


class OllamaProvider:
    """LLM provider backed by an OpenAI-compatible endpoint (Ollama).

    A future ClaudeProvider will expose the SAME `generate` signature, so
    callers (the chat router) never need to change when a provider is added.
    """

    name = "ollama"

    def __init__(
        self,
        base_url: str | None = None,
        api_key: str | None = None,
        default_model: str | None = None,
    ):
        self._client = AsyncOpenAI(
            base_url=base_url or settings.llm_base_url,
            api_key=api_key or settings.llm_api_key,
        )
        self.default_model = default_model or settings.llm_model

    async def generate(
        self,
        messages: list[dict],
        system_prompt: str,
        model: str | None = None,
        temperature: float = 0.7,
        max_tokens: int | None = None,
        json_schema: dict | None = None,
    ) -> str:
        """Generate a completion. `model=None` uses the provider's configured
        default model.

        With `json_schema` the reply is the JSON text of an object that follows
        it. Raises InvalidStructuredOutput if it was cut off or is not JSON.
        """
        full_messages = [{"role": "system", "content": system_prompt}, *messages]
        chosen_model = model or self.default_model
        tokens = max_tokens if max_tokens is not None else settings.llm_max_tokens

        extra = {}
        if json_schema is not None:
            extra["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "reply", "strict": True, "schema": json_schema},
            }

        start = time.monotonic()
        response = await self._client.chat.completions.create(
            model=chosen_model,
            messages=full_messages,
            temperature=temperature,
            max_tokens=tokens,
            reasoning_effort=_REASONING_EFFORT,
            **extra,
        )
        elapsed = time.monotonic() - start

        usage = response.usage
        logger.info(
            "LLM request: provider=%s model=%s tokens_in=%s tokens_out=%s latency=%.2fs",
            self.name,
            chosen_model,
            usage.prompt_tokens if usage else "?",
            usage.completion_tokens if usage else "?",
            elapsed,
        )
        choice = response.choices[0]
        if json_schema is not None:
            _check_json_object(choice.message.content, choice.finish_reason)
        return choice.message.content

    async def stream(
        self,
        messages: list[dict],
        system_prompt: str,
        model: str | None = None,
        temperature: float = 0.7,
        max_tokens: int | None = None,
    ):
        """Stream a completion token-by-token."""
        full_messages = [{"role": "system", "content": system_prompt}, *messages]
        chosen_model = model or self.default_model
        tokens = max_tokens if max_tokens is not None else settings.llm_max_tokens

        stream = await self._client.chat.completions.create(
            model=chosen_model,
            messages=full_messages,
            temperature=temperature,
            max_tokens=tokens,
            reasoning_effort=_REASONING_EFFORT,
            stream=True,
        )
        try:
            async for chunk in stream:
                delta = chunk.choices[0].delta
                if delta.content:
                    yield delta.content
        finally:
            # Closing the HTTP response when the consumer stops early makes
            # Ollama stop generating instead of finishing an unread reply.
            await stream.close()


# Provider registry. Instances are cached so the underlying HTTP clients are
# reused across requests.
_providers: dict[str, OllamaProvider] = {}


def get_provider(name: str = "ollama") -> OllamaProvider:
    """Return the LLM provider for `name`. Currently only 'ollama' exists; a
    future phase adds 'claude' here (RF-23) without changing callers."""
    if name not in _providers:
        if name == "ollama":
            _providers[name] = OllamaProvider()
        else:
            # Future: elif name == "claude": _providers[name] = ClaudeProvider()
            raise ValueError(f"LLM provider '{name}' is not implemented yet")
    return _providers[name]

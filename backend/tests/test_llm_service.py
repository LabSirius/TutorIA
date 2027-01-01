from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.config import settings
from app.services.llm_service import InvalidStructuredOutput, OllamaProvider, get_provider


def _mock_completion(content: str = "ok"):
    response = MagicMock()
    response.choices = [MagicMock()]
    response.choices[0].message.content = content
    response.usage = MagicMock(prompt_tokens=5, completion_tokens=7)
    return response


async def test_generate_returns_content():
    provider = OllamaProvider()
    with patch.object(
        provider._client.chat.completions,
        "create",
        new_callable=AsyncMock,
        return_value=_mock_completion("Respuesta del LLM"),
    ):
        result = await provider.generate(
            messages=[{"role": "user", "content": "Hola"}],
            system_prompt="Eres TutorIA.",
        )
    assert result == "Respuesta del LLM"


async def test_generate_prepends_system_prompt():
    provider = OllamaProvider()
    with patch.object(
        provider._client.chat.completions,
        "create",
        new_callable=AsyncMock,
        return_value=_mock_completion(),
    ) as create:
        await provider.generate(
            messages=[{"role": "user", "content": "test"}],
            system_prompt="System prompt here",
        )
    messages = create.call_args.kwargs["messages"]
    assert messages[0] == {"role": "system", "content": "System prompt here"}


async def test_generate_model_none_uses_configured_default():
    provider = OllamaProvider()
    with patch.object(
        provider._client.chat.completions,
        "create",
        new_callable=AsyncMock,
        return_value=_mock_completion(),
    ) as create:
        await provider.generate(
            messages=[{"role": "user", "content": "t"}],
            system_prompt="s",
            model=None,
        )
    assert create.call_args.kwargs["model"] == settings.llm_model


async def test_generate_forwards_temperature():
    provider = OllamaProvider()
    with patch.object(
        provider._client.chat.completions,
        "create",
        new_callable=AsyncMock,
        return_value=_mock_completion(),
    ) as create:
        await provider.generate(
            messages=[{"role": "user", "content": "t"}],
            system_prompt="s",
            temperature=0.15,
        )
    assert create.call_args.kwargs["temperature"] == 0.15


def test_get_provider_returns_ollama_and_caches():
    provider = get_provider("ollama")
    assert provider.name == "ollama"
    assert get_provider("ollama") is provider  # cached singleton


def test_get_provider_unknown_raises():
    with pytest.raises(ValueError):
        get_provider("claude")  # not implemented yet


class _FakeChunkStream:
    """Stands in for the OpenAI AsyncStream returned by create(stream=True)."""

    def __init__(self, contents: list[str]):
        self._contents = contents
        self.read = 0
        self.close = AsyncMock()

    def __aiter__(self):
        return self

    async def __anext__(self):
        if self.read == len(self._contents):
            raise StopAsyncIteration
        chunk = MagicMock()
        chunk.choices[0].delta.content = self._contents[self.read]
        self.read += 1
        return chunk


async def test_stream_yields_content_deltas_and_closes():
    provider = OllamaProvider()
    fake = _FakeChunkStream(["Hola", "", " mundo"])
    with patch.object(
        provider._client.chat.completions, "create", new_callable=AsyncMock, return_value=fake
    ):
        deltas = [d async for d in provider.stream([], system_prompt="Eres TutorIA.")]
    assert deltas == ["Hola", " mundo"]
    fake.close.assert_awaited_once()


async def test_stream_closed_early_closes_llm_response():
    provider = OllamaProvider()
    fake = _FakeChunkStream(["Hola", " mundo", " cruel"])
    with patch.object(
        provider._client.chat.completions, "create", new_callable=AsyncMock, return_value=fake
    ):
        stream = provider.stream([], system_prompt="Eres TutorIA.")
        assert await anext(stream) == "Hola"
        await stream.aclose()
    # The HTTP response is closed, so Ollama stops generating the rest.
    fake.close.assert_awaited_once()
    assert fake.read == 1


# --- Thinking and structured output -------------------------------------------

SCHEMA = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"]}


async def _generate_json(content, finish_reason="stop"):
    provider = OllamaProvider()
    completion = _mock_completion(content)
    completion.choices[0].finish_reason = finish_reason
    with patch.object(
        provider._client.chat.completions, "create", new_callable=AsyncMock, return_value=completion
    ) as create:
        return await provider.generate([], "s", json_schema=SCHEMA), create.call_args.kwargs


async def test_thinking_is_disabled_and_reasoning_is_not_streamed():
    provider = OllamaProvider()
    with patch.object(
        provider._client.chat.completions,
        "create",
        new_callable=AsyncMock,
        return_value=_mock_completion(),
    ) as create:
        await provider.generate([], "s")
        assert create.call_args.kwargs["reasoning_effort"] == "none"
        assert "response_format" not in create.call_args.kwargs

        # Reasoning comes in chunks without content.
        create.return_value = _FakeChunkStream([None, "Hola"])
        assert [d async for d in provider.stream([], "s")] == ["Hola"]
        assert create.call_args.kwargs["reasoning_effort"] == "none"


async def test_structured_output_sends_the_schema():
    reply, kwargs = await _generate_json('{"ok": true}')
    assert reply == '{"ok": true}'
    assert kwargs["response_format"]["type"] == "json_schema"
    assert kwargs["response_format"]["json_schema"]["schema"] == SCHEMA


@pytest.mark.parametrize("content,finish_reason", [
    ('{"ok": tr', "length"),
    ('{"ok": true}', "length"),
    ('{"ok": tr', "stop"),
    ("Claro, aquí está", "stop"),
    ("[1]", "stop"),
    ("", "stop"),
    (None, "stop"),
])
async def test_broken_structured_output_is_a_failed_attempt(content, finish_reason):
    with pytest.raises(InvalidStructuredOutput):
        await _generate_json(content, finish_reason)

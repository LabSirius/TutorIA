import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

LLM_PATCH = "app.services.chat_service.llm_service.get_provider"
GAMIFICATION_PATCH = "app.services.chat_service.gamification_service"


@pytest.fixture(autouse=True)
def _default_student_is_1(monkeypatch):
    # Tests create the default student as id 1; ignore the developer's local .env.
    from app.config import settings

    monkeypatch.setattr(settings, "openedx_default_student_id", 1)
    # Auth off unless a test enables it, whatever the local .env says.
    monkeypatch.setattr(settings, "provider_api_key", "")


@pytest.fixture(autouse=True)
def openedx_user_lookup(monkeypatch):
    """Open edX's auth_user lookup; unavailable unless a test sets its return value."""
    from app.gateways.openedx_gateway.mysql_client import OpenEdxMySQLUnavailableError
    from app.services import chat_service

    lookup = AsyncMock(side_effect=OpenEdxMySQLUnavailableError("not configured"))
    monkeypatch.setattr(chat_service.openedx_users, "get_user_by_id", lookup)
    return lookup


def _mock_llm_provider(reply: str):
    """A stand-in LLM provider that returns (generate) or streams (stream) a fixed reply."""
    provider = MagicMock()
    provider.generate = AsyncMock(return_value=reply)

    async def stream(*args, **kwargs):
        yield reply

    provider.stream = MagicMock(side_effect=stream)
    return provider


class _StreamingProvider:
    """A stand-in LLM provider whose stream() yields fixed tokens and records how far it got."""

    def __init__(self, tokens: list[str], first_delay: float = 0.0, delay: float = 0.0):
        self.tokens = tokens
        self.first_delay = first_delay
        self.delay = delay
        self.yielded = 0
        self.closed = False
        self.generate = AsyncMock()

    async def stream(self, messages, system_prompt, **kwargs):
        try:
            for i, token in enumerate(self.tokens):
                await asyncio.sleep(self.first_delay if i == 0 else self.delay)
                self.yielded += 1
                yield token
        finally:
            self.closed = True


async def _create_student(db, name: str, email: str, external_user_id: int | None = None):
    from app.models.student import Student

    student = Student(name=name, email=email, external_user_id=external_user_id)
    db.add(student)
    await db.commit()
    await db.refresh(student)
    return student


async def _sessions_of(db, student_id: int):
    from sqlalchemy import select

    from app.models.session import Session

    result = await db.execute(
        select(Session).where(Session.student_id == student_id).execution_options(
            populate_existing=True
        )
    )
    return result.scalars().all()


@pytest.mark.asyncio
async def test_chat_completions_returns_openai_shape(client, db, seeded_prompts):
    # Tables restart identity per test, so this is student 1 (the default).
    student = await _create_student(db, "Ana", "ana@test.com")
    assert student.id == 1

    with patch(LLM_PATCH, return_value=_mock_llm_provider("Hola Ana.")):
        response = await client.post("/v1/chat/completions", json={
            "model": "tutoria",
            "messages": [{"role": "user", "content": "Hola, quiero aprender Python"}],
        })

    assert response.status_code == 200
    data = response.json()
    assert data["id"].startswith("chatcmpl-")
    assert data["object"] == "chat.completion"
    assert isinstance(data["created"], int)
    assert data["model"] == "tutoria"
    assert data["choices"] == [{
        "index": 0,
        "message": {"role": "assistant", "content": "Hola Ana."},
        "finish_reason": "stop",
    }]
    assert data["usage"] == {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}


@pytest.mark.asyncio
async def test_chat_completions_reuses_latest_session_and_uses_last_user_message(
    client, db, seeded_prompts
):
    student = await _create_student(db, "Carlos", "carlos@test.com")

    with patch(LLM_PATCH, return_value=_mock_llm_provider("Respuesta del tutor.")):
        await client.post("/v1/chat/completions", json={
            "model": "tutoria",
            "messages": [{"role": "user", "content": "Hola"}],
        })
        # The framework resends its own history; only the last user turn counts.
        await client.post("/v1/chat/completions", json={
            "model": "tutoria",
            "messages": [
                {"role": "system", "content": "Eres un asistente."},
                {"role": "user", "content": "Hola"},
                {"role": "assistant", "content": "Respuesta del tutor."},
                {"role": "user", "content": "Qué es una variable?"},
            ],
        })

    sessions = await _sessions_of(db, student.id)
    assert len(sessions) == 1
    history = sessions[0].message_history
    assert [m["content"] for m in history if m["role"] == "user"] == [
        "Hola", "Qué es una variable?",
    ]
    assert len(history) == 4


async def _students(db):
    from sqlalchemy import select

    from app.models.student import Student

    result = await db.execute(
        select(Student).order_by(Student.id).execution_options(populate_existing=True)
    )
    return result.scalars().all()


@pytest.mark.asyncio
async def test_chat_completions_new_openedx_user_creates_student(
    client, db, seeded_prompts, openedx_user_lookup
):
    default = await _create_student(db, "Default", "default@test.com")

    with patch(LLM_PATCH, return_value=_mock_llm_provider("Hola.")):
        response = await client.post("/v1/chat/completions", json={
            "model": "tutoria",
            "messages": [{"role": "user", "content": "Hola"}],
            "user": "1234",
        })

    assert response.status_code == 200
    students = await _students(db)
    assert len(students) == 2
    new = students[1]
    assert new.external_user_id == 1234
    # Open edX's MySQL is unavailable here: provisional name and email.
    assert new.name == "Estudiante 1234"
    assert new.email == "openedx-user-1234@tutoria.invalid"
    openedx_user_lookup.assert_awaited_once_with(1234)
    assert len(await _sessions_of(db, new.id)) == 1
    assert len(await _sessions_of(db, default.id)) == 0


@pytest.mark.asyncio
async def test_chat_completions_reuses_student_of_known_openedx_user(
    client, db, seeded_prompts, openedx_user_lookup
):
    with patch(LLM_PATCH, return_value=_mock_llm_provider("Respuesta.")):
        for text in ("Hola", "Qué es una variable?"):
            response = await client.post("/v1/chat/completions", json={
                "model": "tutoria",
                "messages": [{"role": "user", "content": text}],
                "user": "1234",
            })
            assert response.status_code == 200

    (student,) = await _students(db)
    assert student.external_user_id == 1234
    (session,) = await _sessions_of(db, student.id)
    assert len(session.message_history) == 4
    # Looked up only when the student was created.
    openedx_user_lookup.assert_awaited_once()


@pytest.mark.asyncio
async def test_chat_completions_names_new_student_from_openedx(
    client, db, seeded_prompts, openedx_user_lookup
):
    openedx_user_lookup.side_effect = None
    openedx_user_lookup.return_value = {"name": "Lucía Pérez", "email": "lucia@utp.edu.co"}

    with patch(LLM_PATCH, return_value=_mock_llm_provider("Hola Lucía.")):
        response = await client.post("/v1/chat/completions", json={
            "model": "tutoria",
            "messages": [{"role": "user", "content": "Hola"}],
            "user": "77",
        })

    assert response.status_code == 200
    (student,) = await _students(db)
    assert (student.name, student.email, student.external_user_id) == (
        "Lucía Pérez", "lucia@utp.edu.co", 77,
    )


@pytest.mark.asyncio
async def test_chat_completions_links_existing_student_with_same_email(
    client, db, seeded_prompts, openedx_user_lookup
):
    # E.g. created earlier by the enrollment sync, which matches on email.
    synced = await _create_student(db, "lucia", "lucia@utp.edu.co")
    openedx_user_lookup.side_effect = None
    openedx_user_lookup.return_value = {"name": "Lucía Pérez", "email": "lucia@utp.edu.co"}

    with patch(LLM_PATCH, return_value=_mock_llm_provider("Hola.")):
        response = await client.post("/v1/chat/completions", json={
            "model": "tutoria",
            "messages": [{"role": "user", "content": "Hola"}],
            "user": "77",
        })

    assert response.status_code == 200
    (student,) = await _students(db)
    assert student.id == synced.id
    assert student.external_user_id == 77
    assert len(await _sessions_of(db, synced.id)) == 1


@pytest.mark.asyncio
async def test_chat_completions_without_user_uses_default_student(
    client, db, seeded_prompts, openedx_user_lookup
):
    default = await _create_student(db, "Default", "default@test.com")

    with patch(LLM_PATCH, return_value=_mock_llm_provider("Hola.")):
        response = await client.post("/v1/chat/completions", json={
            "model": "tutoria",
            "messages": [{"role": "user", "content": "Hola"}],
        })

    assert response.status_code == 200
    assert [s.id for s in await _students(db)] == [default.id]
    assert len(await _sessions_of(db, default.id)) == 1
    openedx_user_lookup.assert_not_awaited()


@pytest.mark.asyncio
async def test_chat_completions_non_integer_user_falls_back_to_default(
    client, db, seeded_prompts
):
    student = await _create_student(db, "Ana", "ana@test.com")

    with patch(LLM_PATCH, return_value=_mock_llm_provider("Hola.")):
        response = await client.post("/v1/chat/completions", json={
            "model": "tutoria",
            "messages": [{"role": "user", "content": "Hola"}],
            "user": "edx-username",
        })

    assert response.status_code == 200
    assert response.json()["object"] == "chat.completion"
    assert len(await _sessions_of(db, student.id)) == 1


@pytest.mark.asyncio
async def test_chat_completions_welcome_without_user_message(client, db):
    from sqlalchemy import func, select

    from app.models.session import Session
    from app.models.student import Student
    from app.routers.openai_compat import WELCOME_MESSAGE

    await _create_student(db, "Ana", "ana@test.com")
    provider = _mock_llm_provider("No debería usarse.")

    with patch(LLM_PATCH, return_value=provider), patch(
        "app.routers.openai_compat.stream_chat_turn"
    ) as chat_turn:
        response = await client.post("/v1/chat/completions", json={
            "model": "tutoria",
            "messages": [
                {"role": "system", "content": "Eres un asistente."},
                {"role": "system", "content": "Contexto del curso."},
            ],
        })

    assert response.status_code == 200
    data = response.json()
    assert data["id"].startswith("chatcmpl-")
    assert data["object"] == "chat.completion"
    assert data["model"] == "tutoria"
    assert data["choices"] == [{
        "index": 0,
        "message": {"role": "assistant", "content": WELCOME_MESSAGE},
        "finish_reason": "stop",
    }]
    assert WELCOME_MESSAGE == "¡Hola! Soy TutorIA. ¿En qué tema quieres que trabajemos hoy?"
    chat_turn.assert_not_called()
    provider.generate.assert_not_called()
    provider.stream.assert_not_called()
    assert await db.scalar(select(func.count()).select_from(Session)) == 0
    assert await db.scalar(select(func.count()).select_from(Student)) == 1


@pytest.mark.asyncio
async def test_chat_completions_400_for_empty_user_message(client):
    response = await client.post("/v1/chat/completions", json={
        "model": "tutoria",
        "messages": [{"role": "user", "content": "   "}],
    })
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_chat_completions_404_for_missing_default_student(client):
    # No `user` and no default student in the database.
    response = await client.post("/v1/chat/completions", json={
        "model": "tutoria",
        "messages": [{"role": "user", "content": "Hola"}],
    })
    assert response.status_code == 404


def _sse_events(body: str) -> list:
    """Parse an SSE body into decoded JSON chunks, keeping the [DONE] sentinel as-is."""
    import json

    events = []
    for block in body.split("\n\n"):
        if not block:
            continue
        assert block.startswith("data: ")
        payload = block[len("data: "):]
        events.append(payload if payload == "[DONE]" else json.loads(payload))
    return events


def _streamed_content(events: list) -> str:
    return "".join(
        e["choices"][0]["delta"].get("content", "")
        for e in events
        if e != "[DONE]" and e["choices"]
    )


@pytest.mark.asyncio
async def test_chat_completions_stream_forwards_each_token(client, db, seeded_prompts):
    student = await _create_student(db, "Ana", "ana@test.com")
    tokens = ["Hola", " Ana", ".", " Una variable", " guarda", " un valor;\n", "veamos."]
    reply = "".join(tokens)
    provider = _StreamingProvider(tokens)

    with patch(LLM_PATCH, return_value=provider), patch(
        GAMIFICATION_PATCH, new_callable=AsyncMock
    ) as gamification:
        response = await client.post("/v1/chat/completions", json={
            "model": "tutoria",
            "messages": [{"role": "user", "content": "Qué es una variable?"}],
            "stream": True,
        })

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    events = _sse_events(response.text)

    assert events[-1] == "[DONE]"
    chunks = events[:-1]
    assert chunks[0]["choices"] == [
        {"index": 0, "delta": {"role": "assistant"}, "finish_reason": None}
    ]
    assert chunks[-1]["choices"] == [{"index": 0, "delta": {}, "finish_reason": "stop"}]
    content_chunks = chunks[1:-1]
    # Each LLM token is its own content chunk, in order.
    assert [c["choices"][0]["delta"] for c in content_chunks] == [
        {"content": t} for t in tokens
    ]
    assert all(c["choices"][0]["finish_reason"] is None for c in content_chunks)

    assert all(c["object"] == "chat.completion.chunk" for c in chunks)
    assert all(c["model"] == "tutoria" for c in chunks)
    assert len({c["id"] for c in chunks}) == 1
    assert chunks[0]["id"].startswith("chatcmpl-")
    assert len({c["created"] for c in chunks}) == 1
    provider.generate.assert_not_called()

    # Persisted once, after generation, with the full reply and its prompt_key.
    sessions = await _sessions_of(db, student.id)
    assert len(sessions) == 1
    user_entry, assistant_entry = sessions[0].message_history
    assert user_entry["role"] == "user"
    assert user_entry["content"] == "Qué es una variable?"
    assert user_entry["prompt_key"] is None
    assert assistant_entry["role"] == "assistant"
    assert assistant_entry["content"] == reply
    assert assistant_entry["prompt_key"]
    assert "interrupted" not in assistant_entry
    gamification.award_xp.assert_awaited_once()
    gamification.update_streak.assert_awaited_once()
    gamification.check_and_award_badges.assert_awaited_once()


@pytest.mark.asyncio
async def test_chat_completions_stream_welcome_without_user_message(client, db):
    from sqlalchemy import func, select

    from app.models.session import Session
    from app.routers.openai_compat import WELCOME_MESSAGE

    await _create_student(db, "Ana", "ana@test.com")
    provider = _mock_llm_provider("No debería usarse.")

    with patch(LLM_PATCH, return_value=provider), patch(
        "app.routers.openai_compat.stream_chat_turn"
    ) as stream_turn:
        response = await client.post("/v1/chat/completions", json={
            "model": "tutoria",
            "messages": [{"role": "system", "content": "Eres un asistente."}],
            "stream": True,
        })

    assert response.status_code == 200
    events = _sse_events(response.text)
    assert events[0]["choices"][0]["delta"] == {"role": "assistant"}
    assert _streamed_content(events) == WELCOME_MESSAGE
    assert events[-2]["choices"][0]["finish_reason"] == "stop"
    assert events[-1] == "[DONE]"
    stream_turn.assert_not_called()
    provider.generate.assert_not_called()
    provider.stream.assert_not_called()
    assert await db.scalar(select(func.count()).select_from(Session)) == 0


@pytest.mark.asyncio
async def test_chat_completions_stream_includes_usage_chunk_when_requested(client):
    response = await client.post("/v1/chat/completions", json={
        "model": "tutoria",
        "messages": [{"role": "system", "content": "Eres un asistente."}],
        "stream": True,
        "stream_options": {"include_usage": True},
    })

    events = _sse_events(response.text)
    assert events[-3]["choices"][0]["finish_reason"] == "stop"
    usage_chunk = events[-2]
    assert usage_chunk["object"] == "chat.completion.chunk"
    assert usage_chunk["id"] == events[0]["id"]
    assert usage_chunk["choices"] == []
    assert usage_chunk["usage"] == {
        "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0,
    }
    assert events[-1] == "[DONE]"


@pytest.mark.asyncio
async def test_chat_completions_stream_reports_errors_in_stream(client):
    from app.routers.openai_compat import STREAM_ERROR_MESSAGE

    response = await client.post("/v1/chat/completions", json={
        "model": "tutoria",
        "messages": [{"role": "user", "content": "Hola"}],
        "stream": True,
    })

    # No default student. The stream has already started, so the error
    # arrives as content, not as a 404.
    assert response.status_code == 200
    events = _sse_events(response.text)
    assert events[0]["choices"][0]["delta"] == {"role": "assistant"}
    assert _streamed_content(events) == STREAM_ERROR_MESSAGE
    assert events[-2]["choices"][0]["finish_reason"] == "stop"
    assert events[-1] == "[DONE]"


@pytest.mark.asyncio
async def test_chat_completions_stream_400_for_empty_user_message(client):
    response = await client.post("/v1/chat/completions", json={
        "model": "tutoria",
        "messages": [{"role": "user", "content": ""}],
        "stream": True,
    })
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_chat_completions_stream_keepalive_stops_after_first_token(
    client, db, seeded_prompts
):
    await _create_student(db, "Ana", "ana@test.com")
    tokens = ["Hola", " Ana,", " empecemos."]
    reply = "".join(tokens)
    # Slow first token (prompt processing), then gaps longer than the keepalive
    # interval between tokens: keepalives must not reappear once content started.
    provider = _StreamingProvider(tokens, first_delay=0.5, delay=0.2)

    with patch(LLM_PATCH, return_value=provider), patch(
        "app.routers.openai_compat.KEEPALIVE_INTERVAL_SECONDS", 0.05
    ):
        response = await client.post("/v1/chat/completions", json={
            "model": "tutoria",
            "messages": [{"role": "user", "content": "Hola"}],
            "stream": True,
        })

    assert response.status_code == 200
    blocks = [b for b in response.text.split("\n\n") if b]
    keepalives = [i for i, b in enumerate(blocks) if b == ": keepalive"]
    first_content = next(i for i, b in enumerate(blocks) if '"content"' in b)

    assert '"role": "assistant"' in blocks[0]
    assert len(keepalives) >= 2
    # Keepalives only fill the wait between the role chunk and the first token.
    assert all(0 < i < first_content for i in keepalives)
    assert ": keepalive" not in blocks[first_content:]
    data_blocks = [b for b in blocks if b != ": keepalive"]
    assert _streamed_content(_sse_events("\n\n".join(data_blocks) + "\n\n")) == reply
    assert blocks[-1] == "data: [DONE]"


async def _assert_interrupted_turn(db, student_id: int, provider: _StreamingProvider):
    # Generation stopped: the LLM stream was closed and produces nothing more.
    assert provider.closed
    produced = provider.yielded
    assert produced < len(provider.tokens)
    await asyncio.sleep(0.2)
    assert provider.yielded == produced

    sessions = await _sessions_of(db, student_id)
    assert len(sessions) == 1
    user_entry, assistant_entry = sessions[0].message_history
    assert user_entry["content"] == "Hola"
    assert "interrupted" not in user_entry
    assert assistant_entry["role"] == "assistant"
    assert assistant_entry["content"] == "".join(provider.tokens[:produced])
    assert assistant_entry["prompt_key"]
    assert assistant_entry["interrupted"] is True


def _stream_request():
    from app.routers.openai_compat import ChatCompletionRequest

    return ChatCompletionRequest(
        model="tutoria",
        messages=[{"role": "user", "content": "Hola"}],
        stream=True,
    )


@pytest.mark.asyncio
async def test_chat_completions_stream_disconnect_saves_partial_reply(
    client, db, seeded_prompts
):
    """The client leaves after two tokens and the response generator is closed."""
    from app.routers.openai_compat import _stream_completion

    student = await _create_student(db, "Ana", "ana@test.com")
    provider = _StreamingProvider(["Hola", " Ana,", " hoy", " vemos", " variables."], delay=0.05)

    with patch(LLM_PATCH, return_value=provider), patch(
        GAMIFICATION_PATCH, new_callable=AsyncMock
    ) as gamification:
        stream = _stream_completion(_stream_request(), "Hola")
        received = []
        async for event in stream:
            if '"content"' in event:
                received.append(event)
            if len(received) == 2:
                break
        await stream.aclose()

    await _assert_interrupted_turn(db, student.id, provider)
    # The generation runs in its own task and may be a token ahead of the client.
    assert provider.yielded >= 2
    gamification.award_xp.assert_not_awaited()
    gamification.update_streak.assert_not_awaited()
    gamification.check_and_award_badges.assert_not_awaited()


@pytest.mark.asyncio
async def test_chat_completions_stream_cancellation_saves_partial_reply(
    client, db, seeded_prompts
):
    """The client leaves while a token is being generated: Starlette cancels the
    response task through an anyio cancel scope (level-triggered cancellation)."""
    import anyio

    from app.routers.openai_compat import _stream_completion

    student = await _create_student(db, "Ana", "ana@test.com")
    provider = _StreamingProvider(["Hola", " Ana,", " hoy", " vemos", " variables."], delay=0.5)
    first_content = anyio.Event()

    async def consume():
        async for event in _stream_completion(_stream_request(), "Hola"):
            if '"content"' in event:
                first_content.set()

    with patch(LLM_PATCH, return_value=provider), patch(
        GAMIFICATION_PATCH, new_callable=AsyncMock
    ) as gamification:
        async with anyio.create_task_group() as task_group:
            task_group.start_soon(consume)
            await first_content.wait()
            task_group.cancel_scope.cancel()

    await _assert_interrupted_turn(db, student.id, provider)
    assert provider.yielded == 1
    gamification.award_xp.assert_not_awaited()


async def _create_session(db, student_id: int, last_activity_minutes_ago: float | None,
                          started_minutes_ago: float = 300):
    """A session whose last message (or start, if None) is that many minutes old."""
    from datetime import datetime, timedelta, timezone

    from app.models.session import Session

    now = datetime.now(timezone.utc)
    history = []
    if last_activity_minutes_ago is not None:
        last = now - timedelta(minutes=last_activity_minutes_ago)
        history = [
            {"role": "user", "content": "Hola", "timestamp": (last - timedelta(minutes=1)).isoformat(),
             "prompt_key": None},
            {"role": "assistant", "content": "Hola, ¿qué quieres aprender?",
             "timestamp": last.isoformat(), "prompt_key": "diagnostic"},
        ]
    session = Session(
        student_id=student_id,
        started_at=now - timedelta(minutes=started_minutes_ago),
        message_history=history,
    )
    db.add(session)
    await db.commit()
    await db.refresh(session)
    return session


@pytest.mark.asyncio
async def test_chat_completions_reuses_session_within_inactivity_limit(
    client, db, seeded_prompts
):
    student = await _create_student(db, "Ana", "ana@test.com")
    session = await _create_session(db, student.id, last_activity_minutes_ago=59)

    with patch(LLM_PATCH, return_value=_StreamingProvider(["Seguimos."])):
        response = await client.post("/v1/chat/completions", json={
            "model": "tutoria",
            "messages": [{"role": "user", "content": "Sigamos"}],
            "stream": True,
        })

    assert response.status_code == 200
    sessions = await _sessions_of(db, student.id)
    assert [s.id for s in sessions] == [session.id]
    assert sessions[0].status == "active"
    assert sessions[0].ended_at is None
    assert len(sessions[0].message_history) == 4


@pytest.mark.asyncio
async def test_chat_completions_starts_new_session_after_inactivity(
    client, db, seeded_prompts
):
    from datetime import datetime

    student = await _create_student(db, "Ana", "ana@test.com")
    stale = await _create_session(db, student.id, last_activity_minutes_ago=61)
    last_activity = datetime.fromisoformat(stale.message_history[-1]["timestamp"])

    with patch(LLM_PATCH, return_value=_StreamingProvider(["Hola", " de", " nuevo."])):
        response = await client.post("/v1/chat/completions", json={
            "model": "tutoria",
            "messages": [{"role": "user", "content": "Hola otra vez"}],
            "stream": True,
        })

    assert response.status_code == 200
    sessions = {s.id: s for s in await _sessions_of(db, student.id)}
    assert len(sessions) == 2
    old = sessions[stale.id]
    assert old.status == "completed"
    assert old.ended_at == last_activity
    assert len(old.message_history) == 2  # history untouched

    (new,) = [s for s in sessions.values() if s.id != stale.id]
    assert new.status == "active"
    assert new.ended_at is None
    assert [m["content"] for m in new.message_history] == ["Hola otra vez", "Hola de nuevo."]


@pytest.mark.asyncio
async def test_chat_completions_closes_empty_stale_session_at_its_start(
    client, db, seeded_prompts
):
    student = await _create_student(db, "Ana", "ana@test.com")
    stale = await _create_session(
        db, student.id, last_activity_minutes_ago=None, started_minutes_ago=120
    )

    with patch(LLM_PATCH, return_value=_StreamingProvider(["Hola."])):
        await client.post("/v1/chat/completions", json={
            "model": "tutoria",
            "messages": [{"role": "user", "content": "Hola"}],
            "stream": True,
        })

    sessions = {s.id: s for s in await _sessions_of(db, student.id)}
    assert len(sessions) == 2
    assert sessions[stale.id].status == "completed"
    assert sessions[stale.id].ended_at == stale.started_at


@pytest.mark.asyncio
async def test_chat_completions_does_not_reuse_completed_session(client, db, seeded_prompts):
    student = await _create_student(db, "Ana", "ana@test.com")
    finished = await _create_session(db, student.id, last_activity_minutes_ago=5)
    await client.post(f"/api/sessions/{finished.id}/end")

    with patch(LLM_PATCH, return_value=_StreamingProvider(["Hola."])):
        await client.post("/v1/chat/completions", json={
            "model": "tutoria",
            "messages": [{"role": "user", "content": "Hola"}],
            "stream": True,
        })

    sessions = await _sessions_of(db, student.id)
    assert len(sessions) == 2
    assert len([s for s in sessions if s.status == "active"]) == 1


async def _wait_until(condition, timeout: float = 5.0):
    deadline = asyncio.get_running_loop().time() + timeout
    while not condition():
        assert asyncio.get_running_loop().time() < deadline, "condition not met in time"
        await asyncio.sleep(0.01)


async def _assert_first_turn_cancelled_by_second(db, student_id, first, second):
    """History: first turn interrupted with its partial reply, then the second, complete."""
    assert first.closed
    assert 0 < first.yielded < len(first.tokens)
    produced = first.yielded
    await asyncio.sleep(0.3)
    assert first.yielded == produced  # the cancelled generation stays stopped

    sessions = await _sessions_of(db, student_id)
    assert len(sessions) == 1
    history = sessions[0].message_history
    assert [(m["role"], m["content"]) for m in history] == [
        ("user", "Primera pregunta"),
        ("assistant", "".join(first.tokens[:produced])),
        ("user", "Segunda pregunta"),
        ("assistant", "".join(second.tokens)),
    ]
    assert history[1]["interrupted"] is True
    assert history[1]["prompt_key"]
    assert "interrupted" not in history[3]


@pytest.mark.asyncio
async def test_new_request_cancels_previous_generation_of_same_student(
    client, db, seeded_prompts
):
    student = await _create_student(db, "Ana", "ana@test.com")
    first = _StreamingProvider([f" palabra{i}" for i in range(50)], delay=0.1)
    second = _StreamingProvider(["Respuesta", " completa."])

    with patch(LLM_PATCH, side_effect=[first, second]), patch(
        GAMIFICATION_PATCH, new_callable=AsyncMock
    ) as gamification:
        first_request = asyncio.create_task(client.post("/v1/chat/completions", json={
            "model": "tutoria",
            "messages": [{"role": "user", "content": "Primera pregunta"}],
            "stream": True,
        }))
        await _wait_until(lambda: first.yielded >= 2)
        second_response = await client.post("/v1/chat/completions", json={
            "model": "tutoria",
            "messages": [{"role": "user", "content": "Segunda pregunta"}],
            "stream": True,
        })
        first_response = await first_request

    # The superseded stream ends cleanly with what it had generated.
    first_events = _sse_events(first_response.text)
    assert first_events[-1] == "[DONE]"
    assert first_events[-2]["choices"][0]["finish_reason"] == "stop"
    assert _streamed_content(first_events) == "".join(first.tokens[:first.yielded])

    second_events = _sse_events(second_response.text)
    assert _streamed_content(second_events) == "Respuesta completa."
    assert second_events[-1] == "[DONE]"

    await _assert_first_turn_cancelled_by_second(db, student.id, first, second)
    # Gamification only for the completed turn.
    gamification.award_xp.assert_awaited_once()
    gamification.update_streak.assert_awaited_once()
    gamification.check_and_award_badges.assert_awaited_once()


@pytest.mark.asyncio
async def test_new_request_cancels_previous_non_streamed_generation(
    client, db, seeded_prompts
):
    student = await _create_student(db, "Ana", "ana@test.com")
    first = _StreamingProvider([f" palabra{i}" for i in range(50)], delay=0.1)
    second = _StreamingProvider(["Respuesta", " completa."])

    with patch(LLM_PATCH, side_effect=[first, second]), patch(
        GAMIFICATION_PATCH, new_callable=AsyncMock
    ) as gamification:
        first_request = asyncio.create_task(client.post("/v1/chat/completions", json={
            "model": "tutoria",
            "messages": [{"role": "user", "content": "Primera pregunta"}],
        }))
        await _wait_until(lambda: first.yielded >= 2)
        second_response = await client.post("/v1/chat/completions", json={
            "model": "tutoria",
            "messages": [{"role": "user", "content": "Segunda pregunta"}],
        })
        first_response = await first_request

    assert first_response.status_code == 200
    assert first_response.json()["choices"][0]["message"]["content"] == "".join(
        first.tokens[:first.yielded]
    )
    assert second_response.json()["choices"][0]["message"]["content"] == "Respuesta completa."

    await _assert_first_turn_cancelled_by_second(db, student.id, first, second)
    gamification.award_xp.assert_awaited_once()


@pytest.mark.asyncio
async def test_requests_of_different_students_do_not_cancel_each_other(
    client, db, seeded_prompts
):
    ana = await _create_student(db, "Ana", "ana@test.com", external_user_id=10)
    luis = await _create_student(db, "Luis", "luis@test.com", external_user_id=11)
    tokens = [f" palabra{i}" for i in range(8)]
    providers = []

    def new_provider(*args, **kwargs):
        providers.append(_StreamingProvider(tokens, delay=0.05))
        return providers[-1]

    with patch(LLM_PATCH, side_effect=new_provider), patch(
        GAMIFICATION_PATCH, new_callable=AsyncMock
    ) as gamification:
        responses = await asyncio.gather(*(
            client.post("/v1/chat/completions", json={
                "model": "tutoria",
                "messages": [{"role": "user", "content": "Hola"}],
                "user": str(student.external_user_id),
                "stream": True,
            })
            for student in (ana, luis)
        ))

    assert len(providers) == 2
    assert all(p.yielded == len(tokens) for p in providers)
    for response in responses:
        assert _streamed_content(_sse_events(response.text)) == "".join(tokens)
    for student in (ana, luis):
        (session,) = await _sessions_of(db, student.id)
        assert [m["content"] for m in session.message_history] == ["Hola", "".join(tokens)]
        assert "interrupted" not in session.message_history[1]
    assert gamification.award_xp.await_count == 2


API_KEY = "test-provider-key"


@pytest.fixture
def api_key_required(monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "provider_api_key", API_KEY)


@pytest.mark.asyncio
@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("headers", [
    {},
    {"Authorization": "Bearer wrong-key"},
    {"Authorization": API_KEY},  # no Bearer scheme
    {"Authorization": f"Basic {API_KEY}"},
], ids=["missing", "wrong", "no-scheme", "basic"])
async def test_chat_completions_401_without_valid_api_key(
    client, db, api_key_required, openedx_user_lookup, stream, headers
):
    from sqlalchemy import func, select

    from app.models.session import Session
    from app.models.student import Student

    with patch(LLM_PATCH) as get_provider:
        response = await client.post("/v1/chat/completions", headers=headers, json={
            "model": "tutoria",
            "messages": [{"role": "user", "content": "Hola"}],
            "user": "1234",
            "stream": stream,
        })

    assert response.status_code == 401
    assert response.json() == {"error": {
        "message": "Invalid or missing API key.",
        "type": "invalid_request_error",
        "param": None,
        "code": "invalid_api_key",
    }}
    # Rejected before any student or session work.
    get_provider.assert_not_called()
    openedx_user_lookup.assert_not_awaited()
    assert await db.scalar(select(func.count()).select_from(Student)) == 0
    assert await db.scalar(select(func.count()).select_from(Session)) == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("stream", [False, True])
async def test_chat_completions_accepts_valid_api_key(
    client, db, seeded_prompts, api_key_required, stream
):
    with patch(LLM_PATCH, return_value=_StreamingProvider(["Hola."])):
        response = await client.post(
            "/v1/chat/completions",
            headers={"Authorization": f"Bearer {API_KEY}"},
            json={
                "model": "tutoria",
                "messages": [{"role": "user", "content": "Hola"}],
                "user": "1234",
                "stream": stream,
            },
        )

    assert response.status_code == 200
    if stream:
        assert _streamed_content(_sse_events(response.text)) == "Hola."
    else:
        assert response.json()["choices"][0]["message"]["content"] == "Hola."
    (student,) = await _students(db)
    assert student.external_user_id == 1234


@pytest.mark.asyncio
async def test_chat_completions_requires_no_api_key_when_unset(client, db, seeded_prompts):
    await _create_student(db, "Ana", "ana@test.com")

    with patch(LLM_PATCH, return_value=_mock_llm_provider("Hola.")):
        response = await client.post("/v1/chat/completions", json={
            "model": "tutoria",
            "messages": [{"role": "user", "content": "Hola"}],
        })

    assert response.status_code == 200


@pytest.mark.asyncio
async def test_api_key_is_not_required_on_api_chat(client, db, seeded_prompts, api_key_required):
    student = await _create_student(db, "Ana", "ana@test.com")

    with patch(LLM_PATCH, return_value=_mock_llm_provider("Hola.")):
        response = await client.post("/api/chat", json={
            "student_id": student.id, "message": "Hola",
        })

    assert response.status_code == 200


async def _post_as(client, headers: dict | None = None, **body):
    with patch(LLM_PATCH, return_value=_mock_llm_provider("Hola.")):
        return await client.post("/v1/chat/completions", headers=headers or {}, json={
            "model": "tutoria",
            "messages": [{"role": "user", "content": "Hola"}],
            **body,
        })


@pytest.mark.asyncio
@pytest.mark.parametrize("header_name", ["X-TutorIA-User-Id", "x-tutoria-user-id"])
async def test_chat_completions_header_user_id_wins_over_body(
    client, db, seeded_prompts, header_name
):
    response = await _post_as(client, {header_name: "555"}, user="1234")

    assert response.status_code == 200
    (student,) = await _students(db)
    assert student.external_user_id == 555


@pytest.mark.asyncio
@pytest.mark.parametrize("header_value", ["abc", "0", "-7", ""])
async def test_chat_completions_unusable_header_falls_back_to_body(
    client, db, seeded_prompts, header_value
):
    response = await _post_as(client, {"X-TutorIA-User-Id": header_value}, user="1234")

    assert response.status_code == 200
    (student,) = await _students(db)
    assert student.external_user_id == 1234


@pytest.mark.asyncio
async def test_chat_completions_accepts_numeric_body_user(client, db, seeded_prompts):
    response = await _post_as(client, user=1234)

    assert response.status_code == 200
    (student,) = await _students(db)
    assert student.external_user_id == 1234


@pytest.mark.asyncio
@pytest.mark.parametrize("user", [0, -3, "0", "-3"])
async def test_chat_completions_non_positive_body_user_falls_back_to_default(
    client, db, seeded_prompts, user
):
    default = await _create_student(db, "Default", "default@test.com")

    response = await _post_as(client, user=user)

    assert response.status_code == 200
    assert [s.id for s in await _students(db)] == [default.id]
    assert len(await _sessions_of(db, default.id)) == 1


@pytest.mark.asyncio
async def test_chat_completions_stream_uses_header_user_id(client, db, seeded_prompts):
    with patch(LLM_PATCH, return_value=_StreamingProvider(["Hola."])):
        response = await client.post(
            "/v1/chat/completions",
            headers={"X-TutorIA-User-Id": "555"},
            json={
                "model": "tutoria",
                "messages": [{"role": "user", "content": "Hola"}],
                "stream": True,
            },
        )

    assert _streamed_content(_sse_events(response.text)) == "Hola."
    (student,) = await _students(db)
    assert student.external_user_id == 555


@pytest.mark.asyncio
@pytest.mark.parametrize("user", [True, 12.0, 12.5])
async def test_chat_completions_rejects_non_integer_numeric_body_user(client, db, user):
    response = await _post_as(client, user=user)

    assert response.status_code == 422
    assert await _students(db) == []


# --- Course of the request ---------------------------------------------------


def _course_message(course_id: str, course_name: str, section_name: str, text: str = "") -> dict:
    """System message openedx-tutoria-plugin sends on every turn."""
    import json

    content = json.dumps({
        "unit_id": course_id.replace("course-v1:", "block-v1:") + "+type@vertical+block@u1",
        "display_name": "Unidad abierta",
        "blocks": [{"type": "html", "title": "Lectura", "text": text}],
        "tutoria_course": {
            "course_id": course_id, "course_name": course_name, "section_name": section_name,
        },
    }, ensure_ascii=False)
    return {"role": "system", "content": content}


BIOLOGY = _course_message(
    "course-v1:UTP+BIO101+2026_1", "Biología celular", "Unidad 1: La célula",
    "La mitocondria produce ATP.",
)
HISTORY_COURSE = _course_message(
    "course-v1:UTP+HIS200+2026_1", "Historia de Colombia", "Unidad 3: La Independencia"
)


async def _ask(client, message: str, *system_messages: dict, stream: bool = True):
    """Send one chat turn; returns the system prompt the LLM got."""
    seen = []
    provider = _StreamingProvider(["Claro."])
    stream_reply = provider.stream

    def stream_and_record(messages, system_prompt, **kwargs):
        seen.append(system_prompt)
        return stream_reply(messages, system_prompt, **kwargs)

    provider.stream = stream_and_record
    with patch(LLM_PATCH, return_value=provider):
        response = await client.post("/v1/chat/completions", json={
            "model": "tutoria",
            "messages": [*system_messages, {"role": "user", "content": message}],
            "stream": stream,
        })
    assert response.status_code == 200
    assert "Claro." in response.text
    (system_prompt,) = seen
    return system_prompt


@pytest.mark.asyncio
@pytest.mark.parametrize("stream", [True, False])
async def test_course_reaches_the_system_prompt_on_every_turn(
    client, db, seeded_prompts, stream
):
    student = await _create_student(db, "Ana", "ana@test.com")
    framework_prompt = {"role": "system", "content": "You are a helpful assistant."}

    for message in ("Hola", "¿Qué es una célula?"):
        prompt = await _ask(client, message, framework_prompt, BIOLOGY, stream=stream)
        assert "Módulo: Unidad 1: La célula." in prompt
        base, course = prompt.split("CURSO ACTUAL")
        assert base.startswith("Eres TutorIA")
        assert "- Curso: Biología celular" in course
        assert "- Sección: Unidad 1: La célula" in course
        assert "- Unidad: Unidad abierta" in course
        assert "La mitocondria produce ATP." in course
        assert "sobre la materia de este curso" in course
        assert "You are a helpful assistant." not in prompt

    (session,) = await _sessions_of(db, student.id)
    assert session.external_course_id == "course-v1:UTP+BIO101+2026_1"
    # Only the conversation is saved.
    assert [m["role"] for m in session.message_history] == ["user", "assistant"] * 2


@pytest.mark.asyncio
async def test_each_course_keeps_its_own_session(client, db, seeded_prompts):
    student = await _create_student(db, "Ana", "ana@test.com")

    await _ask(client, "Hola biología", BIOLOGY)
    await _ask(client, "Hola historia", HISTORY_COURSE)
    prompt = await _ask(client, "Sigo con biología", BIOLOGY)
    assert "Historia de Colombia" not in prompt

    sessions = {s.external_course_id: s for s in await _sessions_of(db, student.id)}
    assert len(sessions) == 2
    assert {s.status for s in sessions.values()} == {"active"}
    said = {
        course_id: [m["content"] for m in s.message_history if m["role"] == "user"]
        for course_id, s in sessions.items()
    }
    assert said == {
        "course-v1:UTP+BIO101+2026_1": ["Hola biología", "Sigo con biología"],
        "course-v1:UTP+HIS200+2026_1": ["Hola historia"],
    }


@pytest.mark.asyncio
async def test_request_without_course_continues_the_latest_session(client, db, seeded_prompts):
    student = await _create_student(db, "Ana", "ana@test.com")

    await _ask(client, "Hola biología", BIOLOGY)
    await _ask(client, "Hola historia", HISTORY_COURSE)
    prompt = await _ask(client, "Sigamos", {"role": "system", "content": "{'roto': "})
    assert "CURSO ACTUAL" not in prompt

    sessions = {s.external_course_id: s for s in await _sessions_of(db, student.id)}
    assert len(sessions) == 2
    assert sessions["course-v1:UTP+HIS200+2026_1"].message_history[-2]["content"] == "Sigamos"


@pytest.mark.asyncio
async def test_a_course_does_not_take_over_a_session_without_one(client, db, seeded_prompts):
    student = await _create_student(db, "Ana", "ana@test.com")
    old = await _create_session(db, student.id, last_activity_minutes_ago=5)

    await _ask(client, "Hola biología", BIOLOGY)

    sessions = {s.id: s for s in await _sessions_of(db, student.id)}
    assert len(sessions) == 2
    assert sessions[old.id].external_course_id is None
    assert len(sessions[old.id].message_history) == 2

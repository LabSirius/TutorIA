from unittest.mock import AsyncMock, MagicMock, patch

import pytest


def _mock_llm_provider(reply: str):
    """A stand-in LLM provider whose generate() returns a fixed reply."""
    provider = MagicMock()
    provider.generate = AsyncMock(return_value=reply)
    return provider


@pytest.mark.asyncio
async def test_chat_creates_session_and_returns_response(client, db, seeded_prompts):
    from app.models.student import Student

    student = Student(name="Ana", email="ana@test.com")
    db.add(student)
    await db.commit()
    await db.refresh(student)

    mock_reply = "Hola Ana, bienvenida a TutorIA."

    with patch(
        "app.services.chat_service.llm_service.get_provider",
        return_value=_mock_llm_provider(mock_reply),
    ):
        response = await client.post("/api/chat", json={
            "student_id": student.id,
            "message": "Hola, quiero aprender Python",
        })

    assert response.status_code == 200
    data = response.json()
    assert data["response"] == mock_reply
    assert "session_id" in data
    # Without a course there is no question bank, and the LLM does not improvise one.
    assert data["prompt_type_used"] == "basic_explanation"


@pytest.mark.asyncio
async def test_chat_returns_404_for_missing_student(client):
    response = await client.post("/api/chat", json={
        "student_id": 999,
        "message": "Hola",
    })
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_chat_continues_existing_session(client, db, seeded_prompts):
    from app.models.session import Session
    from app.models.student import Student

    student = Student(name="Carlos", email="carlos@test.com")
    db.add(student)
    await db.commit()
    await db.refresh(student)

    session = Session(
        student_id=student.id,
        message_history=[
            {"role": "user", "content": "Hola", "timestamp": "2026-01-01T00:00:00Z"},
            {"role": "assistant", "content": "Hola Carlos", "timestamp": "2026-01-01T00:00:01Z"},
        ],
    )
    db.add(session)
    await db.commit()
    await db.refresh(session)

    with patch(
        "app.services.chat_service.llm_service.get_provider",
        return_value=_mock_llm_provider("Las variables son como cajas."),
    ):
        response = await client.post("/api/chat", json={
            "student_id": student.id,
            "message": "Qué es una variable?",
            "session_id": session.id,
        })

    assert response.status_code == 200
    data = response.json()
    assert data["session_id"] == session.id
    assert data["prompt_type_used"] != "diagnostic"


@pytest.mark.asyncio
async def test_chat_persists_all_turns_on_continued_session(client, db, seeded_prompts):
    from app.models.session import Session
    from app.models.student import Student

    student = Student(name="Lucia", email="lucia@test.com")
    db.add(student)
    await db.commit()
    await db.refresh(student)

    with patch(
        "app.services.chat_service.llm_service.get_provider",
        return_value=_mock_llm_provider("Respuesta del tutor."),
    ):
        first = await client.post("/api/chat", json={
            "student_id": student.id,
            "message": "Hola, quiero aprender Python",
        })
        session_id = first.json()["session_id"]
        second = await client.post("/api/chat", json={
            "student_id": student.id,
            "message": "Qué es una variable?",
            "session_id": session_id,
        })

    assert first.status_code == 200
    assert second.status_code == 200
    assert second.json()["session_id"] == session_id

    session = await db.get(Session, session_id)
    await db.refresh(session)
    assert len(session.message_history) == 4
    assert [m["role"] for m in session.message_history] == [
        "user", "assistant", "user", "assistant",
    ]


async def _stale_session(db, minutes_ago: int = 600):
    """A student with a session whose last message is long past the inactivity limit."""
    from datetime import datetime, timedelta, timezone

    from app.models.session import Session
    from app.models.student import Student

    student = Student(name="Ana", email="ana@test.com")
    db.add(student)
    await db.commit()
    last = (datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)).isoformat()
    session = Session(
        student_id=student.id,
        message_history=[
            {"role": "user", "content": "Hola", "timestamp": last, "prompt_key": None},
            {"role": "assistant", "content": "Hola.", "timestamp": last,
             "prompt_key": "diagnostic"},
        ],
    )
    db.add(session)
    await db.commit()
    await db.refresh(session)
    return student, session


async def _reload(db, session_id: int):
    from app.models.session import Session

    return await db.get(Session, session_id, populate_existing=True)


@pytest.mark.asyncio
async def test_chat_honors_explicit_session_id_past_inactivity_limit(client, db, seeded_prompts):
    student, session = await _stale_session(db)

    with patch(
        "app.services.chat_service.llm_service.get_provider",
        return_value=_mock_llm_provider("Seguimos."),
    ):
        response = await client.post("/api/chat", json={
            "student_id": student.id,
            "message": "Sigamos",
            "session_id": session.id,
        })

    assert response.status_code == 200
    assert response.json()["session_id"] == session.id
    reloaded = await _reload(db, session.id)
    assert reloaded.status == "active"
    assert reloaded.ended_at is None
    assert len(reloaded.message_history) == 4


@pytest.mark.asyncio
async def test_mcp_tool_honors_explicit_session_id_past_inactivity_limit(db, seeded_prompts):
    from app.mcp_server.server import chat_with_tutor

    student, session = await _stale_session(db)

    with patch(
        "app.services.chat_service.llm_service.get_provider",
        return_value=_mock_llm_provider("Seguimos."),
    ):
        result = await chat_with_tutor(student.id, "Sigamos", session.id)

    assert result == {"assistant_message": "Seguimos.", "session_id": session.id}
    reloaded = await _reload(db, session.id)
    assert reloaded.status == "active"
    assert reloaded.ended_at is None
    assert len(reloaded.message_history) == 4


@pytest.mark.asyncio
async def test_chat_sends_base_prompt_strategy_and_unit_data(client, db, seeded_prompts):
    from app.models.module import Module, Subject
    from app.models.session import Session
    from app.models.student import Student

    student = Student(name="Rosa", email="rosa@test.com")
    subject = Subject(name="Programación I")
    db.add_all([student, subject])
    await db.flush()
    module = Module(subject_id=subject.id, name="Unidad 4 — Funciones")
    db.add(module)
    await db.flush()
    session = Session(student_id=student.id, module_id=module.id, message_history=[])
    db.add(session)
    await db.commit()

    provider = _mock_llm_provider("¿Qué hace return? A) ... B) ... C) ... D) No lo sé")
    with (
        patch("app.services.chat_service.llm_service.get_provider", return_value=provider),
        patch("app.services.chat_service.rag_service.search_context", AsyncMock(return_value=[])),
    ):
        await client.post("/api/chat", json={
            "student_id": student.id, "message": "Hola", "session_id": session.id,
        })
        messages, system_prompt = provider.generate.call_args.args
        second = await client.post("/api/chat", json={
            "student_id": student.id, "message": "A", "session_id": session.id,
        })
        second_messages = provider.generate.call_args.args[0]

    assert "Rosa" in system_prompt and "NIVEL BÁSICO" in system_prompt
    assert "NIVEL AVANZADO" not in system_prompt
    assert "Módulo: Unidad 4 — Funciones" in system_prompt
    assert "Parte de una analogía" in messages[-1]["content"]
    assert "{{" not in system_prompt + messages[-1]["content"]
    assert second.json()["prompt_type_used"] == "error_feedback"
    # Only the student's words are kept in the history, not the instructions.
    assert second_messages[0] == {"role": "user", "content": "Hola"}


@pytest.mark.asyncio
async def test_crisis_gets_the_fixed_reply_without_the_llm(client, db, seeded_prompts):
    from app.models.student import Student
    from app.services import chat_service

    student = Student(name="Leo", email="leo@test.com")
    db.add(student)
    await db.commit()

    provider = _mock_llm_provider("no debe usarse")
    with patch("app.services.chat_service.llm_service.get_provider", return_value=provider):
        response = await client.post("/api/chat", json={
            "student_id": student.id, "message": "Me quiero morir",
        })
        streamed = [
            part async for part in chat_service.stream_chat_turn(db, student.id, "Me quiero morir")
        ]

    assert response.json()["response"] == chat_service.CRISIS_REPLY
    assert response.json()["prompt_type_used"] == "risk_alert"
    assert streamed == [chat_service.CRISIS_REPLY]
    provider.generate.assert_not_called()

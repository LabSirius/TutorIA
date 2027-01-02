"""Chat turn orchestration, shared by every transport (REST router, MCP server).

This is the single place where a tutoring turn is processed: prompt selection,
RAG context, LLM generation, history persistence and gamification. Transports
only translate their input/output and map the domain exceptions below.
"""
import asyncio
import logging
from collections.abc import AsyncIterator
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone

import anyio
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import flag_modified

from app.config import settings
from app.gateways.openedx_gateway.mysql_client import (
    OpenEdxMySQLClient,
    OpenEdxMySQLUnavailableError,
)
from app.models.module import Module
from app.models.session import Session
from app.models.student import Student
from app.services import (
    diagnostic_run,
    gamification_service,
    llm_service,
    prompt_manager,
    rag_service,
)
from app.services.course_context import CourseContext, course_prompt
from app.services.diagnostic_units import find_unit
from app.services.llm_priority import llm_priority
from app.services.router_service import request_router
from app.services.student_signals import detect_signals

logger = logging.getLogger(__name__)


class StudentNotFound(Exception):
    """The requested student does not exist."""


class SessionNotFound(Exception):
    """The requested session does not exist or belongs to another student."""


# Sent as is, without the LLM, when the message shows a crisis signal (Marco V2,
# section 9, É·5). In tests with llama3.2 the model blamed the course and never
# referred the student to anyone; this must not depend on a small model.
# PENDING: Dra. Grajales approves the text and UTP confirms the contact details.
CRISIS_REPLY = (
    "Me preocupa lo que me cuentas y me alegra que lo hayas dicho. Soy una "
    "inteligencia artificial y no puedo darte la ayuda que mereces en este "
    "momento, pero hay personas que sí pueden.\n\n"
    "Si estás en peligro ahora, llama al 123. Si puedes, busca también a alguien "
    "de confianza para que te acompañe. Los servicios de bienestar universitario "
    "de la UTP pueden orientarte.\n\n"
    "El curso puede esperar. ¿Hay alguien cerca con quien puedas estar ahora?"
)

# How the turn's strategy is sent to the model along with the student's message.
_TURN_TEMPLATE = (
    "[Instrucciones internas para tu próxima respuesta. No las menciones.]\n"
    "{instructions}\n\n"
    "[Mensaje del estudiante]\n"
    "{message}"
)


def _module_context(module: Module | None, course: CourseContext | None) -> dict[str, str]:
    """Prompt variables about the module, from the guide's data for its unit.

    In an Open edX course the module is the section being viewed. The guide's unit
    can be a section, a subsection or a unit there; a course the guide does not
    cover gets no typical errors rather than made-up ones.
    """
    names = [module.name] if module else []
    if course:
        names = [course.section_name, course.subsection_name, course.unit_name, *names]
    unit = next((found for name in names if name and (found := find_unit(name))), {})
    module_name = (course.section_name if course else None) or (module.name if module else None)
    return {
        "nombre_modulo": module_name or "el tema que mencione el estudiante",
        "prerrequisitos_concepto": unit.get("prerrequisitos_concepto", "(sin registrar)"),
        "errores_tipicos_concepto": unit.get("errores_tipicos_concepto", "(sin registrar)"),
        "objetivos_aprendizaje_modulo": unit.get(
            "objetivos_aprendizaje_modulo", "(sin registrar)"
        ),
    }


@dataclass
class ChatTurnResult:
    response: str
    session_id: int
    prompt_type_used: str


# Open edX's MySQL, read to name students the first time they arrive. The
# connection pool is created lazily, on the first lookup.
openedx_users = OpenEdxMySQLClient()


async def _find_student_by_external_id(db: AsyncSession, external_user_id: int) -> Student | None:
    return await db.scalar(select(Student).where(Student.external_user_id == external_user_id))


async def resolve_student_for_openedx(db: AsyncSession, external_user_id: int) -> Student:
    """Student for Open edX user `external_user_id` (auth_user.id), created on first sight.

    A new student takes its name and email from Open edX's auth_user. If that
    email already belongs to a student without an Open edX id (e.g. created by
    the enrollment sync), that student is linked instead of duplicated. If Open
    edX's MySQL is unavailable, the student gets a provisional name and email.
    """
    student = await _find_student_by_external_id(db, external_user_id)
    if student is not None:
        return student

    user = None
    try:
        user = await openedx_users.get_user_by_id(external_user_id)
        if user is None:
            logger.warning("Open edX user %s not found in auth_user", external_user_id)
    except OpenEdxMySQLUnavailableError as exc:
        logger.warning(
            "Cannot read Open edX user %s (%s); creating the student with a provisional name",
            external_user_id,
            exc,
        )

    name = (user or {}).get("name") or f"Estudiante {external_user_id}"
    email = (user or {}).get("email") or f"openedx-user-{external_user_id}@tutoria.invalid"

    student = await db.scalar(select(Student).where(Student.email == email))
    if student is not None and student.external_user_id is None:
        student.external_user_id = external_user_id
    else:
        if student is not None:
            # The email belongs to another Open edX user's student; keep both apart.
            email = f"openedx-user-{external_user_id}@tutoria.invalid"
        student = Student(name=name, email=email, external_user_id=external_user_id)
        db.add(student)

    try:
        await db.commit()
    except IntegrityError:
        # A concurrent request created this user's student first.
        await db.rollback()
        student = await _find_student_by_external_id(db, external_user_id)
        if student is None:
            raise
        return student

    await db.refresh(student)
    logger.info("Open edX user %s is now student %s", external_user_id, student.id)
    return student


def _last_activity(session: Session) -> datetime:
    """Timestamp of the session's last message, or its start if it has none."""
    if session.message_history:
        last = datetime.fromisoformat(session.message_history[-1]["timestamp"])
        # Entries are written in UTC; tolerate naive timestamps all the same.
        return last if last.tzinfo else last.replace(tzinfo=timezone.utc)
    return session.started_at


async def resolve_active_session(
    db: AsyncSession, student_id: int, external_course_id: str | None = None
) -> int | None:
    """Session to continue for a transport that does not track sessions itself.

    Each Open edX course keeps its own session: with `external_course_id` only the
    sessions of that course count. Without it, the latest of any course does.

    Reuses the student's most recent active session while its last activity is
    within SESSION_INACTIVITY_MINUTES. Otherwise that session is closed (status
    "completed", ended_at at its last activity) and None is returned, so the
    turn starts a new session. Transports that receive an explicit session_id
    (/api/chat, the MCP tool) do not use this.
    """
    query = select(Session).where(Session.student_id == student_id, Session.status == "active")
    if external_course_id is not None:
        query = query.where(Session.external_course_id == external_course_id)
    session = await db.scalar(
        query.order_by(Session.started_at.desc(), Session.id.desc()).limit(1)
    )
    if session is None:
        return None

    last_activity = _last_activity(session)
    limit = timedelta(minutes=settings.session_inactivity_minutes)
    if datetime.now(timezone.utc) - last_activity <= limit:
        return session.id

    session.status = "completed"
    session.ended_at = last_activity
    # Committed now: the session is over whatever happens to the new turn.
    await db.commit()
    logger.info(
        "Closed session %s of student %s after inactivity (last activity %s)",
        session.id,
        student_id,
        last_activity.isoformat(),
    )
    return None


@dataclass
class PreparedChatTurn:
    """Everything needed to generate a reply and then persist the turn."""

    student: Student
    session: Session
    prompt_type: str
    system_prompt: str
    llm_messages: list[dict]
    provider_name: str
    user_entry: dict
    # The whole reply, when the LLM does not take part in the turn.
    fixed_reply: str | None = None
    # Text the system adds before and after the LLM's.
    prefix: str = ""
    suffix: str = ""
    # Diagnostic question shown in the reply, saved with it.
    diagnostic: dict | None = None


async def prepare_chat_turn(
    db: AsyncSession,
    student_id: int,
    message: str,
    session_id: int | None = None,
    course: CourseContext | None = None,
) -> PreparedChatTurn:
    """Validate student/session, pick the strategy and build the LLM input.

    `course` is the Open edX course the student is in, when the transport knows it.
    Nothing is persisted here except a new (flushed, uncommitted) session.
    """
    student = await db.get(Student, student_id)
    if not student:
        raise StudentNotFound(student_id)

    if session_id:
        session = await db.get(Session, session_id)
        if not session or session.student_id != student.id:
            raise SessionNotFound(session_id)
    else:
        session = Session(
            student_id=student.id,
            external_course_id=course.course_id if course else None,
            message_history=[],
        )
        db.add(session)
        await db.flush()

    history = session.message_history or []

    # prompt_key is null on student turns: the pedagogical strategy applies to
    # the agent's reply, not to what the student wrote (RF-18 traceability).
    user_entry = {
        "role": "user",
        "content": message,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "prompt_key": None,
    }

    previous = next((m for m in reversed(history) if m["role"] == "assistant"), {})
    signals = detect_signals(message, previous.get("content"))
    # Choose the LLM provider (always "ollama" today; RF-23 will route complex
    # queries to Claude in a future phase).
    provider_name = await request_router.choose_provider(message, {"student_name": student.name})
    logger.info("Provider selected: %s", provider_name)

    step = await diagnostic_run.next_step(db, student.id, course, history, message, signals)
    if signals.expressed_crisis or not step.use_llm:
        return PreparedChatTurn(
            student=student,
            session=session,
            prompt_type="risk_alert" if signals.expressed_crisis else "diagnostic",
            system_prompt="",
            llm_messages=[],
            provider_name=provider_name,
            user_entry=user_entry,
            fixed_reply=CRISIS_REPLY if signals.expressed_crisis else step.suffix,
            diagnostic=step.question,
        )

    # The level found by a diagnostic counts only in its course.
    level = student.global_level
    if course:
        level = await diagnostic_run.course_level(db, student.id, course.course_id) or level
    # The answer to the last diagnostic question is not one to an exercise, nor a request.
    prompt_type = prompt_manager.select_prompt_type(
        student_level=level,
        previous_prompt_type="diagnostic" if previous.get("diagnostic") else previous.get("prompt_key"),
        **({} if step.completed else asdict(signals)),
    )

    module = await db.get(Module, session.module_id) if session.module_id else None
    student_context = {"student_name": student.name, **_module_context(module, course)}
    # The identity and permanent rules are the same on every turn; the strategy
    # changes from turn to turn.
    system_prompt, turn_instructions = [
        prompt_manager.select_level(
            await prompt_manager.get_prompt(key, student_context), level
        )
        for key in ("system_base", prompt_type)
    ]
    if step.instructions:
        turn_instructions += "\n\n" + step.instructions
    if course:
        # In the system prompt because it only changes when the student opens
        # another unit, so Ollama can reuse it from one turn to the next.
        system_prompt += "\n\n" + course_prompt(course)

    # Retrieve curricular context (RAG) only when the session is scoped to a
    # module — semantic search is module-scoped by design.
    if session.module_id is not None:
        chunks = await rag_service.search_context(
            message, module_id=session.module_id
        )
        if chunks:
            turn_instructions += "\n\n---\nMaterial de referencia:\n" + "\n---\n".join(
                chunk.chunk_text for chunk in chunks
            )

    # The full session history goes to the LLM, never truncated.
    llm_messages = [
        {"role": msg["role"], "content": msg["content"]}
        for msg in history
    ]
    # The strategy and the retrieved material travel next to the student's message,
    # not in the system prompt: a small model follows recent instructions better,
    # and an unchanged beginning lets Ollama reuse what it already processed
    # instead of rereading the whole session. Only the student's words are saved.
    llm_messages.append(
        {
            "role": "user",
            "content": _TURN_TEMPLATE.format(
                instructions=turn_instructions, message=message
            ),
        }
    )

    return PreparedChatTurn(
        student=student,
        session=session,
        prompt_type=prompt_type,
        system_prompt=system_prompt,
        llm_messages=llm_messages,
        provider_name=provider_name,
        user_entry=user_entry,
        prefix=step.prefix,
        suffix=step.suffix,
        diagnostic=step.question,
    )


async def finalize_chat_turn(
    db: AsyncSession,
    turn: PreparedChatTurn,
    reply: str,
    interrupted: bool = False,
) -> ChatTurnResult:
    """Persist the user message and the reply, then update gamification.

    An interrupted turn (the client left mid-generation) keeps its partial reply,
    marked with "interrupted": true, and earns no gamification.
    """
    student = turn.student
    session = turn.session
    prompt_type = turn.prompt_type

    # Record which pedagogical strategy produced this reply, so the teacher
    # panel can trace the agent's decisions turn by turn (RF-18).
    assistant_entry = {
        "role": "assistant",
        "content": reply,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "prompt_key": prompt_type,
    }
    if interrupted:
        # The question comes last, so the student did not get to see it.
        assistant_entry["interrupted"] = True
    elif turn.diagnostic:
        assistant_entry["diagnostic"] = turn.diagnostic

    history = session.message_history or []
    history.append(turn.user_entry)
    history.append(assistant_entry)
    session.message_history = history
    # history is the same list object loaded from the JSON column and was
    # mutated in place, so SQLAlchemy cannot detect the change on its own.
    flag_modified(session, "message_history")

    await db.commit()
    await db.refresh(session)

    # Gamification is best-effort and must never break the tutoring response:
    # the student's education comes before their game state (RF-16, RF-24).
    if not interrupted:
        try:
            await gamification_service.award_xp(
                student.id, settings.gamification_xp_per_message, reason="chat_message"
            )
            # Streak first, so a streak milestone can be picked up by the badge
            # check in the same turn.
            await gamification_service.update_streak(student.id)
            await gamification_service.check_and_award_badges(student.id)
        except Exception:
            logger.exception(
                "Gamification update failed for student %s; returning chat response anyway",
                student.id,
            )

    return ChatTurnResult(
        response=reply,
        session_id=session.id,
        prompt_type_used=prompt_type,
    )


async def process_chat_turn(
    db: AsyncSession,
    student_id: int,
    message: str,
    session_id: int | None = None,
    course: CourseContext | None = None,
) -> ChatTurnResult:
    turn = await prepare_chat_turn(db, student_id, message, session_id, course)
    if turn.fixed_reply:
        return await finalize_chat_turn(db, turn, turn.fixed_reply)
    provider = llm_service.get_provider(turn.provider_name)
    async with llm_priority.student_reply():
        reply = await provider.generate(
            turn.llm_messages, turn.system_prompt, temperature=settings.llm_temperature
        )
    if turn.suffix:
        closing = diagnostic_run.ClosingQuestionFilter()
        reply = (closing.feed(reply) + closing.close()).rstrip()
    return await finalize_chat_turn(db, turn, turn.prefix + reply + turn.suffix)


async def stream_chat_turn(
    db: AsyncSession,
    student_id: int,
    message: str,
    session_id: int | None = None,
    course: CourseContext | None = None,
) -> AsyncIterator[str]:
    """Same turn as process_chat_turn, yielding the reply as LLM text deltas.

    The turn is persisted once, after generation, with the full reply. If the
    consumer stops early (client disconnected), the LLM stream is closed and
    the partial reply is persisted as interrupted.
    """
    turn = await prepare_chat_turn(db, student_id, message, session_id, course)
    if turn.fixed_reply:
        # Saved before sending: the teacher must see it even if the student leaves.
        await finalize_chat_turn(db, turn, turn.fixed_reply)
        yield turn.fixed_reply
        return
    provider = llm_service.get_provider(turn.provider_name)
    tokens = provider.stream(
        turn.llm_messages, turn.system_prompt, temperature=settings.llm_temperature
    )
    parts: list[str] = []
    closing = diagnostic_run.ClosingQuestionFilter() if turn.suffix else None
    try:
        if turn.prefix:
            parts.append(turn.prefix)
            yield turn.prefix
        async with llm_priority.student_reply():
            async for delta in tokens:
                text = closing.feed(delta) if closing else delta
                if text:
                    parts.append(text)
                    yield text
        if closing and (text := closing.close()):
            parts.append(text)
            yield text
        if turn.suffix:
            parts.append(turn.suffix)
            yield turn.suffix
    except (GeneratorExit, asyncio.CancelledError):
        # Shielded: under anyio cancellation every await would be cancelled again.
        with anyio.CancelScope(shield=True):
            await tokens.aclose()
            await finalize_chat_turn(db, turn, "".join(parts), interrupted=True)
        raise

    await finalize_chat_turn(db, turn, "".join(parts))

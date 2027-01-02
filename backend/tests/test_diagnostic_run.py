import asyncio
import json
from unittest.mock import patch

import pytest
from sqlalchemy import select

from app.models.diagnostic import CourseDiagnostic, DiagnosticBank
from app.models.session import Session
from app.models.student import Student
from app.services import chat_service, diagnostic_run
from app.services.diagnostic_bank import bank_scope, content_hash, request_bank
from app.services.diagnostic_run import LEVEL_BY_CORRECT_ANSWERS, ClosingQuestionFilter, parse_answer
from app.services.course_context import CourseContext

LESSON = "La mitocondria produce ATP mediante la respiración celular. " * 10
SECTION = "Unidad 1: La célula"


def _course(course="BIO101", section=SECTION, unit="u1"):
    return CourseContext(
        course_id=f"course-v1:UTP+{course}+2026", course_name="Biología", section_name=section,
        unit_id=f"block-v1:UTP+{course}+2026+type@vertical+block@{unit}", lesson_text=LESSON,
    )


class Tutor:
    """LLM stand-in that records what it was asked."""

    def __init__(self, reply="Te explico."):
        self.reply = reply
        self.seen = []

    async def stream(self, messages, system_prompt, **kwargs):
        self.seen.append((messages, system_prompt))
        for word in self.reply.split(" "):
            yield word + " "


@pytest.fixture
async def chat(db, seeded_prompts):
    """Sends turns as one student and keeps each course's session."""
    student = Student(name="Ana", email="ana@test.com")
    db.add(student)
    await db.commit()
    tutor = Tutor()

    async def send(message, course=_course()):
        session_id = await chat_service.resolve_active_session(
            db, student.id, course.course_id if course else None
        )
        with patch("app.services.llm_service.get_provider", return_value=tutor):
            parts = chat_service.stream_chat_turn(db, student.id, message, session_id, course)
            return "".join([part async for part in parts])

    send.tutor, send.student = tutor, student
    return send


async def _bank(db, course=None, questions=4):
    course = course or _course()
    bank = DiagnosticBank(
        external_course_id=course.course_id, unit_id=course.unit_id, status="ready",
        content_hash=content_hash(course.lesson_text), names={}, content=course.lesson_text,
        questions=[
            {"bloom": "remember", "question": f"Pregunta {n}", "correct": f"bien {n}",
             "error": f"mal {n}", "distractor": f"otra {n}", "typical_error": f"idea falsa {n}",
             "correction": f"idea cierta {n}"}
            for n in range(1, questions + 1)
        ],
    )
    db.add(bank)
    await db.commit()
    return bank


async def _last_turn(db, student):
    session = await db.scalar(
        select(Session).where(Session.student_id == student.id).order_by(Session.id.desc()).limit(1)
        .execution_options(populate_existing=True)
    )
    return session.message_history[-1]


async def _letter(db, student, kind):
    options = (await _last_turn(db, student))["diagnostic"]["options"]
    return next(letter for letter, option in options.items() if option["kind"] == kind)


async def _diagnostics(db):
    query = select(CourseDiagnostic).order_by(CourseDiagnostic.id)
    return (await db.scalars(query.execution_options(populate_existing=True))).all()


# --- Answers -----------------------------------------------------------------

OPTIONS = {
    "A": {"kind": "correct", "text": "{1, 2} ⊆ A"},
    "B": {"kind": "error", "text": "La célula, sin núcleo"},
    "C": {"kind": "distractor", "text": "No tiene elementos"},
    "D": {"kind": "unknown", "text": diagnostic_run.DONT_KNOW_OPTION},
}


@pytest.mark.parametrize("message,letter", [
    ("b", "B"), ("B)", "B"), ("(b)", "B"), ("la b", "B"), ("La B.", "B"), ("b?", "B"),
    ("creo que es la b", "B"), ("la respuesta es la C", "C"), ("opción a", "A"), ("A", "A"),
    ("b, profe", "B"), ("B) La célula, sin núcleo", "B"), ("la b porque no tiene núcleo", "B"),
    ("c, porque está vacío", "C"), ("a) {1, 2} ⊆ A", "A"),
    ("{1, 2} ⊆ A", "A"), ("la celula sin nucleo", "B"), ("creo que no tiene elementos", "C"),
    ("d", "D"), ("No lo sé", "D"), ("no sé", "D"), ("ni idea", "D"), ("Nunca he visto esto", "D"),
    ("No lo sé / nunca he visto esto", "D"), ("no sé, profe", "D"),
    ("d) No sé, nunca he programado", "D"),
    ("a ver, explícame", None), ("a mí me gusta el café", None), ("¿Qué es ⊆?", None),
    ("a o b", None), ("no entiendo la pregunta", None), ("no sé qué significa ese símbolo", None),
    ("Hola", None), ("¿Por qué la b: no entiendo?", None), ("", None), ("e", None),
    ("el núcleo", None),
])
def test_parse_answer(message, letter):
    assert parse_answer(message, OPTIONS) == letter


# --- Run ---------------------------------------------------------------------


async def test_greeting_gets_the_first_question_without_the_llm(db, chat):
    await _bank(db)
    reply = await chat("Hola")

    assert reply.startswith("¡Hola! Soy TutorIA, un tutor de inteligencia artificial.")
    assert "no es un examen" in reply
    assert "**Pregunta 1.** Pregunta 1" in reply
    assert "D) No lo sé / nunca he visto esto" in reply
    assert chat.tutor.seen == []
    turn = await _last_turn(db, chat.student)
    assert turn["prompt_key"] == "diagnostic"
    shown = turn["diagnostic"]
    assert list(shown["options"]) == ["A", "B", "C", "D"]
    assert {o["kind"] for o in list(shown["options"].values())[:3]} == {"correct", "error", "distractor"}
    # Saved as it was shown.
    for letter, option in shown["options"].items():
        assert f"{letter}) {option['text']}" in reply


async def test_a_guide_section_is_named_when_its_diagnostic_starts(db, chat):
    section = "Unidad 2 — Teoría de conjuntos"
    opened, other = (_course(section=section, unit=u) for u in ("u1", "u2"))
    bank = await _bank(db, opened)
    scope = bank_scope(opened)
    bank.unit_id, bank.content_hash = scope.unit_id, scope.content_hash
    bank.names, bank.source = scope.names, "guide"
    await db.commit()
    assert f"preguntas cortas sobre «{section}»." in await chat("Hola", other)
    await chat(await _letter(db, chat.student, "error"), other)
    # Once per section, whichever unit is open.
    assert "**Pregunta" not in await chat("Hola", opened)


async def test_options_are_shuffled():
    question = {"correct": "x", "error": "y", "distractor": "z"}
    orders = {
        "".join(o["text"] for o in diagnostic_run._shuffled_options(question).values())
        for _ in range(200)
    }
    assert len(orders) == 6


@pytest.mark.parametrize("correct_before,last_kind", [
    (0, "error"), (0, "unknown"), (1, "distractor"), (2, "error"), (3, "unknown"), (4, None),
])
async def test_stops_at_the_first_mistake_and_saves_the_level(db, chat, correct_before, last_kind):
    await _bank(db)
    reply = await chat("Hola")
    for n in range(correct_before):
        reply = await chat(await _letter(db, chat.student, "correct"))
        if n < 3:
            assert f"**Pregunta {n + 2}.**" in reply
            assert chat.tutor.seen == []
    if last_kind:
        reply = await chat(await _letter(db, chat.student, last_kind))

    assert reply.startswith("¡Gracias por tus respuestas!")
    assert reply.rstrip().endswith("Te explico.")
    (diagnostic,) = await _diagnostics(db)
    assert diagnostic.status == "completed"
    assert diagnostic.correct_answers == correct_before
    assert diagnostic.level == LEVEL_BY_CORRECT_ANSWERS[correct_before]
    assert len(diagnostic.answers) == min(correct_before + 1, 4)
    await db.refresh(chat.student)
    assert chat.student.global_level == "beginner"

    # It teaches from the mistake, at the new level, without telling the result.
    ((messages, system_prompt),) = chat.tutor.seen
    if last_kind == "error":
        assert f"idea falsa {correct_before + 1}" in messages[-1]["content"]
        assert f"idea cierta {correct_before + 1}" in messages[-1]["content"]
    assert ("NIVEL AVANZADO" in system_prompt) == (correct_before >= 2)
    for word in ("nivel", "básico", "correcta", "incorrecta"):
        assert word not in reply

    # Once per section: it is not asked again.
    assert "Pregunta" not in await chat("Hola")


async def test_all_right_in_a_short_bank(db, chat):
    await _bank(db, questions=2)
    await chat("Hola")
    await chat(await _letter(db, chat.student, "correct"))
    reply = await chat(await _letter(db, chat.student, "correct"))
    assert reply.startswith("¡Gracias")
    assert (await _diagnostics(db))[0].level == "intermediate_advanced"


async def test_level_of_a_course_does_not_affect_another(db, chat):
    await _bank(db, questions=4)
    await chat("Hola")
    for _ in range(4):
        await chat(await _letter(db, chat.student, "correct"))
    assert "NIVEL AVANZADO" in chat.tutor.seen[-1][1]

    await chat("Explícame la Independencia", _course("HIS200"))
    assert "NIVEL BÁSICO" in chat.tutor.seen[-1][1]
    await chat("Explícame el ATP")
    assert "NIVEL AVANZADO" in chat.tutor.seen[-1][1]

    # Another section of the same course has its own diagnostic, and the latest level counts.
    section_2 = _course(section="Unidad 2", unit="u9")
    await _bank(db, section_2)
    assert "**Pregunta 1.**" in await chat("Hola", section_2)
    await chat("d", section_2)
    assert "NIVEL BÁSICO" in chat.tutor.seen[-1][1]
    assert [d.level for d in await _diagnostics(db)] == ["advanced", "beginner"]


async def test_without_a_bank_it_answers_and_offers_it_later(db, chat):
    await request_bank(_course())  # pending, not ready
    reply = await chat("Hola")
    assert reply.strip() == "Te explico."
    assert (await _last_turn(db, chat.student))["prompt_key"] != "diagnostic"
    # Nor does the LLM get the prompt to improvise one.
    assert "diagnóstico inicial breve" not in str(chat.tutor.seen)

    bank = (await db.scalars(select(DiagnosticBank))).one()
    await db.delete(bank)
    await db.commit()
    await _bank(db)
    reply = await chat("¿Qué es el ATP?")
    assert reply.startswith("Te explico.")
    assert "no es un examen" in reply and "**Pregunta 1.**" in reply
    assert "sin hacer preguntas al final" in chat.tutor.seen[-1][0][-1]["content"]
    reply = await chat(await _letter(db, chat.student, "correct"))
    assert "**Pregunta 2.**" in reply


async def test_a_message_that_is_not_an_answer_is_attended_and_the_question_returns(db, chat):
    await _bank(db)
    await chat("Hola")
    await chat(await _letter(db, chat.student, "correct"))

    reply = await chat("¿Qué es el ATP?")
    assert reply.strip() == "Te explico."
    assert "no digas ni sugieras cuál opción" in chat.tutor.seen[-1][0][-1]["content"]

    reply = await chat("Cuéntame algo más del ATP")
    assert reply.startswith("Te explico.")
    assert diagnostic_run.RESUME in reply and "**Pregunta 2.**" in reply
    await chat(await _letter(db, chat.student, "correct"))
    (diagnostic,) = await _diagnostics(db)
    assert (diagnostic.status, diagnostic.correct_answers) == ("in_progress", 2)


@pytest.mark.parametrize("reply, kept", [
    ("Un conjunto agrupa objetos.\n\n¿Puedes explicarlo con tus palabras?",
     "Un conjunto agrupa objetos."),
    ("Mira esto: 3.5 es real. **¿Qué opinas?** ¿Y por qué?\n", "Mira esto: 3.5 es real."),
    ("¿Qué es un conjunto? Es una colección. Fin", "¿Qué es un conjunto? Es una colección. Fin"),
    ("¿Qué sabes del tema?", "¿Qué sabes del tema?"),
])
def test_closing_questions_are_dropped(reply, kept):
    for size in (1, 7, 500):
        closing = ClosingQuestionFilter()
        pieces = [reply[i:i + size] for i in range(0, len(reply), size)]
        assert ("".join(map(closing.feed, pieces)) + closing.close()).strip() == kept


async def test_only_the_diagnostic_question_is_asked_in_its_turn(db, chat):
    await chat("¿Qué es una célula?")
    chat.tutor.reply = "Es la unidad de la vida. ¿Me lo explicas?"
    await _bank(db)
    reply = await chat("¿Y la mitocondria?")
    assert reply.startswith("Es la unidad de la vida.") and "¿Me lo explicas?" not in reply
    assert "**Pregunta 1.**" in reply


async def test_a_greeting_after_a_question_of_the_tutor_needs_no_llm(db, chat):
    chat.tutor.reply = "Es la unidad de la vida. ¿Me lo explicas?"
    await chat("¿Qué es una célula?")
    await _bank(db)
    calls = len(chat.tutor.seen)
    assert "**Pregunta 1.**" in await chat("Hola, buenas tardes")
    assert len(chat.tutor.seen) == calls


async def test_crisis_and_frustration_come_before_the_diagnostic(db, chat):
    await _bank(db)
    assert await chat("Me quiero morir") == chat_service.CRISIS_REPLY
    await chat("Hola")
    assert (await chat("estoy muy cansada, no sirvo para esto")).strip() == "Te explico."
    assert (await _last_turn(db, chat.student))["prompt_key"] == "risk_alert"
    assert await chat("quiero morir") == chat_service.CRISIS_REPLY
    assert await _diagnostics(db) == []


async def test_saying_goodbye_does_not_bring_a_question(db, chat):
    await _bank(db)
    assert (await chat("chao, seguimos mañana")).strip() == "Te explico."


async def test_an_interrupted_reply_does_not_count_as_a_question(db, chat):
    await _bank(db)
    with patch("app.services.llm_service.get_provider", return_value=chat.tutor):
        turn = chat_service.stream_chat_turn(db, chat.student.id, "¿Qué es el ATP?", None, _course())
        await anext(turn)
        await turn.aclose()
    last = await _last_turn(db, chat.student)
    assert last["interrupted"] and "diagnostic" not in last


async def test_a_deleted_bank_does_not_break_the_chat(db, chat):
    bank = await _bank(db)
    await chat("Hola")
    await chat(await _letter(db, chat.student, "correct"))
    await db.delete(bank)
    await db.commit()
    assert (await chat("b")).strip() == "Te explico."
    await _bank(db)
    assert "**Pregunta 1.**" in await chat("Explícame el ATP")
    await chat(await _letter(db, chat.student, "error"))
    assert (await _diagnostics(db))[0].level == "beginner"


async def test_opening_the_chat_requests_the_bank(client, db):
    message = json.dumps({
        "unit_id": _course().unit_id,
        "blocks": [{"type": "html", "text": LESSON}],
        "tutoria_course": {"course_id": _course().course_id, "section_name": SECTION},
    })
    with patch("app.routers.openai_compat.settings.provider_api_key", ""):
        for _ in range(2):
            response = await client.post("/v1/chat/completions", json={
                "model": "tutoria", "messages": [{"role": "system", "content": message}],
            })
            assert response.status_code == 200
    (bank,) = (await db.scalars(select(DiagnosticBank))).all()
    assert (bank.status, bank.names["section_name"]) == ("pending", SECTION)
    assert (await db.scalars(select(Session))).all() == []


async def test_student_replies_hold_the_background_work(db, chat):
    from app.services.llm_priority import llm_priority

    held = []

    class Watching(Tutor):
        async def stream(self, *args, **kwargs):
            held.append(llm_priority._replies)
            yield "Hola"

    with patch("app.services.llm_service.get_provider", return_value=Watching()):
        async for _ in chat_service.stream_chat_turn(db, chat.student.id, "Hola"):
            pass
    await asyncio.sleep(0)
    assert held == [1] and llm_priority._replies == 0

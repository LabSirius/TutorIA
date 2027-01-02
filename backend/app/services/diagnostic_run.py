"""The initial diagnostic, run by code (guide of Dra. Grajales, section 4.1).

The questions come from the unit's bank (diagnostic_bank). The LLM never writes,
asks or grades them: a small model repeats questions, forgets "no lo sé" and
goes on after a mistake. It only teaches once the diagnostic is over.

The diagnostic runs once per student and course section. It stops at the first
wrong answer. The level it gives counts only in that course.

Each question is saved with the assistant's turn that showed it, under
"diagnostic", so the next message can be graded against the options as shown.
"""
import logging
import random
import re
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.diagnostic import CourseDiagnostic, DiagnosticBank
from app.services.course_context import CourseContext
from app.services.diagnostic_bank import (
    bank_topic,
    comparable,
    find_ready_bank,
    strip_accents,
)
from app.services.student_signals import StudentSignals

logger = logging.getLogger(__name__)

# PROVISIONAL: pending approval by Dra. Grajales. Level in the course for the
# number of correct answers before the first mistake.
LEVEL_BY_CORRECT_ANSWERS = {
    0: "beginner",
    1: "intermediate_basic",
    2: "intermediate_advanced",
    3: "intermediate_advanced",
    4: "advanced",
}

DONT_KNOW_OPTION = "No lo sé / nunca he visto esto"

_RULES = (
    "Esto no es un examen ni tiene nota: me ayuda a saber por dónde empezar contigo. "
    "Responde con la letra que elijas."
)
GREETING = (
    "¡Hola! Soy TutorIA, un tutor de inteligencia artificial. Antes de empezar, quiero "
    f"hacerte unas preguntas cortas sobre {{topic}}. {_RULES}"
)
OFFER = (
    "Para acompañarte mejor, quiero hacerte unas preguntas cortas sobre {topic}. "
    f"{_RULES}"
)
DEFAULT_TOPIC = "este tema"
RESUME = "Cuando quieras, retomemos la pregunta que quedó pendiente."
NEXT = "Gracias. Vamos con la siguiente."
THANKS = "¡Gracias por tus respuestas! Ya sé por dónde podemos empezar."

_SEPARATOR = "\n\n---\n\n"

_BEFORE_QUESTION = (
    "AHORA: responde sin hacer preguntas al final. Después de tu respuesta, el sistema "
    "agrega una pregunta de otro tipo."
)
_PENDING_QUESTION = (
    "AHORA: el estudiante tiene pendiente la última pregunta de opciones. Atiende su mensaje, "
    "pero no digas ni sugieras cuál opción es la correcta."
)
_START_TEACHING = (
    "AHORA: el estudiante acaba de responder unas preguntas iniciales y el sistema ya le dio "
    "las gracias. No saludes, no hables de resultados, de aciertos, de errores ni de su nivel, "
    "y no hagas más preguntas de opciones. Empieza a enseñar."
)


@dataclass(frozen=True)
class DiagnosticStep:
    """What the diagnostic adds to a turn. With `use_llm` the reply is
    prefix + LLM text + suffix; otherwise the suffix is the whole reply."""

    use_llm: bool = True
    prefix: str = ""
    suffix: str = ""
    instructions: str = ""
    # Saved with the assistant's turn when it shows a question.
    question: dict | None = None
    completed: bool = False


# --- Reading the answer ------------------------------------------------------

# What can come before or after the letter: "creo que es la b, profe".
_FILLER = (
    r"(?:(?:la|el|es|seria|creo|pienso|diria|que|yo|mi|respuesta|opcion|letra|elijo|escojo"
    r"|marco|profe|pues|bueno)\s+)*"
)
_LETTER = re.compile(rf"^{_FILLER}([abcd])(?: profe| creo| gracias)?$")
# "b) ...", "B. ...", "la b porque ...". A bare "a" followed by words is a preposition.
_LETTER_AND_TEXT = re.compile(
    rf"^\W*{_FILLER}(?:([abcd])\s*[).:\-]\s+|([abcd]),?\s+(?=porque|creo|pienso|ya que)|([bcd]),\s+)\S",
)
_DONT_KNOW = re.compile(
    r"^(?:(?:la verdad|profe|pues|mmm|creo que|yo)\s+)*(?:no (?:lo )?se(?: la respuesta)?|ni idea"
    r"|no tengo (?:ni )?idea|nunca (?:lo )?he visto(?: esto| eso)?"
    r"|no (?:lo )?se / nunca he visto esto)(?: (?:profe|la verdad|nada))?$"
)


def parse_answer(message: str, options: dict[str, dict]) -> str | None:
    """Letter the student chose, or None if the message is not an answer."""
    text = comparable(message)
    if match := _LETTER.match(text.strip("() ")):
        return match.group(1).upper()
    for letter, option in options.items():
        if text == comparable(option["text"]):
            return letter
    if _DONT_KNOW.match(text):
        return "D"
    if "?" in message:
        return None
    # With its punctuation: "b) ..." is an answer and "a ver ..." is not.
    if match := _LETTER_AND_TEXT.match(strip_accents(message).lower().strip()):
        return next(group for group in match.groups() if group).upper()
    without_filler = re.sub(rf"^{_FILLER}", "", text)
    for letter, option in options.items():
        if without_filler == re.sub(rf"^{_FILLER}", "", comparable(option["text"])):
            return letter
    return None


# --- Showing a question ------------------------------------------------------


def _shuffled_options(question: dict) -> dict[str, dict]:
    options = [
        {"kind": kind, "text": question[kind]} for kind in ("correct", "error", "distractor")
    ]
    random.shuffle(options)
    return dict(zip("ABCD", [*options, {"kind": "unknown", "text": DONT_KNOW_OPTION}]))


def _question_text(number: int, question: dict, options: dict[str, dict]) -> str:
    # Blank lines between options: the chat shows Markdown, which joins single lines.
    lines = [f"**Pregunta {number}.** {question['question']}"]
    lines += [f"{letter}) {option['text']}" for letter, option in options.items()]
    return "\n\n".join(lines)


def _show(bank: DiagnosticBank, section: str, index: int, intro: str) -> tuple[str, dict]:
    """Text of question `index` and the record of how it was shown."""
    question = bank.questions[index]
    options = _shuffled_options(question)
    shown = {
        "bank_id": bank.id,
        "section": section,
        "index": index,
        "question": question["question"],
        "options": options,
    }
    return f"{intro}\n\n{_question_text(index + 1, question, options)}", shown


class ClosingQuestionFilter:
    """Drops the questions an LLM reply ends with.

    The model is asked not to end with one when a diagnostic question follows,
    but a small model often does, and the student would get two at once. Text
    comes out sentence by sentence; questions wait until something follows them.
    """

    _SENTENCE = re.compile(r".*?(?:[.!?…][\"»*_)]*\s+|\n+)", re.DOTALL)

    def __init__(self) -> None:
        self._sentence = ""
        self._questions = ""
        self._any_text = False

    def feed(self, delta: str) -> str:
        """Text that can be sent after receiving `delta`."""
        self._sentence += delta
        ready = ""
        while match := self._SENTENCE.match(self._sentence):
            self._sentence = self._sentence[match.end():]
            ready += self._add(match.group())
        return ready

    def close(self) -> str:
        """The rest of the reply, without its closing questions."""
        ready = self._add(self._sentence)
        # A reply that is only a question stays: it is better than nothing.
        return ready if self._any_text else ready + self._questions

    def _add(self, sentence: str) -> str:
        if not sentence.strip(" \n*_") or sentence.rstrip(" \n*_»\")").endswith("?"):
            self._questions += sentence
            return ""
        self._any_text = True
        ready, self._questions = self._questions + sentence, ""
        return ready


# --- Steps -------------------------------------------------------------------

# A greeting or "let's start": there is nothing to answer, so the question goes alone.
_SMALL_TALK = set(
    "hola buenos buenas dias tardes noches hey saludos profe tutor tutoria ok okay vale listo "
    "dale si claro bueno gracias empecemos empezar comencemos comenzar quiero vamos sigamos "
    "continuemos que tal como estas muy bien aqui estoy a".split()
)


_GREETINGS = {"hola", "buenos", "buenas", "hey", "saludos"}


def _is_small_talk(message: str) -> bool:
    words = comparable(message).split()
    return bool(words) and all(word in _SMALL_TALK for word in words)


def _section_key(course: CourseContext) -> str:
    # Without the plugin there is no section name; the unit stands in for it.
    return course.section_name or course.unit_id or ""


async def _find_diagnostic(
    db: AsyncSession, student_id: int, course_id: str, section: str
) -> CourseDiagnostic | None:
    return await db.scalar(
        select(CourseDiagnostic).where(
            CourseDiagnostic.student_id == student_id,
            CourseDiagnostic.external_course_id == course_id,
            CourseDiagnostic.section == section,
        )
    )


async def course_level(db: AsyncSession, student_id: int, course_id: str) -> str | None:
    """Student's level in a course: the one of their latest diagnostic there."""
    return await db.scalar(
        select(CourseDiagnostic.level)
        .where(
            CourseDiagnostic.student_id == student_id,
            CourseDiagnostic.external_course_id == course_id,
            CourseDiagnostic.status == "completed",
        )
        .order_by(CourseDiagnostic.completed_at.desc(), CourseDiagnostic.id.desc())
        .limit(1)
    )


async def next_step(
    db: AsyncSession,
    student_id: int,
    course: CourseContext | None,
    history: list[dict],
    message: str,
    signals: StudentSignals,
) -> DiagnosticStep:
    """What the diagnostic does in this turn. Changes are left uncommitted."""
    last = history[-1] if history else {}
    shown = last.get("diagnostic")

    if signals.expressed_crisis or signals.expressed_frustration:
        return DiagnosticStep()

    if shown:
        letter = parse_answer(message, shown["options"])
        if letter is None:
            # Answer the message now; the question comes back on a later turn.
            return DiagnosticStep(instructions=_PENDING_QUESTION)
        if step := await _grade(db, student_id, shown, letter):
            return step
        return DiagnosticStep()

    if course is None or signals.wants_to_finish:
        return DiagnosticStep()
    return await _ask(db, student_id, course, history, message)


async def _ask(
    db: AsyncSession, student_id: int, course: CourseContext, history: list[dict], message: str
) -> DiagnosticStep:
    """Start or resume the section's diagnostic, if there is a bank for it."""
    section = _section_key(course)
    diagnostic = await _find_diagnostic(db, student_id, course.course_id, section)
    if diagnostic is not None and diagnostic.status == "completed":
        return DiagnosticStep()

    bank = None
    if diagnostic is not None and diagnostic.bank_id is not None:
        bank = await db.get(DiagnosticBank, diagnostic.bank_id)
    index = diagnostic.correct_answers if bank else 0
    bank = bank or await find_ready_bank(db, course)
    if bank is None:
        return DiagnosticStep()

    asked_before = any(
        (entry.get("diagnostic") or {}).get("section") == section for entry in history
    )
    # A guide bank covers the whole section, so its questions may not be about the open page.
    topic = f"«{name}»" if (name := bank_topic(bank)) else DEFAULT_TOPIC
    last_reply = history[-1]["content"] if history else ""
    # After a question of the tutor, "sí" or "vale" is an answer; "hola" never is.
    greets = not _GREETINGS.isdisjoint(comparable(message).split())
    if _is_small_talk(message) and (greets or "?" not in last_reply):
        intro = RESUME if asked_before else (OFFER if history else GREETING).format(topic=topic)
        text, shown = _show(bank, section, index, intro)
        return DiagnosticStep(use_llm=False, suffix=text, question=shown)

    text, shown = _show(bank, section, index, RESUME if asked_before else OFFER.format(topic=topic))
    return DiagnosticStep(
        suffix=_SEPARATOR + text, instructions=_BEFORE_QUESTION, question=shown
    )


async def _grade(
    db: AsyncSession, student_id: int, shown: dict, letter: str
) -> DiagnosticStep | None:
    """Record the answer, then ask the next question or close. None if the
    question is no longer current."""
    bank = await db.get(DiagnosticBank, shown["bank_id"])
    if bank is None:
        return None
    section, index = shown["section"], shown["index"]
    diagnostic = await _find_diagnostic(db, student_id, bank.external_course_id, section)
    if diagnostic is None:
        diagnostic = CourseDiagnostic(
            student_id=student_id,
            external_course_id=bank.external_course_id,
            section=section,
            status="in_progress",
            correct_answers=0,
            answers=[],
        )
        db.add(diagnostic)
    elif diagnostic.bank_id is None and diagnostic.status == "in_progress":
        # Its bank was deleted: this one starts from the beginning.
        diagnostic.correct_answers, diagnostic.answers = 0, []
    if diagnostic.status != "in_progress" or diagnostic.correct_answers != index:
        return None

    chosen = shown["options"][letter]
    diagnostic.bank_id = bank.id
    diagnostic.answers = [
        *diagnostic.answers,
        {"question": shown["question"], "answer": chosen["text"], "kind": chosen["kind"]},
    ]
    if chosen["kind"] == "correct":
        diagnostic.correct_answers += 1
        if diagnostic.correct_answers < len(bank.questions):
            await db.flush()
            text, next_shown = _show(bank, section, index + 1, NEXT)
            return DiagnosticStep(use_llm=False, suffix=text, question=next_shown)

    diagnostic.status = "completed"
    diagnostic.completed_at = datetime.now(timezone.utc)
    diagnostic.level = LEVEL_BY_CORRECT_ANSWERS[diagnostic.correct_answers]
    await db.flush()
    logger.info(
        "Diagnostic of student %s in %s finished: %s", student_id, bank.external_course_id,
        diagnostic.level,
    )
    return DiagnosticStep(
        prefix=f"{THANKS}\n\n",
        instructions=_teaching_instructions(bank.questions[index], chosen),
        completed=True,
    )


def _teaching_instructions(question: dict, chosen: dict) -> str:
    """Where to start teaching: the error the student showed, if any."""
    if chosen["kind"] == "correct":
        return f"{_START_TEACHING} Conoce las bases del tema: parte de una idea de la unidad que lo rete."
    if chosen["kind"] == "unknown":
        start = "No conoce esta idea: empieza por lo más simple de ella."
    else:
        start = f"Piensa esto, que no es cierto: «{chosen['text']}»."
        if chosen["kind"] == "error":
            start += f" Es una confusión típica: «{question['typical_error']}»."
    return (
        f"{_START_TEACHING} Parte de la idea que necesita aclarar.\n"
        f"Pregunta que se le hizo: {question['question']}\n{start}\n"
        f"Lo cierto es: {question['correction']} (respuesta correcta: {question['correct']})"
    )

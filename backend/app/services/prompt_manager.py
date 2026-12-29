"""Loads and selects pedagogical prompts.

Prompt CONTENT now lives in the database (prompt_templates table), editable and
versioned by teachers (RF-21). This module loads active templates into an
in-memory cache and applies the Marco Pedagógico V2 adaptability rules to decide
which prompt to use. Only the source of the content changed; the rules are the
same as when prompts lived in .txt files.
"""
import logging

from sqlalchemy import select

from app.db import database
from app.models.prompt_template import PromptTemplate

logger = logging.getLogger(__name__)

# The ten pedagogical prompt keys TutorIA relies on (Marco V2).
PROMPT_KEYS = [
    "system_base",
    "diagnostic",
    "basic_explanation",
    "advanced_explanation",
    "comprehension_check",
    "socratic",
    "cognitive_modeling",
    "error_feedback",
    "risk_alert",
    "metacognitive_closure",
]


# Variables a prompt may use as {{name}}. chat_service provides all of them on
# every turn; anything else would reach the model unreplaced.
PROMPT_VARIABLES = {
    "student_name",
    "nombre_modulo",
    "prerrequisitos_concepto",
    "errores_tipicos_concepto",
    "objetivos_aprendizaje_modulo",
}

# The guide allows at most 4 diagnostic questions, one per turn.
MAX_DIAGNOSTIC_QUESTIONS = 4

# Strategies after which the student's reply is not an attempt at an exercise:
# the diagnosis asks what they know, and the other two ask how they feel.
_NON_EXERCISE_PROMPTS = {"diagnostic", "risk_alert", "metacognitive_closure"}


class PromptTemplateNotFoundError(RuntimeError):
    """Raised when a requested prompt key has no active template in the database."""


# In-memory cache of active prompt content, keyed by `key`.
_cache: dict[str, str] = {}
_warmed: bool = False


async def _load_active_templates() -> dict[str, str]:
    async with database.async_session() as session:
        rows = (
            await session.execute(
                select(PromptTemplate).where(PromptTemplate.is_active.is_(True))
            )
        ).scalars().all()
    return {template.key: template.content for template in rows}


async def warm_cache() -> int:
    """Load all active templates into the in-memory cache. Returns the count.
    Called on startup and after cache invalidation."""
    global _warmed
    templates = await _load_active_templates()
    _cache.clear()
    _cache.update(templates)
    _warmed = True
    logger.info("Warmed %d active prompt template(s) into cache.", len(_cache))
    return len(_cache)


def invalidate_cache() -> None:
    """Clear the cache so the next get_prompt reloads from the database. The
    future admin endpoint calls this after a teacher edits a template."""
    global _warmed
    _cache.clear()
    _warmed = False


_LEVEL_HEADINGS = {
    "### NIVEL BÁSICO": "basic",
    "### NIVEL AVANZADO": "advanced",
    "### SIEMPRE": "always",
}
# The guide defines four levels but writes rules only for the two ends, so each
# intermediate level follows the nearest one.
_ADVANCED_LEVELS = {"advanced", "intermediate_advanced"}


def select_level(content: str, student_level: str) -> str:
    """Keep only the sections of `content` that apply to the student's level.
    Content without level headings is returned as is."""
    wanted = "advanced" if student_level in _ADVANCED_LEVELS else "basic"
    section = "always"
    kept = []
    for line in content.splitlines():
        if line.strip() in _LEVEL_HEADINGS:
            section = _LEVEL_HEADINGS[line.strip()]
        elif section in ("always", wanted):
            kept.append(line)
    return "\n".join(kept).strip()


async def get_prompt(prompt_key: str, student_context: dict | None = None) -> str:
    """Return the active prompt content for `prompt_key`, substituting any
    {{var}} placeholders from student_context.

    Fails loudly with PromptTemplateNotFoundError if the key has no active
    template — it never returns an empty-string fallback, so a missing/misnamed
    prompt surfaces immediately instead of silently degrading the tutoring.
    """
    if not _warmed:
        await warm_cache()
    if prompt_key not in _cache:
        raise PromptTemplateNotFoundError(
            f"No active prompt template for key '{prompt_key}'. "
            f"Seed the prompts with:  python -m app.db.seed prompts"
        )
    content = _cache[prompt_key]
    if student_context:
        for key, value in student_context.items():
            content = content.replace(f"{{{{{key}}}}}", str(value))
    return content


def diagnostic_progress(questions_asked: int) -> str:
    """Where the diagnostic stands. A small model does not count its own turns:
    without this it introduces itself again and repeats the same question."""
    number = questions_asked + 1
    if questions_asked == 0:
        return f"AHORA: preséntate y formula solo la pregunta 1 de {MAX_DIAGNOSTIC_QUESTIONS}."
    return (
        f"AHORA: ya te presentaste, no saludes otra vez. Formula solo la pregunta {number} "
        f"de {MAX_DIAGNOSTIC_QUESTIONS}, distinta de las anteriores y sobre otro error conceptual."
    )


def select_prompt_type(
    student_level: str = "beginner",
    consecutive_errors: int = 0,
    said_dont_know: bool = False,
    sessions_stuck: int = 0,
    expressed_frustration: bool = False,
    is_first_interaction: bool = False,
    expressed_crisis: bool = False,
    asked_for_solution: bool = False,
    asked_for_process: bool = False,
    wants_to_finish: bool = False,
    claimed_understanding: bool = False,
    answered_question: bool = False,
    previous_prompt_type: str | None = None,
    diagnostic_questions: int = 0,
) -> str:
    # Adaptability rules from "Lógica Pedagógica y Reglas de Adaptabilidad"
    # (sections 4, 5 and 7) and Marco Pedagógico V2 (6.3, and 9 for crisis).
    # First match wins:
    #   crisis signal                -> risk_alert (even on the first message)
    #   new session                  -> diagnostic
    #   frustration detected         -> risk_alert
    #   "I don't know" twice running -> cognitive_modeling (change of strategy)
    #   "I don't know"               -> basic_explanation
    #   answers a diagnostic question -> diagnostic (up to 4 questions)
    #   same error 2+ times          -> socratic
    #   3+ sessions stuck            -> cognitive_modeling (teacher-alert flow)
    #   asks for the solution        -> socratic (never solve it for them)
    #   asks to see how it is done   -> cognitive_modeling
    #   wants to finish              -> metacognitive_closure
    #   says they understood         -> comprehension_check
    #   answers the tutor's question -> error_feedback
    #   advanced student             -> advanced_explanation
    # consecutive_errors and sessions_stuck are not measured yet: that needs an
    # evaluator that grades answers per concept (Phases 5-7).
    if expressed_crisis:
        return "risk_alert"
    if is_first_interaction:
        return "diagnostic"
    if expressed_frustration:
        return "risk_alert"
    if said_dont_know:
        if previous_prompt_type == "basic_explanation":
            return "cognitive_modeling"
        return "basic_explanation"
    if (
        previous_prompt_type == "diagnostic"
        and answered_question
        and not (asked_for_solution or wants_to_finish)
        and diagnostic_questions < MAX_DIAGNOSTIC_QUESTIONS
    ):
        return "diagnostic"
    if consecutive_errors >= 2:
        return "socratic"
    if sessions_stuck >= 3:
        return "cognitive_modeling"
    if asked_for_solution:
        return "socratic"
    if asked_for_process:
        return "cognitive_modeling"
    if wants_to_finish:
        return "metacognitive_closure"
    if claimed_understanding:
        return "comprehension_check"
    if answered_question and previous_prompt_type not in _NON_EXERCISE_PROMPTS:
        return "error_feedback"
    if student_level in _ADVANCED_LEVELS:
        return "advanced_explanation"
    return "basic_explanation"

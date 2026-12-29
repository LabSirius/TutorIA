import pytest

from app.services.prompt_manager import select_prompt_type
from app.services.student_signals import StudentSignals, detect_signals

QUESTION = "¿Qué guarda la variable?"


@pytest.mark.parametrize(
    "message,signal",
    [
        ("Me quiero morir", "expressed_crisis"),
        ("he pensado en quitarme la vida", "expressed_crisis"),
        ("Estoy muy cansada, no sirvo para esto", "expressed_frustration"),
        ("me rindo", "expressed_frustration"),
        ("No sé", "said_dont_know"),
        ("d) No sé, nunca he programado", "said_dont_know"),
        ("no entiendo nada", "said_dont_know"),
        ("Resuélveme el ejercicio", "asked_for_solution"),
        ("dame la respuesta", "asked_for_solution"),
        ("muéstrame cómo se hace", "asked_for_process"),
        ("eso es todo por hoy", "wants_to_finish"),
        ("Ya entendí, gracias", "claimed_understanding"),
        ("el precio del café", "answered_question"),
        ("B", "answered_question"),
    ],
)
def test_detects_signal(message, signal):
    assert getattr(detect_signals(message, QUESTION), signal)


@pytest.mark.parametrize(
    "message",
    [
        "¿Por qué no se puede sumar un texto y un número?",
        "¿Cómo mato un proceso en Python?",
        "Explícame qué es una lista",
        "¿Qué pasa si divido por cero?",
    ],
)
def test_plain_questions_raise_no_signal(message):
    assert detect_signals(message, QUESTION) == StudentSignals()


def test_not_understanding_is_not_claimed_understanding():
    signals = detect_signals("no me quedó claro", QUESTION)
    assert not signals.claimed_understanding


def test_answer_needs_a_previous_question():
    assert not detect_signals("el precio", "Una variable guarda un valor.").answered_question
    assert detect_signals("a", "Una variable es: A) una caja B) un ciclo").answered_question


def test_second_dont_know_changes_the_strategy():
    assert (
        select_prompt_type(said_dont_know=True, previous_prompt_type="basic_explanation")
        == "cognitive_modeling"
    )

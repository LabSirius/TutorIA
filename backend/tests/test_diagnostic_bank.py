import asyncio
import json
from unittest.mock import patch

import httpx
import pytest
from openai import APIConnectionError
from sqlalchemy import select

from app.models.diagnostic import DiagnosticBank
from app.services import diagnostic_bank
from app.services.course_context import CourseContext, parse_course_context
from app.services.diagnostic_bank import (
    BankGenerator,
    BankWorker,
    bank_scope,
    comparable,
    question_problem,
    same_statement,
    tidy_symbols,
    request_bank,
)
from app.services.diagnostic_units import DIAGNOSTIC_UNITS
from app.services.llm_priority import LLMPriority, llm_priority
from app.services.llm_service import InvalidStructuredOutput

LESSON = "La mitocondria produce ATP mediante la respiración celular. " * 10
NAMES = {"course_name": "Biología", "section_name": "Unidad 1: La célula",
         "subsection_name": None, "unit_name": "La mitocondria"}


def _course(course="BIO101", unit="u1", text=LESSON, section="Unidad 1: La célula"):
    return CourseContext(
        course_id=f"course-v1:UTP+{course}+2026", course_name="Biología", section_name=section,
        unit_id=f"block-v1:UTP+{course}+2026+type@vertical+block@{unit}", lesson_text=text,
    )


class FakeLLM:
    """Answers each kind of call from the schema it asks for. By default every
    error is false, every correction true and every question valid."""

    default_model = "fake"

    def __init__(self, errors=6, verdicts=None, questions=None, correct_options=None,
                 second_round=0):
        self.errors = errors
        self.second_round = second_round  # errors given when asked for more
        self.verdicts = verdicts or {}  # statement -> verdict
        self.questions = list(questions or [])  # replies or exceptions, in order
        self.correct_options = correct_options or (
            lambda option: option.startswith(("bien", "cierto"))
        )
        self.calls = []
        self.system_prompts = []
        self.written = 0
        self.running = self.most_at_once = 0

    def prompts(self, kind):
        return [prompt for k, prompt, _ in self.calls if k == kind]

    async def generate(self, messages, system_prompt, temperature, max_tokens, json_schema):
        self.system_prompts.append(system_prompt)
        self.running += 1
        self.most_at_once = max(self.most_at_once, self.running)
        try:
            await asyncio.sleep(0)
            return json.dumps(self._reply(messages[0]["content"], temperature, json_schema))
        finally:
            self.running -= 1

    def _reply(self, prompt, temperature, schema):
        keys = list(schema["properties"])
        quoted = prompt.split("«")[1].split("»")[0] if "«" in prompt else ""
        if keys == ["errores"]:
            self.calls.append(("errors", prompt, temperature))
            n = len(self.prompts("errors"))
            return {"errores": [
                {"verdad": f"cierto {n}.{i}", "error": f"falso {n}.{i}"}
                for i in range(self.second_round if "ya se propusieron" in prompt else self.errors)
            ]}
        if "veredicto" in keys:
            self.calls.append(("statement", prompt, temperature))
            default = "falsa" if quoted.startswith("falso") else "verdadera"
            return {"analisis": "", "veredicto": self.verdicts.get(quoted, default)}
        if "pregunta" in keys:
            self.calls.append(("question", prompt, temperature))
            if self.questions:
                reply = self.questions.pop(0)
                if isinstance(reply, Exception):
                    raise reply
                return reply
            self.written += 1
            if "correcta" not in keys:
                return {k: v for k, v in _question(self.written).items() if k in keys}
            return _question(self.written)
        if "dicen_lo_mismo" in keys:
            self.calls.append(("same", prompt, temperature))
            return {"comparacion": "", "dicen_lo_mismo": "sinónimo" in prompt}
        if "preguntan_lo_mismo" in keys:
            self.calls.append(("repeated", prompt, temperature))
            return {"comparacion": "", "preguntan_lo_mismo": "repetida" in quoted}
        self.calls.append(("option", prompt, temperature))
        return {"solucion": "", "es_correcta": self.correct_options(quoted)}


def _question(n, correct="bien {}", error="mal {}", other="otra {}"):
    return {
        "pregunta": f"¿Cuál es el resultado del caso {n}?", "correcta": correct.format(n),
        "respuesta_con_error": error.format(n), "otra_falsa": other.format(n),
    }


@pytest.fixture(autouse=True)
def _no_pauses(monkeypatch):
    monkeypatch.setattr(llm_priority, "quiet_seconds", 0)


async def _generate(llm, names=NAMES, lesson=LESSON):
    with patch("app.services.llm_service.get_provider", return_value=llm):
        return await BankGenerator(names, lesson).generate()


# --- Generation --------------------------------------------------------------


async def test_generates_four_verified_questions_in_bloom_order():
    llm = FakeLLM()
    bank = await _generate(llm)

    assert bank.source == "generated"
    assert [q["bloom"] for q in bank.questions] == ["remember", "understand", "apply", "analyze"]
    assert bank.questions[0] == {
        "bloom": "remember", "question": "¿Cuál es el resultado del caso 1?", "correct": "bien 1",
        "error": "mal 1", "distractor": "otra 1", "typical_error": "falso 1.0",
        "correction": "cierto 1.0",
    }
    # Each statement and each option has its own call, at temperature 0.
    assert len(llm.prompts("statement")) == 12
    assert len(llm.prompts("option")) == 12
    assert {(k, t) for k, _, t in llm.calls} == {
        ("errors", 0.3), ("question", 0.3), ("statement", 0.0), ("option", 0.0),
        ("same", 0.0), ("repeated", 0.0),
    }


async def test_keeps_only_false_errors_with_true_corrections():
    llm = FakeLLM(errors=5, verdicts={
        "falso 1.0": "verdadera", "falso 1.1": "dudosa",
        "cierto 1.2": "falsa", "cierto 1.3": "dudosa",
    })
    bank = await _generate(llm)
    assert [e["error"] for e in bank.typical_errors] == ["falso 1.4"]
    assert {q["typical_error"] for q in bank.questions} == {"falso 1.4"}
    assert len(bank.rejected) == 4


@pytest.mark.parametrize("bad", [
    _question(9, other="MAL {}."),  # the same as the error but for case and punctuation
    _question(9, other="sinónimo de mal {}"),  # the same as the error in other words
    _question(9, correct="sí, bien {}"),
    _question(9, correct="bien $x \\in A$ {}"),
    _question(9, other="otra " + "muy larga " * 12),
    {**_question(9), "pregunta": "¿Es cierto que el caso 9 funciona?"},
    _question(9, correct="regular {}"),  # judged wrong
    _question(9, other="bien también {}"),  # a second correct answer
    InvalidStructuredOutput("cut off"),
])
async def test_a_bad_question_is_retried_twice_and_then_dropped(bad):
    fixed = await _generate(FakeLLM(errors=2, questions=[bad, bad]))
    assert [q["typical_error"] for q in fixed.questions] == [
        "falso 1.0", "falso 1.1", "falso 1.0", "falso 1.1",
    ]

    llm = FakeLLM(errors=2, questions=[bad, bad, InvalidStructuredOutput("cut off")])
    dropped = await _generate(llm)
    # No second question about an error whose first one could not be written.
    assert [q["typical_error"] for q in dropped.questions] == ["falso 1.1", "falso 1.1"]
    # The level stays at the first one not covered.
    assert dropped.questions[0]["bloom"] == "remember"
    assert len(llm.prompts("question")) == 5
    assert "Tu intento anterior no sirvió" in llm.prompts("question")[1]


async def test_a_true_statement_cannot_be_a_wrong_option():
    """«{2} ⊆ A» does not answer a question about 2, but a student may choose it."""
    ask = {"pregunta": "¿Cuál afirmación es correcta sobre el número 2?"}
    misleading = {**_question(8, other="otra verdad {}"), **ask}
    fine = {**_question(9, error="falso {}", other="falso también {}"), **ask}
    llm = FakeLLM(errors=1, questions=[misleading, fine], verdicts={"mal 8": "falsa"})
    bank = await _generate(llm)
    assert [q["distractor"] for q in bank.questions][0] == "falso también 9"
    assert "«otra verdad 8» es una afirmación verdadera" in bank.rejected[0]


async def test_asks_for_other_errors_when_too_few_questions_are_left():
    vague = {f"falso 1.{i}": "dudosa" for i in range(1, 6)}
    llm = FakeLLM(verdicts=vague, second_round=3)
    bank = await _generate(llm)
    first, second = llm.prompts("errors")
    assert "falso 1.5" in second and "falso" not in first
    assert [q["typical_error"] for q in bank.questions] == [
        "falso 1.0", "falso 1.0", "falso 2.0", "falso 2.1",
    ]
    assert [q["bloom"] for q in bank.questions] == ["remember", "understand", "apply", "analyze"]

    enough = FakeLLM(errors=2, second_round=3)
    assert len((await _generate(enough)).questions) == 4
    assert len(enough.prompts("errors")) == 1


async def test_the_last_attempt_uses_the_verified_pair_as_options():
    bad = _question(9, correct="regular {}")
    llm = FakeLLM(errors=1, questions=[bad, bad])
    first, second = (await _generate(llm)).questions
    assert (first["correct"], first["error"], first["distractor"]) == ("cierto 1.0", "falso 1.0", "otra 1")
    assert "Respuesta correcta: «cierto 1.0»" in llm.prompts("question")[2]
    assert second["correct"] == "bien 2"

    # Not for a second question, which would repeat the first one.
    llm = FakeLLM(errors=1, questions=[_question(1), bad, bad, bad])
    assert len((await _generate(llm)).questions) == 1
    assert not any("responden estas dos frases" in p for p in llm.prompts("question"))


async def test_up_to_two_questions_per_error_at_different_levels():
    llm = FakeLLM(errors=3)
    bank = await _generate(llm)
    assert [(q["typical_error"], q["bloom"]) for q in bank.questions] == [
        ("falso 1.0", "remember"), ("falso 1.1", "understand"), ("falso 1.2", "apply"),
        ("falso 1.0", "analyze"),
    ]
    assert "Compruébalo ahora de otra manera" in llm.prompts("question")[-1]
    assert len((await _generate(FakeLLM(errors=1))).questions) == 2


@pytest.mark.parametrize("repeated", [
    {**_question(8), "pregunta": "¿Cuál es el resultado del caso 1?"},
    {**_question(8), "pregunta": "¿Cuál es el resultado del caso 1, repetida en otras palabras?"},
    _question(8, correct="bien: la misma respuesta", error="mal: la otra respuesta"),
])
async def test_two_questions_never_ask_the_same(repeated):
    first = _question(1)
    if "misma" in repeated["correcta"]:
        first["correcta"] = "bien: la misma respuesta."
        first["respuesta_con_error"], first["otra_falsa"] = "mal: la otra", "otra: la tercera"
        repeated = {**repeated, "otra_falsa": "otra: la tercera"}
    llm = FakeLLM(errors=1, questions=[first, repeated, _question(9)])
    bank = await _generate(llm)
    assert [q["correct"] for q in bank.questions] == [first["correcta"], "bien 9"]
    assert "pregunta lo mismo que otra" in bank.rejected[0]


async def test_the_same_question_in_symbols_and_in_words_is_repeated():
    """Seen with gemma4:e2b, which judged them different."""
    options = {"correct": "{2} ⊆ A", "error": "{2} ∈ A"}
    existing = [{"question": "¿Cuál afirmación es correcta al comparar {2} con A?", **options}]
    llm = FakeLLM()
    with patch("app.services.llm_service.get_provider", return_value=llm):
        repeated = BankGenerator(NAMES, LESSON)._is_repeated
        ask = "Dado A = {1, 2, 3}, ¿qué relación hay entre {2} y A?"
        assert await repeated(ask, "{2} es un subconjunto de A", "{2} pertenece a A", existing)
        assert llm.calls == []
        assert not await repeated(ask, "{3} es un subconjunto de A", "{3} pertenece a A", existing)


@pytest.mark.parametrize("first, second, same", [
    ("{2} ⊆ A", "El conjunto {2} es subconjunto del conjunto A.", True),
    ("2 ∈ A", "El número 2 pertenece al conjunto A", True),
    ("∅ ⊆ A", "El conjunto vacío es un subconjunto de A", True),
    ("{2} ⊆ A", "{2} ∈ A", False),
    ("{2} ⊆ A", "A es subconjunto de {2}", False),
    ("2 ∈ A", "{2} ∈ A", False),
    ("La célula pertenece a los tejidos", "La célula forma los tejidos", False),
])
def test_same_statement_in_symbols_or_words(first, second, same):
    assert same_statement(first, second) is same


async def test_broken_json_everywhere_gives_an_empty_bank():
    class Broken(FakeLLM):
        async def generate(self, *args, **kwargs):
            self.calls.append(1)
            raise InvalidStructuredOutput("not JSON")

    llm = Broken()
    bank = await _generate(llm)
    assert (bank.typical_errors, bank.questions) == ([], [])
    assert len(llm.calls) == 3


async def test_guide_unit_uses_only_its_documented_errors():
    unit = next(u for u in DIAGNOSTIC_UNITS if u["nombre_modulo"] == "Unidad 2 — Teoría de conjuntos")
    llm = FakeLLM()
    bank = await _generate(llm, {**NAMES, "section_name": unit["nombre_modulo"]})

    assert bank.source == "guide"
    first, second = llm.prompts("errors")
    assert "Confunde pertenencia (∈) con inclusión (⊆)" in first and "De Morgan" not in first
    assert "De Morgan" in second
    assert all("No escribas otros errores" in p for p in (first, second))
    # Her errors and objectives are in every call, before the content of the open unit.
    assert all(unit["objetivos_aprendizaje_modulo"] in p for p in llm.system_prompts)
    assert all(unit["errores_tipicos_concepto"] in p for p in llm.system_prompts)
    assert llm.system_prompts[0].index("<objetivos>") < llm.system_prompts[0].index(LESSON[:40])
    # The questions take turns between the documented errors.
    assert [q["typical_error"] for q in bank.questions] == [
        "falso 1.0", "falso 2.0", "falso 1.1", "falso 2.1",
    ]


@pytest.mark.parametrize("valid, questions", [(1, 2), (0, 0)])
async def test_guide_section_never_asks_for_other_errors(valid, questions):
    """Even if the bank ends with fewer than 4 questions."""
    vague = {f"falso {n}.{i}": "dudosa" for n in (1, 2) for i in range(6)}
    if valid:
        del vague["falso 2.0"]
    llm = FakeLLM(verdicts=vague, second_round=3)
    bank = await _generate(llm, {**NAMES, "section_name": "Unidad 2 — Teoría de conjuntos"})
    # One call per documented error and nothing else.
    assert len(llm.prompts("errors")) == 2
    assert all("Un docente documentó este error típico" in p for p in llm.prompts("errors"))
    assert not any("ya se propusieron" in p for p in llm.prompts("errors"))
    assert [q["typical_error"] for q in bank.questions] == ["falso 2.0"] * questions


def test_every_guide_unit_splits_into_complete_errors():
    for unit in DIAGNOSTIC_UNITS:
        errors = diagnostic_bank._guide_errors(unit["errores_tipicos_concepto"])
        assert errors and all(len(error) > 30 for error in errors)


def test_comparable_ignores_form_but_not_meaning():
    assert comparable("  El Área, ¿es 2?") == comparable("el area es 2")
    assert comparable("2 ∈ A") != comparable("2 ∉ A")
    assert comparable("x = 1") != comparable("x ≠ 1")
    assert comparable("0,25") != comparable("025")
    assert comparable("{2} ⊆ A") != comparable("2 ⊆ A")


@pytest.mark.parametrize("typed, tidy", [
    ("(A U B)c = A' n B'", "(A ∪ B)ᶜ = Aᶜ ∩ Bᶜ"),
    ("La unión: (A n B)c = A' u B'.", "La unión: (A ∩ B)ᶜ = Aᶜ ∪ Bᶜ."),
    ("(A U B) n C", "(A ∪ B) ∩ C"),
    ("(A union B) complemente es igual a (A complemento intersección B complemento)",
     "(A ∪ B)ᶜ es igual a (Aᶜ ∩ Bᶜ)"),
    ("(A intersección B) complemente es igual a A complemento intersecta B",
     "(A ∩ B)ᶜ es igual a Aᶜ ∩ B"),
    ("El complemento de A y la intersección de B", "El complemento de A y la intersección de B"),
    ("(A ∪ B)ᶜ = Aᶜ ∩ Bᶜ", "(A ∪ B)ᶜ = Aᶜ ∩ Bᶜ"),
    ("Siete u Ocho, A y B, f'(x), O'Brien y n = 3", "Siete u Ocho, A y B, f'(x), O'Brien y n = 3"),
])
def test_typed_set_notation_becomes_symbols(typed, tidy):
    assert tidy_symbols(typed) == tidy


# Nothing here is set notation, whatever the subject.
NORMAL_SENTENCES = [
    "Compara los grupos A y B.",
    "La vitamina A y la vitamina C son antioxidantes.",
    "La vitamina A complementa la dieta; la vitamina B, complemento del hierro, también.",
    "Un curso de nivel A complemento del anterior.",
    "El tamaño de la muestra es n = 30 y n < 50.",
    "Siete u ocho estudiantes, el plan A u otro.",
    "La unión de A y B en la intersección de dos calles.",
    "D'Alembert, O'Brien, rock 'n' roll y f'(x) = 2x",
    "El turno 'A' es de día y el 'B' es de noche.",
    "if x == 'A' or y == 'B': print('C')",
    "Elige la opción (a) c o la (b) c.",
]


@pytest.mark.parametrize("sentence", NORMAL_SENTENCES)
def test_normal_sentences_keep_their_letters_even_in_a_set_unit(sentence):
    assert tidy_symbols(sentence) == sentence


@pytest.mark.parametrize("sentence", [
    *NORMAL_SENTENCES, "Tipo A n B y A U B", "A' u B'",
])
async def test_symbols_are_only_corrected_in_units_with_set_notation(sentence):
    asked = {**_question(1), "pregunta": f"¿Cuál es el caso? {sentence}"}
    bank = await _generate(FakeLLM(errors=1, questions=[asked]))
    assert bank.questions[0]["question"] == asked["pregunta"]


async def test_typed_symbols_are_corrected_in_a_unit_with_set_notation():
    asked = {**_question(1), "pregunta": "¿Cuál es el resultado de (A U B)c?"}
    llm = FakeLLM(errors=1, questions=[asked])
    bank = await _generate(llm, lesson=LESSON + "A ∪ B reúne los elementos de A y de B.")
    assert bank.questions[0]["question"] == "¿Cuál es el resultado de (A ∪ B)ᶜ?"


def test_question_checks_accept_normal_questions():
    options = ["No tiene elementos", "Tiene un elemento", "Tiene dos elementos"]
    assert question_problem("¿Cuál afirmación es correcta sobre el conjunto ∅?", options) is None
    assert question_problem("¿Cuánto cuestan dos panes?", ["$500 y $300", "$900", "$700"]) is None
    assert question_problem("¿Pertenece 2 a A?", options) is not None


# --- Requests and worker -----------------------------------------------------


async def _banks(db):
    query = select(DiagnosticBank).order_by(DiagnosticBank.id)
    return (await db.scalars(query.execution_options(populate_existing=True))).all()


async def test_one_bank_per_course_unit_and_content(db):
    await asyncio.gather(*(request_bank(_course()) for _ in range(3)))
    await request_bank(_course())
    await request_bank(_course(text=LESSON + "Contenido nuevo."))
    await request_bank(_course(course="BIO202"))
    await request_bank(_course(unit="u2", text="Muy poco texto."))
    await request_bank(None)
    await request_bank(CourseContext(course_id="course-v1:UTP+BIO101+2026"))

    banks = await _banks(db)
    assert [b.status for b in banks] == ["pending", "pending", "pending", "skipped"]
    assert all(b.validated is False for b in banks)


async def test_one_bank_for_all_the_units_of_a_guide_section(db):
    section = "Unidad 2 — Teoría de conjuntos"
    first, second = (_course(unit=u, section=section, text=t) for u, t in (("u1", LESSON), ("u2", "Corto.")))
    await asyncio.gather(*(request_bank(course) for course in (first, second)))
    await request_bank(_course(unit="u1", section=section, text=LESSON + "Contenido nuevo."))
    (bank,) = await _banks(db)
    assert (bank.status, bank.unit_id) == ("pending", f"section:{section}")
    assert bank.names == {"course_name": "Biología", "section_name": section}

    with patch("app.services.llm_service.get_provider", return_value=FakeLLM()):
        await BankWorker().run_once()
    for course in (first, second):
        assert (await diagnostic_bank.find_ready_bank(db, course)).id == bank.id

    # Another course has its own.
    await request_bank(_course(course="BIO202", section=section))
    assert len(await _banks(db)) == 2


def test_a_change_in_the_guide_makes_a_new_bank(monkeypatch):
    course = _course(section="Unidad 2 — Teoría de conjuntos")
    before = bank_scope(course)
    unit = next(u for u in DIAGNOSTIC_UNITS if u["nombre_modulo"] == course.section_name)
    monkeypatch.setitem(unit, "errores_tipicos_concepto", "Otro error documentado por la docente.")
    after = bank_scope(course)
    assert (after.unit_id, after.content_hash != before.content_hash) == (before.unit_id, True)


async def test_a_failed_request_does_not_break_the_chat(monkeypatch):
    def broken():
        raise RuntimeError("db down")

    monkeypatch.setattr(diagnostic_bank.database, "async_session", broken)
    await request_bank(_course())


async def test_worker_generates_one_bank_at_a_time(db):
    for unit in ("u1", "u2", "u3"):
        await request_bank(_course(unit=unit))
    llm = FakeLLM()
    worker = BankWorker()
    with patch("app.services.llm_service.get_provider", return_value=llm):
        assert await asyncio.gather(*(worker.run_once() for _ in range(3))) == [True] * 3
        assert await worker.run_once() is False

    banks = await _banks(db)
    assert [b.status for b in banks] == ["ready"] * 3
    assert [len(b.questions) for b in banks] == [4, 4, 4]
    assert (banks[0].model, banks[0].source) == ("fake", "generated")
    assert llm.most_at_once == 1
    assert banks[0].finished_at <= banks[1].started_at <= banks[1].finished_at <= banks[2].started_at


async def test_a_bank_needs_two_questions(db):
    llm = FakeLLM(errors=1, questions=[_question(1), *[InvalidStructuredOutput("cut off")] * 3])
    await request_bank(_course())
    with patch("app.services.llm_service.get_provider", return_value=llm):
        await BankWorker().run_once()
    (bank,) = await _banks(db)
    assert (bank.status, len(bank.questions)) == ("failed", 1)


async def test_worker_recovers_jobs_left_by_a_restart(db):
    await request_bank(_course())
    (bank,) = await _banks(db)
    bank.status = "running"
    await db.commit()

    worker = BankWorker()
    with patch("app.services.llm_service.get_provider", return_value=FakeLLM()):
        task = asyncio.create_task(worker.run())
        for _ in range(200):
            await asyncio.sleep(0.02)
            if (await _banks(db))[0].status == "ready":
                break
        # And it wakes up for a new request.
        await request_bank(_course(unit="u2"))
        worker.wake()
        for _ in range(200):
            await asyncio.sleep(0.02)
            if [b.status for b in await _banks(db)] == ["ready", "ready"]:
                break
        task.cancel()
        await asyncio.wait({task})
    assert [b.status for b in await _banks(db)] == ["ready", "ready"]


async def test_bank_stays_pending_when_ollama_is_down(db):
    class Down(FakeLLM):
        async def generate(self, *args, **kwargs):
            raise APIConnectionError(request=httpx.Request("POST", "http://ollama"))

    await request_bank(_course())
    with patch("app.services.llm_service.get_provider", return_value=Down()):
        with pytest.raises(APIConnectionError):
            await BankWorker().run_once()
    assert (await _banks(db))[0].status == "pending"


# --- Priority ----------------------------------------------------------------


async def test_background_call_is_cancelled_by_a_student_and_repeated():
    priority = LLMPriority(quiet_seconds=0)
    log = []
    replying = False

    async def call():
        assert not replying
        log.append("start")
        try:
            await asyncio.sleep(0.05)
        except asyncio.CancelledError:
            log.append("cancelled")
            raise
        log.append("done")
        return "result"

    job = asyncio.create_task(priority.run_background(call))
    await asyncio.sleep(0.01)
    async with priority.student_reply():
        replying = True
        assert log == ["start", "cancelled"]
        async with priority.student_reply():  # another student
            await asyncio.sleep(0.02)
        await asyncio.sleep(0.05)
        assert log == ["start", "cancelled"]
        replying = False
    assert await job == "result"
    assert log == ["start", "cancelled", "start", "done"]


async def test_background_waits_a_while_after_a_reply():
    priority = LLMPriority(quiet_seconds=0.1)
    async with priority.student_reply():
        pass
    loop = asyncio.get_running_loop()
    start = loop.time()

    async def call():
        return loop.time() - start

    assert await priority.run_background(call) >= 0.09


async def test_cancelling_the_job_cancels_its_call():
    priority = LLMPriority(quiet_seconds=0)
    cancelled = asyncio.Event()

    async def call():
        try:
            await asyncio.sleep(5)
        finally:
            cancelled.set()

    job = asyncio.create_task(priority.run_background(call))
    await asyncio.sleep(0.01)
    job.cancel()
    with pytest.raises(asyncio.CancelledError):
        await job
    assert cancelled.is_set()


# --- Context -----------------------------------------------------------------


def test_lesson_text_leaves_out_exercises_and_images(monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "course_context_max_chars", 5)
    unit_id = "block-v1:UTP+BIO101+2026+type@vertical+block@u1"
    data = {
        "unit_id": unit_id,
        "blocks": [
            {"type": "html", "title": "Lectura", "text": 'ATP\n\n[Embedded image: alt="x", src="y"]'},
            {"type": "problem", "title": "Quiz", "text": "El ATP es un ave"},
        ],
    }
    course = parse_course_context([json.dumps(data)])
    assert (course.unit_id, course.lesson_text) == (unit_id, "Lectura\nATP")
    assert len(course.content) == 5

    data["tutoria_course"] = {"course_id": "course-v1:UTP+OTRO+2026"}
    assert parse_course_context([json.dumps(data)]).unit_id is None

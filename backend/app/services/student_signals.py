"""Signals in the student's message that drive the choice of teaching strategy.

Plain Spanish phrase matching: instant, free and predictable, which matters on a
CPU-only server where a second LLM call per turn would double the latency. It
only sees explicit wording; an LLM classifier can replace it later (RF-23)
without changing the callers.
"""
import re
import unicodedata
from dataclasses import dataclass


@dataclass(frozen=True)
class StudentSignals:
    expressed_crisis: bool = False
    expressed_frustration: bool = False
    said_dont_know: bool = False
    asked_for_solution: bool = False
    asked_for_process: bool = False
    wants_to_finish: bool = False
    claimed_understanding: bool = False
    answered_question: bool = False


def _normalize(text: str) -> str:
    """Lowercase, without accents or repeated spaces ("No  sé" -> "no se")."""
    decomposed = unicodedata.normalize("NFD", text.lower())
    plain = "".join(c for c in decomposed if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", plain).strip()


# Patterns run on normalized text: no accents, lowercase.
_CRISIS = re.compile(
    r"\b(suicid\w*|matarme|me quiero matar|quitarme la vida|acabar con mi vida"
    r"|no quiero (seguir )?vivi(r|endo)|no quiero estar viv[oa]"
    r"|(quiero|quisiera|prefiero|ganas de) (morir(me)?|desaparecer)"
    r"|hacerme dano|lastimarme|cortarme"
    r"|(me (pega|golpea|maltrata)n?|abusa(n|ron)? de mi|abuso de mi))\b"
)
_FRUSTRATION = re.compile(
    r"\b(frustrad[oa]|me frustra|estres\w*|desesperad[oa]|desmotivad[oa]|desanimad[oa]"
    r"|estoy (muy |tan |super )?(cansad[oa]|agotad[oa]|aburrid[oa])"
    r"|(me )?rindo|no puedo mas|ya no mas|no sirvo para|soy (muy |tan )?(brut[oa]|tont[oa])"
    r"|odio (esto|este|esta|la|el|las|los)|quiero (dejar|abandonar)"
    r"|voy a (dejar|abandonar|perder)|nunca voy a (entender|poder|aprender))\b"
)
# "no se" is also the reflexive "no se puede", so it only counts on its own or
# before the words that follow "no sé".
_DONT_KNOW = re.compile(
    r"\bno se($|[.,;:!?]| (que|como|cual|nada|la respuesta|por donde|muy bien|bien|profe|la verdad)\b)"
    r"|\b(ni idea|no tengo (ni )?idea|no (lo )?entiendo|no (lo )?entendi|no comprendo|no me quedo clar[oa]"
    r"|no me acuerdo|no recuerdo|estoy perdid[oa]|me perdi)\b"
)
_ASKS_SOLUTION = re.compile(
    r"\b(resuelve(me|lo|la|melo|mela)?|resolver?me(lo|la)?|hazme|hazlo|haceme"
    r"|(dame|deme|dime|pasame) (la |el |las |los )?(respuestas?|solucion(es)?|codigo|resultado|tarea)"
    r"|(me )?(puedes|podrias|puede) (resolver(me)?(lo|la)?|hacer(me)?(lo|la)? (la|el|mi) (tarea|ejercicio|taller))"
    r"|solo (quiero|necesito) la (respuesta|solucion))\b"
)
_ASKS_PROCESS = re.compile(
    r"\b(paso a paso|muestrame como|ensename como|como (se )?(resuelve|resolverias|harias|lo harias|se hace)"
    r"|dame un ejemplo resuelto)\b"
)
_FINISH = re.compile(
    r"\b(eso (es|era|fue) todo|terminamos|por hoy|me (tengo que ir|voy|despido)|hasta (luego|manana|pronto|la proxima)"
    r"|chao|adios|nos vemos|seguimos (otro dia|manana|despues))\b"
)
_UNDERSTOOD = re.compile(
    r"\b(ya (lo )?(entendi|entiendo|comprendi)|(ahora si|si) (lo )?(entendi|entiendo)|entendido"
    r"|me quedo clar[oa]|quedo clar[oa]|ya me quedo|todo claro)\b"
)
_NOT_UNDERSTOOD = re.compile(r"\bno (me )?(lo )?(entendi|entiendo|quedo)\b")
# The tutor asked something: a question mark, or options such as "A)" and "B)".
_QUESTION = re.compile(r"\?|\bB[).]", re.IGNORECASE)
# Openers of a new request rather than an answer to the tutor's question.
_REQUEST = re.compile(
    r"^(explica|explicame|quiero|quisiera|necesito|ayuda|ayudame|hablame|que es|que son|como|cual"
    r"|por que|para que|puedes|podrias|ahora|cambiemos|pasemos|sigamos|continuemos|hola|gracias)\b"
)


def detect_signals(message: str, previous_reply: str | None = None) -> StudentSignals:
    """Signals in `message`, given the tutor's previous reply in the session."""
    text = _normalize(message)
    dont_know = bool(_DONT_KNOW.search(text))
    is_request = "?" in text or "¿" in text or bool(_REQUEST.match(text))
    return StudentSignals(
        expressed_crisis=bool(_CRISIS.search(text)),
        expressed_frustration=bool(_FRUSTRATION.search(text)),
        said_dont_know=dont_know,
        asked_for_solution=bool(_ASKS_SOLUTION.search(text)),
        asked_for_process=bool(_ASKS_PROCESS.search(text)),
        wants_to_finish=bool(_FINISH.search(text)),
        claimed_understanding=bool(_UNDERSTOOD.search(text))
        and not _NOT_UNDERSTOOD.search(text),
        answered_question=bool(_QUESTION.search(previous_reply or "")) and not is_request,
    )

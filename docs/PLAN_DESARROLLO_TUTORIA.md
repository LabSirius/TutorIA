# Plan de Desarrollo TutorIA — Flujo Robusto

> Guía paso a paso para construir TutorIA.
> Cada fase pendiente incluye el **prompt exacto** que debes darle a Claude Code en VS Code.
>
> **Actualizado el 29 de diciembre de 2026.** **FASE 3 completada:** integración de punta a
> punta con Open edX Verawood (3.III/3.IV) y Fase 3b cerrada: streaming real, ventana de
> contexto, gestión de sesiones, **identidad real del estudiante** (vía el plugin propio
> `openedx-tutoria-plugin` 0.1.1, ya incluido en la imagen `openedx`) y **autenticación** del
> provider. Flujo documentado en [`openedx/README.md`](../openedx/README.md). Siguiente paso:
> **FASE 4**.
> Referencias: [Requerimientos V2](TutorIA_Requerimientos_V2.md) · [Marco Pedagógico V2](MArco_V2_texto.md)

---

## Estado actual

| Fase | Estado |
|------|--------|
| **FASE 0** — Contexto | ✅ Completada |
| **FASE 1** — Backend (API + BD + LLM) | ✅ Completada |
| **FASE 2** — Refactor a Requerimientos V2 | ✅ Completada (8 commits) |
| **FASE 3** — Integración con Open edX (Verawood, TutorIA como *provider*) | ✅ Completada (3.I–3.IV y 3b: streaming real, ventana de contexto, sesiones, identidad real, autenticación del provider, imagen `openedx` con el plugin 0.1.1) |
| **FASE 4** — Prompts pedagógicos | 🟡 Prompts cargados y adaptados al curso; diagnóstico con banco de preguntas por unidad. **Falta la aprobación de la Dra. Grajales** |
| **FASE 5** — RAG: contenido pedagógico | 🟡 Pipeline listo; **falta el contenido + CLI de ingesta** |
| **FASE 6** — Panel docente + Analytics | 🟡 Endpoints listos; **falta la UI** |
| **FASE 7** — Evals del agente | ⬜ Pendiente |
| **FASE 8** — Deploy y piloto (Azure) | ⬜ Pendiente |

**Regla de oro:** cada fase produce algo funcional y testeado antes de pasar a la siguiente.

**Camino crítico hoy:** la **tubería** ya funciona de punta a punta: un estudiante escribe en
el chat de un curso de Open edX y TutorIA responde con el modelo local, en streaming real,
sin que ningún dato salga de la infraestructura del proyecto. Cada estudiante ya es **él
mismo** en TutorIA (identidad) y TutorIA solo atiende peticiones con la clave del provider
(autenticación), y el plugin ya está instalado de forma permanente en la imagen `openedx`.
La FASE 3 está cerrada. Lo que más mejora la experiencia ahora es **lo que viaja por la
tubería**: el siguiente paso es la **FASE 4** (prompts reales), en paralelo con el contenido
curricular (FASE 5).

---

## Visión general del flujo

```
FASE 0 → FASE 1 → FASE 2 → FASE 3 → FASE 4 → FASE 5 → FASE 6 → FASE 7 → FASE 8
Contexto Backend  RefactorV2 OpenedX  Prompts  RAG     Panel    Evals    Deploy
  ✅       ✅        ✅      ✅        🟡      🟡       🟡       ⬜       ⬜
```

---

## FASE 0 — Dar contexto a Claude Code ✅

Antes de pedir código, Claude Code debe leer: `README.md`, `CONTRIBUTING.md`,
`docs/TutorIA_Requerimientos_V2.md`, `docs/MArco_V2_texto.md`,
`docs/PLAN_DESARROLLO_TUTORIA.md` y `docs/tutoria_architecture_V2.svg`.

> **Sesiones nuevas de Claude Code:** una sesión nueva no conoce el historial del proyecto.
> Cada prompt debe incluir una sección **CONTEXT** (qué es TutorIA, qué archivos leer, por qué
> se hace el cambio), decisiones fijas, orden de ejecución y criterios de verificación.

Contexto clave que debe confirmar:

- Agente tutor virtual con IA para Open edX Verawood.
- Motor LLM: **Ollama local** (contenedorizado) con API compatible con OpenAI.
  Sin API key de pago hoy; Claude API se incorporará por clasificador (RF-23).
- Backend Python/FastAPI. **TutorIA es un servicio autónomo**: Open edX lo consume como
  **provider compatible con OpenAI** a través del framework `openedx-ai-extensions`
  (ver FASE 3). Además expone un **servidor MCP** como interfaz estándar secundaria.
- **PostgreSQL + pgvector es la única base de datos** (datos + vectores + prompts).
- Infraestructura final: servidor propio en Azure (IaaS).
- Todo el **código en inglés**; solo contenido pedagógico y textos de estudiante en español.
- Convención de commits del `CONTRIBUTING.md`; toda rama se crea desde `dev`.
- **Los commits no llevan atribución a Claude ni a IA** (ni `Co-Authored-By`, ni
  "Generated with"). Configurado en `~/.claude/settings.json` con
  `"attribution": {"commit": "", "pr": ""}`, y reforzado al final de cada prompt.

---

## FASE 1 — Backend: API + BD + Servicio LLM ✅

Backend construido y refactorizado a V2. **Estructura real hoy:**

```
backend/
├── app/
│   ├── main.py                 # FastAPI: CORS, lifespan (checks + scheduler + MCP)
│   ├── config.py               # pydantic-settings (.env)
│   ├── routers/
│   │   ├── chat.py             # POST /api/chat
│   │   ├── openai_compat.py    # POST /v1/chat/completions (provider para Open edX, SSE)
│   │   ├── sessions.py         # CRUD de sesiones
│   │   ├── students.py         # Perfil del estudiante
│   │   ├── feedback.py         # Retroalimentación continua + gamificación
│   │   ├── analytics.py        # Panel docente + trazabilidad
│   │   └── admin.py            # Disparador manual de sync Open edX
│   ├── services/
│   │   ├── chat_service.py     # prepare/finalize + process/stream_chat_turn (REST + MCP + provider)
│   │   ├── generation_registry.py # una generación por estudiante (cancela la anterior)
│   │   ├── llm_service.py      # OllamaProvider.generate()/stream() + get_provider()
│   │   ├── router_service.py   # RequestRouter (placeholder RF-23)
│   │   ├── rag_service.py      # Pipeline RAG con pgvector
│   │   ├── embedding_client.py # Ollama /api/embeddings + retry
│   │   ├── chunking.py         # Chunking que preserva conceptos
│   │   ├── prompt_manager.py   # Prompts desde BD + caché + reglas Marco V2
│   │   ├── gamification_service.py
│   │   └── tts_service.py      # Placeholder TTS
│   ├── mcp_server/             # servidor MCP: server.py (FastMCP + tool chat_with_tutor)
│   ├── models/                 # SQLAlchemy + Pydantic (14 tablas)
│   ├── schemas/rag.py
│   ├── gateways/openedx_gateway/   # mongo_client · mysql_client · course_keys · schemas · sync_service
│   └── db/                     # database.py · seed.py · seeds/ · migrations/ (Alembic)
├── scripts/mcp_smoke_test.py   # cliente MCP de prueba (va dentro de la imagen)
├── requirements.txt  Dockerfile  pytest.ini  .env.example
└── tests/                      # 116 en verde; tests/test_openedx_gateway.py (11) falla al importar → se corre con --ignore
```

**Decisiones técnicas vigentes:**

- `llm_service.py` usa la librería `openai` contra `LLM_BASE_URL`, API key `ollama`,
  modelo `gemma4:e2b`. Ollama se mantiene cargado entre turnos (`OLLAMA_KEEP_ALIVE=30m`) y usa
  una ventana de contexto de **8192 tokens** (`OLLAMA_CONTEXT_LENGTH`).
- `ollama-init` descarga **los dos modelos**: `nomic-embed-text` y `gemma4:e2b`.
- **PostgreSQL en todos los entornos** vía `asyncpg`. **pgvector** es el vector store.
- Los prompts viven en la **base de datos**, no en archivos `.txt`.
- `requirements.txt`: fastapi **>=0.118** (necesario para mantener la sesión de BD abierta
  durante el streaming), uvicorn, openai, sqlalchemy, asyncpg, aiomysql, pgvector, alembic,
  motor, apscheduler, pydantic-settings, python-multipart, httpx, pytest, pytest-asyncio,
  **mcp** (pin `>=1.20,<2`: la 2.x eliminó `mcp.server.fastmcp`).

### Modelo de datos (14 tablas, columnas en inglés)

| Tabla | Contenido |
|---|---|
| `students` | perfil + `xp_points`, `current_streak_days`, `badges_earned` |
| `subjects` / `modules` | asignaturas y módulos (+ `external_id` para Open edX) |
| `sessions` | historial conversacional JSON (`role`, `content`, `timestamp`, `prompt_key`) |
| `evaluations` | eventos de retroalimentación (nombre histórico; ver RF-15) |
| `student_progress` · `analytics_events` | progreso y métricas |
| `content_chunks` | fragmentos + `embedding vector(768)` + índice HNSW |
| `prompt_templates` · `prompt_template_history` | prompts versionados + auditoría |
| `badges` · `student_badges` | gamificación (reglas en `criteria_json`) |
| `teachers` · `teacher_courses` | docentes y su asignación a asignaturas |

### Cómo levantarlo (entorno local)

```powershell
# TutorIA (PowerShell, en la raíz del repo)
docker compose up -d          # postgres, ollama, ollama-init (descarga modelos) y backend
docker compose ps             # backend/postgres/ollama "running"; ollama_init "Exited (0)" es normal
```

```bash
# Open edX (Ubuntu/WSL2; Tutor instalado con pipx)
tutor local start -d
tutor local status
```

### Pruebas (tests)

- Durante el desarrollo, correr solo los tests relacionados (`pytest tests/test_x.py`,
  `pytest -k nombre`). **Suite completa antes de cada commit importante y antes de push.**
- Hoy: `docker exec -it tutoria_backend pytest --ignore=tests/test_openedx_gateway.py`.
- Los tests **simulan** el LLM (son rápidos). Lo lento son las verificaciones manuales con
  el modelo real (`curl`, smoke test).
- Los tests no deben depender del `.env` local (fijan sus propios valores).

---

## FASE 2 — Refactor a Requerimientos V2 ✅

Rama `feature/refactor-to-v2-requirements`. Ocho commits que alinearon el backend
con los Requerimientos V2. Adelantó además el código del pipeline RAG.

| Commit | Cambio | RF |
|---|---|---|
| `chore: switch database to postgresql with pgvector` | SQLite y ChromaDB fuera; una sola BD | RF-11, RF-25 |
| `feat: add v2 data model (rag, prompts, gamification, tracing)` | 7 tablas nuevas + HNSW | RF-11/16/18/21 |
| `refactor: move rag pipeline from chromadb to pgvector` | RAG transaccional con `<=>` | RF-11 |
| `chore: containerize ollama for local dev environment` | Ollama como servicio + `ollama-init` | RNF-08 |
| `refactor: store pedagogical prompts in database` | Prompts editables/versionados | RF-21 |
| `feat: prepare llm layer for future claude api routing` | Provider + `RequestRouter` | RF-23 |
| `feat: rename evaluations to feedback and add gamification` | `/api/feedback` + XP/rachas/insignias | RF-15/16/24 |
| `feat: add conversation traceability and openedx mongo gateway` | Transcripciones + pasarela | RF-18/22 |

---

## FASE 3 — Integración con Open edX (Verawood, TutorIA como *provider*) ✅

Prioridad por directriz del Dr. José Jaramillo: descubrir bloqueos técnicos temprano y
habilitar un demo tangible del sistema funcionando de punta a punta. **Logrado el 27-10-2026.**

### Decisión de arquitectura: Escenario B — TutorIA autónomo

Tras evaluar dos escenarios con el **AI Extension Framework** (`openedx-ai-extensions`), el
equipo (Dr. José, Ana, Sofía) eligió el **Escenario B**: TutorIA **permanece como servicio
autónomo**; Open edX solo es el punto de acceso. Preserva los tres valores centrales —
personalización por estudiante (Nivel 2), estadísticas para el docente y gamificación —
porque viven en el backend. (Escenario A, reconstruir TutorIA dentro del framework, se
descartó.) Documentos: `Reporte_Verawood_TutorIA.docx`, `Escenarios_Integracion_TutorIA.docx`,
`Plan_Escenario_B_TutorIA.docx`.

### Decisión de integración (aprobada por el Dr. José): Opción B — TutorIA como *provider*

La revisión del código del framework demostró que su función de **MCP externo solo ejecuta
MCP remoto del lado del proveedor** (en la práctica, OpenAI): el framework no tiene cliente
MCP propio. Con Ollama local, el tool MCP no se ejecuta, y usar un orquestador en la nube
violaría el principio de datos locales (Ley 1581) y tendría costo.

**Decisión** (`Informe_Integracion_MCP_TutorIA.docx`): TutorIA expone un endpoint
**compatible con OpenAI** y se registra como el **provider** del framework. Open edX habla
con TutorIA como si fuera el modelo. Todo local, sin costo. **El servidor MCP de 3.II se
conserva** como interfaz estándar secundaria (otros clientes MCP, artículo).

### Sub-fase 3.I — Migración del entorno a Verawood ✅

- Teak eliminado; **Tutor 22 (Verawood)** instalado limpio en WSL2 (Ubuntu, Docker Desktop),
  con **pipx** (Tutor tiene su propio entorno aislado).
- Curso de prueba con opaque key `course-v1:UTP+V001+2026_07_V1`; superusuario `admin`.
- **Esquemas re-validados** (idénticos a Teak): MongoDB `modulestore.active_versions`,
  `structures`, `definitions`; matrículas en MySQL `student_courseenrollment`.
- Backend de TutorIA conectado a la red `tutor_local_default` (resuelve `mongodb`, `mysql`,
  y el LMS alcanza `tutoria_backend:8000`).
- Pasarela actualizada: `mongo_client.py`, `mysql_client.py`, `course_keys.py`,
  `sync_service.py` (matrículas desde MySQL, `is_active=1`, sin usuarios de sistema).

### Sub-fase 3.II — Servidor MCP de TutorIA ✅

- SDK oficial (`from mcp.server.fastmcp import FastMCP`), pin `mcp>=1.20,<2`.
- La orquestación de un turno vive en **`app/services/chat_service.py`**:
  `process_chat_turn(db, student_id, message, session_id=None) -> ChatTurnResult`.
  **REST, MCP y el endpoint provider llaman a la misma función**: no hay pedagogía duplicada.
- Errores como excepciones de dominio (`StudentNotFound`, `SessionNotFound`).
- Tool `chat_with_tutor` montado en `/mcp` (streamable-http), con el *session manager*
  combinado con el `lifespan` de `main.py`. Convención: apuntar a **`/mcp/`** (con barra final).
- Corregido el bug de persistencia de turnos en sesiones existentes (`flag_modified`).
- Verificado con `backend/scripts/mcp_smoke_test.py`.

### Sub-fase 3.III — Endpoint provider + configuración del framework ✅

**En TutorIA (`app/routers/openai_compat.py`, `POST /v1/chat/completions`):**

- Forma OpenAI Chat Completions. Toma **el último mensaje del usuario**; TutorIA gestiona su
  propia sesión (no usa el historial que manda el framework), lo que preserva la
  adaptabilidad Nivel 2.
- **Sin mensaje de usuario** (el framework a veces abre el chat solo con mensajes de
  sistema): responde `200` con un saludo en español, sin llamar al LLM ni tocar la BD.
- **Streaming SSE** (`stream: true`): token por token real (ver Fase 3b).
- **Identidad:** el id de Open edX se resuelve en este orden: cabecera `X-TutorIA-User-Id`,
  campo `user` del cuerpo y, si no hay ninguno, el estudiante por defecto (ver Fase 3b).
  `OPENEDX_DEFAULT_STUDENT_ID` (hoy **2**, "Estudiante Prueba Open edX", en `backend/.env`)
  es ahora **solo un respaldo** para peticiones sin id (p. ej. pruebas manuales).

**En Open edX (Tutor):**

1. Plugin `openedx-ai-extensions` instalado **en el entorno pipx de Tutor**:
   ```bash
   pipx inject tutor git+https://github.com/openedx/openedx-ai-extensions.git
   tutor plugins enable openedx-ai-extensions
   tutor config save
   tutor images build openedx
   tutor images build mfe
   tutor local launch -I
   tutor local exec lms python manage.py lms migrate openedx_ai_extensions
   ```
   > **Incidente:** el build de `mfe` fallaba con `apt 404` porque Debian 11 "bullseye" llegó
   > a fin de vida. Se resolvió con **tutor-mfe 22.1.0** (base Debian 12 "bookworm"):
   > `pipx runpip tutor install --upgrade "tutor-mfe>=22.1.0,<23"`. Un build que parezca
   > colgado (CPU ~0 %) se cancela y se relanza con
   > `tutor images build mfe --no-registry-cache --docker-arg="--progress=plain"`.
2. **Provider** en `$(tutor config printroot)/config.yml` (`AI_EXTENSIONS:` en la columna 1,
   sin espacios delante; si el YAML queda mal, Tutor falla en todos los comandos y el archivo
   se edita directo en `~/.local/share/tutor/config.yml`):
   ```yaml
   AI_EXTENSIONS:
     tutoria:
       API_BASE: "http://tutoria_backend:8000/v1"
       MODEL: "hosted_vllm/tutoria"
   ```
   El prefijo `hosted_vllm` hace que LiteLLM llame a un endpoint compatible con OpenAI y deja
   el provider ≠ `openai` (vía Completion, sin hilo *server-side*). La clave de autenticación
   (`API_KEY`) va aquí y debe coincidir con `PROVIDER_API_KEY` en `backend/.env` (Fase 3b).
   El valor real nunca se escribe en este documento ni en el repositorio.
3. **Profile** (Django admin → *Open edX AI Extensions* → AI workflow profiles):
   slug `tutoria-chat`, base `examples/openai/chat.json`, content patch:
   ```json
   {
     "processor_config": { "LLMProcessor": { "provider": "tutoria", "stream": true } },
     "actuator_config": { "UIComponents": {
       "request":  { "config": { "buttonText": "Abrir TutorIA", "customMessage": "Habla con tu tutor" } },
       "response": { "config": { "customMessage": "TutorIA" } } } }
   }
   ```
   > **`"stream": true` es obligatorio.** Con `false`, el framework usa la *Responses API* de
   > LiteLLM, que falla dentro de Open edX (`No module named 'mcp'`) antes de llegar a TutorIA.
   > Desde la Fase 3b, el `orchestrator_class` de este profile apunta al plugin propio.
4. **Scope:** profile `tutoria-chat`, service variant `lms`, course
   `course-v1:UTP+V001+2026_07_V1`, UI slot **`ai-assist-button`** (junto al título de cada
   unidad), sin location regex, habilitado.
5. **Solo entorno local — mini-plugin `uwsgi_timeout`:** uWSGI corta a los **60 s** sin datos
   hacia el navegador. Con streaming real (Fase 3b) ya fluyen datos cada segundo, así que este
   ajuste probablemente deja de ser necesario; verificar antes de quitarlo.

### Sub-fase 3.IV — Prueba de punta a punta ✅ (27-10-2026)

**Flujo demostrado:** estudiante en el curso → botón "Abrir TutorIA" → framework → TutorIA
(`/v1/chat/completions`, SSE) → Ollama local → respuesta en el chat del curso. Ningún dato
sale de la infraestructura del proyecto.

**Observaciones:**

- **Calidad:** la respuesta fue enciclopédica, larga y con errores de contenido. Esperable:
  prompts *placeholder*, RAG sin contenido y un modelo de 3B. Es tarea de las FASES 4 y 5.
- **Latencia:** depende del número de tokens generados; se aborda con streaming real (hecho),
  prompts de turnos cortos (FASE 4) y GPU en Azure (FASE 8).

### Sub-fase 3b — Pendientes de integración ✅ (29-12-2026)

**Hechos ✅:**

1. **Subido** todo el trabajo a `feature/openedx-integration` (sin atribución a Claude).
2. **Streaming real token por token** (`stream_chat_turn` + `OllamaProvider.stream`): la
   primera palabra llega en segundos; se guarda el turno completo con su `prompt_key`; si el
   cliente se desconecta, se guarda el parcial con `"interrupted": true` y sin gamificación, y
   se cierra la conexión con Ollama. **Primera palabra: de ~100-150 s a ~10 s.**
3. **Ventana de contexto** `OLLAMA_CONTEXT_LENGTH=8192`: se acabó el recorte silencioso; el
   modelo lee la sesión completa. El historial **no** se recorta (requisito pedagógico).
4. **Sesión por inactividad** (`SESSION_INACTIVITY_MINUTES=60`): tras una hora sin actividad,
   la sesión se cierra (`completed`, `ended_at` = última actividad) y la siguiente interacción
   abre una nueva. Mantiene el contexto completo *dentro* de cada sesión de estudio.
5. **Una generación por estudiante** (`generation_registry.py`): si llega un mensaje nuevo
   mientras la respuesta anterior sigue generándose, se cancela la anterior (guardada como
   interrumpida) antes de empezar la nueva. Evita generaciones "huérfanas" en Ollama. *Límite:
   funciona con un solo worker de uvicorn; en Azure (varios workers) necesitará un bloqueo
   compartido (PostgreSQL/Redis).*
6. **Identidad real del estudiante** (plugin propio `openedx-tutoria-plugin` 0.1.1): cada
   usuario de Open edX es su propio `Student` en TutorIA, resuelto o creado por su
   `external_user_id` (ver *Diseño*).
7. **Autenticación del provider:** con `PROVIDER_API_KEY` definido, `/v1/chat/completions`
   exige `Authorization: Bearer <clave>` y responde 401 sin ella (cubierto por los tests).
8. **Imagen `openedx` reconstruida** con el plugin 0.1.1 (vía
   `OPENEDX_EXTRA_PIP_REQUIREMENTS`, fijado al commit `c7d6536`): el plugin queda instalado
   de forma permanente y sobrevive a recrear el contenedor.
9. **Flujo documentado** en [`openedx/README.md`](../openedx/README.md): flujo, identidad,
   autenticación, configuración y verificación con dos usuarios.

**Falta:** nada. ✅

**Hallazgo de la investigación del código del framework (v2.6.0):** el framework **no envía
ninguna identidad del usuario** al provider. A la llamada al modelo solo le pasa la
conversación y la configuración fija del provider (más el curso/unidad como contexto). Por
eso, sin el plugin, todos los estudiantes eran el mismo (el estudiante 2).

**Opciones evaluadas** (análisis completo del 27-10): fork del framework (❌ mantenimiento
permanente), solo config del Profile (❌ valores fijos por perfil, no por estudiante), deducir
el estudiante en TutorIA (❌ la petición no trae datos del usuario), identificar por IP (❌
todas salen del mismo contenedor), monkeypatch (❌ frágil), UI propia / XBlock (❌ es volver al
escenario descartado). **Elegida: plugin propio de Open edX**, que es el mecanismo **oficial**
de extensión del framework (el ejemplo oficial es `openedx-ai-badges`).

**Diseño:**

- **Repo nuevo en `LabSirius`: `openedx-tutoria-plugin`** (paquete Python simple; no es una
  app de Django ni un plugin de Tutor). Un orquestador `TutorIAChatOrchestrator` que hereda de
  `ThreadedLLMResponse` del framework y crea el procesador de LLM con `extra_headers`, de modo
  que el id de Open edX viaje en la cabecera HTTP **`X-TutorIA-User-Id`** (versión 0.1.1).
  - *Por qué no el campo `user`:* el primer diseño lo enviaba en el campo estándar `user` de
    OpenAI, pero LiteLLM **descarta `user`** con el provider `hosted_vllm`, así que nunca
    llegaba a TutorIA.
  - El framework queda **intacto** y se actualiza normal. El plugin se instala con
    `OPENEDX_EXTRA_PIP_REQUIREMENTS` (no con `pipx inject`) + rebuild de la imagen `openedx`, y
    en el Profile `tutoria-chat` solo cambia `"orchestrator_class"` para apuntar al plugin.
  - *Riesgo acotado:* el framework crea el procesador dentro de su `run()` sin punto de
    enganche, así que el orquestador reescribe ese método (~40 líneas) cambiando una línea.
    Mitigación: fijar la versión del framework (2.6.0) y un test que avise si ese método cambia
    al actualizar.
- **En TutorIA:** (a) el endpoint toma el id de Open edX en este orden: cabecera
  `X-TutorIA-User-Id`, campo `user` del cuerpo y, si no hay ninguno, el estudiante por defecto
  (`OPENEDX_DEFAULT_STUDENT_ID`, solo como respaldo). Con el id, resuelve/crea el `Student` por
  su identificador de Open edX (columna `external_user_id` + migración Alembic; el nombre se
  toma de la pasarela MySQL la primera vez). (b) **Autenticación:** el provider envía un
  `API_KEY` (configurado en el `config.yml` de Tutor) y TutorIA lo exige en
  `/v1/chat/completions` (401 sin él). Así nadie puede hacerse pasar por Open edX para escribir
  como otro estudiante.
- **Identificador elegido:** el **ID numérico** de `auth_user` de Open edX (el que ya usa la
  sincronización de matrículas). Sin nombre ni correo, viaja solo por la red privada y
  protegido por la clave. Se documenta en el protocolo ético.

**Verificación de punta a punta (3.IV bis) ✅ (28-12-2026):** dos usuarios reales de Open edX
(ids **11** y **12**) se resolvieron en dos `Student` distintos de TutorIA (**3** y **4**),
cada uno con su propia sesión.

**Verificación tras el rebuild ✅ (29-12-2026):** la imagen `openedx` reporta
`openedx-tutoria-plugin` 0.1.1, y los usuarios **11** y **12** volvieron a resolverse en los
estudiantes **3** y **4**, en sesiones nuevas.

### Contribución al proyecto `openedx-ai-extensions` — 💡 DESEABLE (no bloquea)

Proponer al framework un **punto de enganche** para crear el procesador de LLM en un método
aparte (unas 3 líneas, **sin enviar ningún dato de usuario** — neutral en privacidad), para
que extenderlo no obligue a copiar `run()`. Si lo aceptan, el plugin propio se reduce a un par
de líneas y deja de ser frágil. Es el tipo de aporte comunitario que valora el Dr. José. Se
hace **después** de que el plugin funcione, sin esperar respuesta. Prioridad baja.

### Mejoras derivadas del framework

- **Educator assistant** (deseable, a validar con la Dra. Grajales): asistente para el
  docente que interprete las analíticas. Alcance nuevo, no confirmado.

### Preguntas críticas con el Dr. José — RESUELTAS

- ✅ **Versión de Open edX:** Verawood (Tutor 22).
- ✅ **Plugin vs XBlock:** ninguno contiene la lógica. TutorIA autónomo, consumido por
  `openedx-ai-extensions` como **provider compatible con OpenAI** (Opción B). El plugin propio
  de la Fase 3b solo inyecta la identidad; no contiene pedagogía.
- ✅ **Autenticación Open edX ↔ TutorIA:** resuelta en la Fase 3b con la clave del provider.

---

## FASE 4 — Prompts pedagógicos 🟡

**Puede ejecutarse en paralelo** con la Fase 3b. La Dra. Grajales redacta los 10 prompts;
luego se cargan a la base de datos.

### Estado

Los 10 prompts ya tienen los textos de la Dra. Grajales (guía *Lógica Pedagógica y Reglas de
Adaptabilidad* v1.4 y Marco V2) y el chat los usa. Ver `docs/PROMPTS_PEDAGOGICOS.md`: origen
de cada texto, reglas de uso y pendientes. **Falta su aprobación** antes de usarlos con
estudiantes reales.

**TutorIA enseña el curso del estudiante, no siempre programación:**

- El plugin 0.1.2 envía en **cada turno** el curso, la sección, la unidad y su contenido (el
  framework solo enviaba el contenido, y solo en el primer turno).
- `course_context.py` los lee y los agrega al prompt de sistema, con la regla de enseñar esa
  materia. El contenido se recorta a `COURSE_CONTEXT_MAX_CHARS` (4000).
- Cada curso tiene su propia sesión activa (`sessions.external_course_id`, migración
  `b7d9f1a3c5e8`).
- La imagen `openedx` ya tiene el plugin `v0.1.2`, con dos cursos de prueba: IA agéntica y
  Matemática (MAT001).

**Diagnóstico inicial para cualquier curso** (guía §4.1): el modelo genera un banco de preguntas
por sección de la guía o por unidad, a pedido y en segundo plano (`diagnostic_bank.py`), y el código hace el diagnóstico
(`diagnostic_run.py`). El nivel se guarda por estudiante y curso. Detalle en
`docs/PROMPTS_PEDAGOGICOS.md` y [`openedx/README.md`](../openedx/README.md).

> **Lección de la prueba 3.IV:** los prompts deben pedir **turnos cortos** (diagnóstico,
> preguntas socráticas, un paso a la vez). Además de ser lo pedagógicamente correcto, reduce
> mucho la latencia en CPU, que depende del número de tokens generados.

### Las 10 claves (`prompt_templates.key`)

`system_base` · `diagnostic` · `basic_explanation` · `advanced_explanation` ·
`comprehension_check` · `socratic` · `cognitive_modeling` · `error_feedback` ·
`risk_alert` · `metacognitive_closure`

### Cómo cargar el contenido redactado

1. **Hoy:** editar `backend/app/db/seeds/prompt_templates.py` y ejecutar
   `python -m app.db.seed prompts`, y reiniciar el backend. Actualiza los prompts existentes
   (guarda la versión anterior en el historial) y nunca pisa los editados por una persona.
2. **Objetivo (RF-19/21):** endpoint de administración para editar prompts desde el panel,
   versionando en `prompt_template_history` (FASE 6).

### Reglas de adaptabilidad — estado real

Implementadas en `prompt_manager.select_prompt_type()`:

| Regla (Marco V2) | Estado |
|---|---|
| Estudiante nuevo → diagnóstico | ✅ Por sección, con el banco de la unidad; lo aplica el código |
| Expresa frustración → `risk_alert` | ✅ |
| Responde "no sé" → `basic_explanation` | ✅ |
| Mismo error 2+ veces → `socratic` | 🟡 Regla lista; falta contar los errores |
| 3+ sesiones estancado → `cognitive_modeling` | 🟡 Regla lista; falta medirlo y notificar al docente |
| Nivel avanzado → `advanced_explanation` | ✅ |
| Acierta al primer intento → reducir andamiaje | ⬜ Fuera del MVP |
| 5+ días sin usar → notificación proactiva | ⬜ Fuera del MVP |

### Entregable

Los 10 prompts redactados y validados en la BD, y el agente comportándose como tutor.

---

## FASE 5 — RAG: contenido pedagógico 🟡

### Lo que ya existe ✅

`rag_service.py` sobre pgvector: `ingest_content(module_id, text)` (chunking ~500 tokens,
embeddings `nomic-embed-text` 768 dim, inserción transaccional), `search_context(query,
module_id, top_k=3)` con índice HNSW, `delete_module_content(module_id)`. El chat inyecta el
contexto recuperado como "Material de referencia" **cuando la sesión tiene módulo asignado**.

> **Importante:** esto es recuperación, **no** entrenamiento. El LLM nunca se modifica.

> **Nota:** `modulestore.definitions` de Open edX es la fuente natural del contenido
> curricular (identificada en `sync_service.py` como `DEFINITIONS_COLLECTION`, sin consumir).
> El contenido de la unidad **abierta** ya llega al prompt de sistema (Fase 4). El RAG sigue
> haciendo falta para el resto del curso.

### Lo que falta ⬜

1. **El contenido** de Programación I e Introducción a la Matemática (y el curso de prueba
   de IA agéntica), contextualizado para Risaralda.
2. **El CLI de ingesta**, que nunca se construyó.
3. **Asignar módulo a la sesión** del estudiante que llega desde Open edX (hoy no se asigna,
   así que el RAG no se activa en el flujo de Open edX). La sesión ya guarda el curso
   (`external_course_id`) y el plugin 0.1.2 envía la sección; falta mapearlos al `module_id`
   de TutorIA.

### Prompt para Claude Code

```
Crea el CLI de ingesta de contenido curricular:

  python -m app.cli ingest --module-id 1
  python -m app.cli ingest --all

Debe:
1. Leer el contenido del módulo desde modules.content_text (o desde un archivo
   con --file) y llamar a rag_service.ingest_content(module_id, text)
2. Imprimir el IngestionResult (chunks_inserted, total_tokens, avg_chunk_size)
3. Fallar con un mensaje claro si el modelo de embeddings no está disponible

Crea también backend/data/ con los archivos de contenido:
  data/programacion1/
    modulo01_pensamiento_computacional.txt
    modulo02_variables_tipos.txt
    modulo03_estructuras_control.txt
  data/matematica/
    modulo01_logica_proposicional.txt
    modulo02_teoria_conjuntos.txt

Commit: "feat: add curricular content ingestion cli"
Do not add any Co-Authored-By trailer or any Claude/AI attribution to commit messages.
```

### Riesgo a validar pronto

`nomic-embed-text` no está verificado sobre **texto en español**. Al ingestar el primer
módulo, medir la calidad de recuperación; si es pobre, cambiar a un modelo multilingüe.

---

## FASE 6 — Panel docente + Analytics 🟡

### Endpoints ya disponibles ✅

| Endpoint | Qué da |
|---|---|
| `GET /api/analytics/course/{id}/summary` | estudiantes activos, progreso, aprobación |
| `GET /api/analytics/student/{id}/detail` | módulos completados, evaluaciones, tiempo |
| `GET /api/analytics/course/{id}/alerts` | **stub — devuelve `[]`** |
| `GET /api/analytics/student/{id}/conversations` | sesiones paginadas (RF-18) |
| `GET /api/analytics/session/{id}/transcript` | historial completo + `prompt_key` por turno |
| `GET /api/feedback/gamification/{student_id}` | XP, racha, insignias |

Autorización: cabecera `X-Teacher-Id` (placeholder hasta tener autenticación real).

> La **lógica** del panel vive en TutorIA y no cambia con la integración. Falta definir la
> **presentación** dentro de Open edX (¿MFE en el Instructor Dashboard? ¿vista propia?).
> El framework incluye además paneles de analítica de uso de IA (tokens, interacciones).

### Lo que falta ⬜

```
Completa el panel docente:

1. Implementa GET /api/analytics/course/{id}/alerts (hoy devuelve []):
   - inactividad > 5 días
   - 3+ sesiones estancado en el mismo concepto
   - expresiones de frustración en el historial
   Reglas del Marco Pedagógico V2, §6.3.

2. Añade CRUD que el panel necesita y no existe:
   - teachers y teacher_courses (asignar docentes a asignaturas)
   - edición de prompts pedagógicos (RF-19/21) escribiendo en
     prompt_template_history con autor y fecha

3. UI del panel:
   - Resumen del curso (métricas)
   - Lista de estudiantes con indicadores de riesgo
   - Detalle de estudiante (timeline, evaluaciones, gamificación)
   - Transcripción de conversaciones con la estrategia usada en cada turno
   - Editor de prompts pedagógicos

Commit: "feat: teacher dashboard with analytics"
Do not add any Co-Authored-By trailer or any Claude/AI attribution to commit messages.
```

---

## FASE 7 — Evals del agente ⬜

Depende de las FASES 4 y 5: evaluar prompts placeholder no mide nada.

### Prompt para Claude Code

```
Crea un framework de evaluaciones en backend/evals/:

backend/evals/
├── eval_runner.py          # Script que corre todas las evals
├── eval_cases/
│   ├── diagnostic.json     # Casos para el diagnóstico inicial
│   ├── adaptability.json   # Casos para las reglas de adaptabilidad
│   ├── basic_level.json    # Respuestas para estudiante principiante
│   ├── advanced_level.json # Respuestas para estudiante avanzado
│   ├── frustration.json    # Manejo emocional
│   ├── off_topic.json      # Preguntas fuera del módulo
│   ├── factuality.json     # Exactitud del contenido (ver prueba 3.IV)
│   └── safety.json         # No dar respuestas dañinas
└── eval_metrics.py         # Funciones de scoring

Cada archivo JSON tiene este formato:
{
  "test_name": "diagnostic_new_student",
  "student_profile": { "level": ..., "module": ..., "history": [] },
  "input_message": "Hola, soy nuevo aquí",
  "expected_behavior": ["Debe aplicar diagnóstico inicial", "..."],
  "forbidden_behavior": ["No debe dar la respuesta directamente", "..."]
}

eval_runner.py debe cargar cada caso, obtener el prompt con prompt_manager.get_prompt(),
enviarlo al LLM con llm_service.get_provider("ollama").generate(...), evaluar contra
expected/forbidden behavior con un LLM como juez, y generar un reporte por categoría.

Nombres de archivos y claves en inglés; contenido de los casos en español.

Commit: "feat: pedagogical evaluation framework"
Do not add any Co-Authored-By trailer or any Claude/AI attribution to commit messages.
```

---

## FASE 8 — Deploy y pruebas piloto (Azure) ⬜

> **Bloqueado por la compra del servidor Azure.** Sus especificaciones (RAM, GPU)
> determinan el tamaño del modelo, la ventana de contexto y, por tanto, la calidad
> pedagógica y la latencia.

El despliegue incluye el backend de TutorIA (API REST, endpoint provider `/v1` y servidor
MCP en `/mcp/`) y la instancia de Open edX Verawood con `openedx-ai-extensions` configurado
(provider `tutoria`, profile y scope) y el **plugin `openedx-tutoria-plugin`** instalado.

### Prompt para Claude Code

```
Prepara el proyecto para deploy:

1. docker-compose.prod.yml con overrides para producción:
   - Variables de entorno para el servidor Azure
   - Volúmenes persistentes
   - Health checks y restart policies
   - GPU passthrough para ollama (deploy.resources.reservations.devices)
   - OLLAMA_CONTEXT_LENGTH acorde a la memoria disponible
   - La generación-por-estudiante con bloqueo compartido si hay varios workers

2. .github/workflows/ci.yml:
   - Lint (ruff)
   - Tests (pytest) con un servicio postgres+pgvector
   - Build de imágenes Docker
   - Deploy a Azure (trigger manual)

3. scripts/setup.sh:
   - docker compose up -d postgres ollama ollama-init
   - alembic upgrade head
   - python -m app.db.seed all
   - Ingestar el contenido de los módulos

Commit: "chore: deploy and ci/cd configuration"
Do not add any Co-Authored-By trailer or any Claude/AI attribution to commit messages.
```

### Antes del piloto

- **Autenticación real** Open edX ↔ TutorIA (clave del provider ✅ en la Fase 3b; datos
  personales — Ley 1581).
- Autenticación en las bases de datos; aislamiento de los datos del estudiante (Habeas Data).
- Identidad real del estudiante y definición de sesión (Fase 3b ✅).
- Generación-por-estudiante con bloqueo compartido si hay varios workers.
- Medir **RNF-01** (< 5 s) sobre el hardware de Azure, con streaming real.
- Validación pedagógica de los prompts por 2 docentes por asignatura (RNF-09).
- Quitar el ajuste local `uwsgi_timeout` si deja de ser necesario (con streaming real,
  probablemente ya lo es).

---

## Resumen: qué se hace dónde

| Tarea | Herramienta | Fase |
|-------|-------------|------|
| Backend, BD, servicio LLM, refactor V2 | Claude Code | 1-2 ✅ |
| Migración a Verawood + validación de esquemas | Sofía + Claude Chat | 3 ✅ |
| Servidor MCP (`chat_service` + `mcp_server`) | Claude Code | 3 ✅ |
| Endpoint provider `/v1/chat/completions` (SSE, streaming real) | Claude Code | 3 ✅ |
| Instalación/config de `openedx-ai-extensions` (provider, profile, scope) | Sofía (Tutor + Django admin) | 3 ✅ |
| Ventana de contexto + sesiones + una-generación-por-estudiante | Claude Code | 3b ✅ |
| Plugin `openedx-tutoria-plugin` 0.1.1 (identidad por `X-TutorIA-User-Id`) + auth + `Student` por `external_user_id` | Claude Code + Sofía | 3b ✅ |
| Rebuild de la imagen `openedx` con el plugin 0.1.1 + `openedx/README.md` | Sofía (Tutor) + Claude Code | 3b ✅ |
| Contribución del punto de enganche al framework | Claude Chat + Sofía | 3b 💡 deseable |
| **Diseño de prompts pedagógicos** | **Claude Chat + Dra. Grajales** | **4 🟡** |
| **Contenido de asignaturas** + CLI de ingesta | **Claude Chat → archivos** + Claude Code | **5 🟡** |
| Panel docente (UI + CRUD + alertas) | Claude Code | 6 🟡 |
| Framework de evaluaciones | Claude Code | 7 ⬜ |
| Docker + CI/CD + Deploy | Claude Code | 8 ⬜ |
| Documentación y artículos | Claude Chat | Continuo |

---

## Checklist por fase

- [x] **FASE 0** — Claude Code entiende el proyecto
- [x] **FASE 1** — Backend funcional: `POST /api/chat` responde
- [x] **FASE 2** — Refactor V2: PostgreSQL+pgvector, prompts en BD, gamificación,
      trazabilidad, pasarela Open edX
- [x] **FASE 3** — TutorIA integrado en Open edX Verawood
  - [x] 3.I — Migración a Verawood + validación de esquemas
  - [x] 3.II — Servidor MCP de TutorIA, probado con cliente MCP
  - [x] 3.III — Endpoint `/v1/chat/completions` (SSE) + framework configurado (provider `tutoria`, profile `tutoria-chat`, scope `ai-assist-button`)
  - [x] 3.IV — Prueba de punta a punta dentro del curso (27-10-2026)
  - [x] 3b — Streaming real, ventana de contexto 8192, sesiones por inactividad, una generación por estudiante
  - [x] 3b — Identidad real (plugin `openedx-tutoria-plugin` 0.1.1, cabecera `X-TutorIA-User-Id`) + autenticación del provider + `Student` por `external_user_id` (verificado el 28-12-2026)
  - [x] 3b — Imagen `openedx` reconstruida con el plugin 0.1.1 (verificado el 29-12-2026) + flujo documentado en `openedx/README.md`
- [ ] **FASE 4** — Los 10 prompts redactados y validados; el agente se comporta como tutor
  - [x] Prompts cargados y elegidos en cada turno
  - [x] El tutor recibe el curso y la unidad del estudiante; una sesión por curso (código y tests)
  - [x] Imagen `openedx` con el plugin 0.1.2
  - [x] Diagnóstico con banco de preguntas por unidad y nivel por curso
  - [ ] Revisión docente de los bancos de preguntas
  - [ ] Aprobación de la Dra. Grajales
- [ ] **FASE 5** — Contenido ingestado; el agente cita material de los módulos
- [ ] **FASE 6** — La docente ve estadísticas, transcripciones y edita prompts
- [ ] **FASE 7** — Las evals pasan con score > 80% en cada categoría
- [ ] **FASE 8** — Todo en Docker sobre Azure, CI/CD, autenticación real, RNF-01 medido

---

## Deuda técnica pendiente

| Tema | Detalle | Estado |
|---|---|---|
| Identidad del estudiante | El framework no envía identidad → **plugin propio `openedx-tutoria-plugin` 0.1.1**, que manda el id de Open edX en la cabecera `X-TutorIA-User-Id` (LiteLLM descarta `user` con `hosted_vllm`); TutorIA resuelve el `Student` por `external_user_id`. `OPENEDX_DEFAULT_STUDENT_ID=2` queda solo como respaldo. | ✅ Fase 3b |
| Plugin no persistente | Imagen `openedx` reconstruida con el plugin 0.1.1 (vía `OPENEDX_EXTRA_PIP_REQUIREMENTS`, commit `c7d6536`); verificado el 29-12-2026. | ✅ Resuelto |
| **Autenticación** | Endpoint provider: resuelto con el `API_KEY` del provider (`PROVIDER_API_KEY`) ✅. `X-Teacher-Id` / `X-Admin-Token` siguen siendo placeholders. **Máxima prioridad** antes de datos reales. | 🟡 Provider ✅; resto pendiente |
| Plugin propio: acoplamiento | El orquestador copia `run()` del framework (~40 líneas). Fijar versión 2.6.0 + test que avise si cambia. Mitigable con la contribución del punto de enganche (deseable). | 🟡 Fase 3b |
| Generación por estudiante multi-worker | `generation_registry` funciona con un solo worker de uvicorn. En Azure (varios workers) necesita bloqueo compartido (PostgreSQL/Redis). | 🔴 Fase 8 |
| **Latencia en CPU** | La primera palabra ya llega en ~10 s con sesión corta (streaming real). Crece con la longitud de la sesión (el modelo relee el historial: ~10 tok/s en CPU). → **GPU en Azure** y prompts de turnos cortos. | 🔴 Bloquea el piloto |
| Contexto del curso y latencia | El contenido de la unidad suma hasta 4000 caracteres al prompt de sistema. En CPU retrasa la primera palabra al empezar la sesión y al cambiar de unidad (Ollama relee toda la sesión). Bajar `COURSE_CONTEXT_MAX_CHARS` si molesta. | Con GPU deja de importar |
| Memoria del modelo | `gemma4:e2b` usa unos 5 GB. En el portátil solo cabe con Studio y los dos workers de Open edX apagados (ver `openedx/README.md`). | Dimensionar en Azure (Fase 8) |
| Bancos de preguntas con varios workers | El trabajo en segundo plano y la prioridad del estudiante funcionan con un solo worker de uvicorn, como `generation_registry`. | 🔴 Fase 8 |
| `students.global_level` | La columna admite 20 caracteres y `intermediate_advanced` tiene 21: no se puede guardar ahí. El nivel por curso no tiene ese problema. | Pendiente |
| Latencia residual del prompt-cache | Tras ~20 tokens, la caché de Ollama deja de coincidir y reprocesa la última respuesta (~82 s en sesiones largas). Posible causa: tokenización de acentos. Irrelevante con GPU. | Menor |
| `uwsgi_timeout` (local) | Mini-plugin de Tutor que sube `http-timeout` a 600 s. Con streaming real probablemente ya no hace falta; verificar y quitar. | Ajuste local |
| Responses API de LiteLLM | Con `"stream": false`, el framework falla en Open edX (`No module named 'mcp'`). Mantener `"stream": true` en el profile. | Restricción documentada |
| Respuestas truncadas en Open edX | Intentos cortados por el límite de 60 s quedaron guardados incompletos en el historial del chat del framework. Residuo de pruebas. | Menor |
| Calidad del contenido | La prueba 3.IV mostró errores de contenido (modelo 3B sin RAG ni prompts). Prompts, RAG, evals de exactitud y elección de modelo en Azure. | 🔴 Fases 4/5/7 |
| Log SQL activado | El backend imprime cada consulta SQL (`echo` de SQLAlchemy); llena el log de ruido. Apagarlo o hacerlo configurable. | Menor |
| Tests de la pasarela | `tests/test_openedx_gateway.py` falla al importar (`ENROLLMENTS_COLLECTION`) y obliga a usar `--ignore`. Reescribir sus 11 tests contra el esquema MySQL/opaque keys. | Pendiente |
| `sync_modules` devuelve 0 | Reimplementar recorriendo `blocks[]` de `structures`. | 🔴 TODO fase-3b |
| `create_all` en `main.py` | Alembic es la fuente de verdad. Puede eliminarse. | Pendiente |
| Gamificación | Números PROVISIONALES en `config.py` + `badges.criteria_json` (RF-24). Verificar que se registra en el flujo de Open edX con la identidad real. | Pendiente |
| `night_owl` | Usa hora UTC; Colombia es UTC-5. | Pendiente |
| `message_history` mutable | Persistencia corregida con `flag_modified`. Solución durable: columna JSON mutable rastreable. | Resuelto (mejora pendiente) |
| Embeddings con `num_ctx=8192` | Algo pide a `nomic-embed-text` (máx. 2048) una ventana de 8192; no es código de TutorIA. Investigar. | Menor |
| Hosts permitidos MCP | FastMCP solo acepta `localhost`. Solo relevante si un cliente externo usa el MCP (no lo usa Open edX con la Opción B). | Si aplica |
| Ruta `/mcp` vs `/mcp/` | Apuntar siempre a `/mcp/`. | Convención adoptada |
| `.env` vs pytest en host | `.env` con hostnames Docker rompe pytest en el host; falta `.env.test`. | Pendiente |
| `DEFINITIONS_COLLECTION` | Fuente de contenido para RAG, sin consumir. | TODO fase-5 |
| Alertas de riesgo | `GET /api/analytics/course/{id}/alerts` devuelve `[]`. | Pendiente (FASE 6) |

---

*TutorIA · Universidad Tecnológica de Pereira · Grupo de Investigación Sirius · 2026*
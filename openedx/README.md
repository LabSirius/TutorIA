# Integración con Open edX

TutorIA se usa dentro de los cursos de Open edX (Verawood) como **provider compatible con
OpenAI** del framework `openedx-ai-extensions`. La pedagogía vive en el backend de TutorIA;
Open edX solo pone la interfaz del chat. Detalle completo en
[`docs/PLAN_DESARROLLO_TUTORIA.md`](../docs/PLAN_DESARROLLO_TUTORIA.md) (FASE 3).

## Flujo

1. El estudiante, dentro de una unidad del curso, pulsa **"Abrir TutorIA"**.
2. `openedx-ai-extensions` 2.6.0 ejecuta el profile `tutoria-chat`.
3. Su orquestador es el de `openedx-tutoria-plugin` 0.1.2, que añade el id del usuario de
   Open edX en la cabecera `X-TutorIA-User-Id` y, en cada turno, el curso y la unidad abierta
   en un mensaje de sistema.
4. LiteLLM (provider `hosted_vllm`) llama a `POST /v1/chat/completions` de TutorIA con la
   clave del provider.
5. TutorIA identifica al estudiante y el curso, elige la estrategia pedagógica y genera con
   Ollama.
6. La respuesta vuelve al chat del curso **en streaming**, token por token.

```mermaid
flowchart LR
    A[Estudiante en el curso] -->|Abrir TutorIA| B[openedx-ai-extensions 2.6.0]
    B --> C[openedx-tutoria-plugin 0.1.2<br/>X-TutorIA-User-Id + curso]
    C --> D[LiteLLM<br/>hosted_vllm]
    D -->|POST /v1/chat/completions<br/>Authorization: Bearer| E[Backend TutorIA]
    E --> F[Ollama]
    F -->|tokens| E
    E -->|SSE| A
```

Ningún dato sale de la infraestructura del proyecto.

## Identidad del estudiante

TutorIA toma el id de Open edX (`auth_user.id`) en este orden:

1. Cabecera `X-TutorIA-User-Id` (la envía el plugin).
2. Campo `user` del cuerpo de la petición.
3. Si no hay ninguno: `OPENEDX_DEFAULT_STUDENT_ID` de `backend/.env` (solo un respaldo para
   pruebas manuales).

Con ese id, TutorIA busca el `Student` por `external_user_id` y, si no existe, lo crea (el
nombre y el correo se leen de Open edX la primera vez).

**Abrir el chat no crea nada:** al abrirlo, el framework envía una petición sin mensaje del
estudiante (solo mensajes de sistema), y TutorIA responde únicamente el saludo de
bienvenida, sin llamar al modelo ni tocar la base de datos. El
`Student` y la sesión se crean con el **primer mensaje real**. La sesión continúa mientras
esté activa y se cierra tras `SESSION_INACTIVITY_MINUTES` sin actividad.

> Por qué una cabecera y no el campo `user` de OpenAI: LiteLLM descarta `user` con el
> provider `hosted_vllm`, así que nunca llegaba a TutorIA.

## Curso del estudiante

TutorIA enseña la materia del curso en el que está el estudiante. Lee el curso de los mensajes
de sistema (`backend/app/services/course_context.py`), en dos formatos:

| Origen | Formato | Cuándo llega | Qué trae |
|---|---|---|---|
| Plugin 0.1.2 | JSON con la clave `tutoria_course` | En todos los turnos | Nombres del curso, la sección, la subsección y la unidad, y el contenido de la unidad |
| Framework 2.6.0 sin ese plugin | Texto de un diccionario de Python | Solo en el primer turno | Id del curso, y nombre y contenido de la unidad |

Cualquier otro mensaje de sistema se ignora. Con el curso, TutorIA:

- Agrega al final del prompt de sistema el curso, la sección, la unidad y su contenido, con la
  regla de enseñar la materia de ese curso. El contenido se marca como material de referencia,
  no como instrucciones, y se recorta a `COURSE_CONTEXT_MAX_CHARS` caracteres (4000).
- Usa la sección como módulo (`nombre_modulo`). Si la sección, la subsección o la unidad se
  llama igual que una unidad de la guía de la Dra. Grajales, usa sus datos.
- Mantiene **una sesión activa por curso** (`sessions.external_course_id`). Si la petición no
  trae curso, continúa la última sesión del estudiante.

## Diagnóstico inicial

Las preguntas salen de un **banco** generado por el modelo local y revisado por él mismo en
llamadas separadas. Si la sección está en la guía de la Dra. Grajales, hay un banco por curso y
sección, a partir de los errores y objetivos de la guía. Si no, hay uno por unidad, a partir de
su contenido. El código hace las
preguntas y lee las respuestas; el modelo no interviene hasta que termina el diagnóstico.

1. Cuando alguien **abre el chat en una unidad**, TutorIA pide su banco si no existe. Cambiar el
   contenido de la unidad crea un banco nuevo, salvo en las secciones de la guía. No se generan
   bancos para las demás unidades.
2. Un solo trabajo a la vez los genera en segundo plano. Se detiene mientras TutorIA responde a
   un estudiante y continúa cuando pasan 2 minutos sin mensajes (así la conversación
   conserva la caché de Ollama: sin ella, la primera palabra tarda unos 65 s, no 10-14 s).
3. Mientras el banco no está listo, TutorIA responde normalmente. El diagnóstico se ofrece en un
   turno posterior, una vez por estudiante y sección.
4. El resultado y el nivel se guardan por estudiante y curso (`course_diagnostics`).

Estado de los bancos:

```bash
docker exec tutoria_postgres psql -U tutoria -d tutoria -c \
  "select id, coalesce(names->>'unit_name', names->>'section_name') as tema, status, source, validated,
          jsonb_array_length(questions) as preguntas, finished_at - started_at as tiempo
     from diagnostic_banks order by id;"
```

| `status` | Significado |
|---|---|
| `pending` / `running` | En espera / generándose. Si el backend se reinicia, vuelve a empezar |
| `ready` | Listo: entre 2 y 4 preguntas |
| `failed` | Quedaron menos de 2 preguntas válidas. `detail` dice qué se rechazó |
| `skipped` | La unidad tiene menos de 300 caracteres de texto, sin contar sus ejercicios |

Para generar un banco otra vez, borra su fila y abre el chat en esa unidad o sección:
`delete from diagnostic_banks where id = <id>;`

## Autenticación

El `API_KEY` del provider en el `config.yml` de Tutor debe ser **igual** a
`PROVIDER_API_KEY` en `backend/.env`. Con `PROVIDER_API_KEY` definido, TutorIA rechaza con
**401** toda petición sin `Authorization: Bearer <clave>` válida. Vacío, el endpoint queda
abierto: solo para desarrollo local.

Las claves nunca se escriben en el repositorio.

## Configuración

Requisitos: Tutor con `openedx-ai-extensions` instalado (ver FASE 3.III del plan) y el
backend de TutorIA en la red `tutor_local_default` (lo hace `docker-compose.yml`).

**1. Provider y plugin** en `$(tutor config printroot)/config.yml`:

```yaml
AI_EXTENSIONS:
  tutoria:
    API_BASE: http://tutoria_backend:8000/v1
    API_KEY: <PROVIDER_API_KEY>
    MODEL: hosted_vllm/tutoria
OPENEDX_EXTRA_PIP_REQUIREMENTS:
- git+https://github.com/LabSirius/openedx-tutoria-plugin.git@v0.1.2
```

El plugin es un paquete Python simple (no es app de Django ni plugin de Tutor), fijado a una
versión. Para que quede dentro de la imagen:

```bash
tutor config save
tutor images build openedx
tutor local start -d
```

**2. Profile** (Django admin → *Open edX AI Extensions* → AI workflow profiles): slug
`tutoria-chat`, base `examples/openai/chat.json`, content patch:

```json
{
  "orchestrator_class": "openedx_tutoria.orchestrators.TutorIAChatOrchestrator",
  "processor_config": { "LLMProcessor": { "provider": "tutoria", "stream": true } },
  "actuator_config": { "UIComponents": {
    "request":  { "config": { "buttonText": "Abrir TutorIA", "customMessage": "Habla con tu tutor" } },
    "response": { "config": { "customMessage": "TutorIA" } } } }
}
```

`"stream": true` es obligatorio: con `false` el framework usa la *Responses API* de LiteLLM,
que falla dentro de Open edX (`No module named 'mcp'`).

**3. Scope:** profile `tutoria-chat`, service variant `lms`, course
`course-v1:UTP+V001+2026_07_V1`, UI slot `ai-assist-button`, sin location regex, habilitado.

## Memoria en el portátil de desarrollo

`gemma4:e2b` usa unos 5 GB y Docker tiene 8,7 GB, así que no cabe con todo Open edX encendido:
Linux cierra el modelo por falta de memoria. Estos tres contenedores pueden quedar apagados
mientras se prueba el chat:

| Contenedor | Para qué sirve | Qué falta si está apagado |
|---|---|---|
| `tutor_local-cms-1` | Studio | No se pueden editar cursos |
| `tutor_local-cms-worker-1` | Tareas de Studio | No se publican los cambios de los cursos |
| `tutor_local-lms-worker-1` | Tareas del LMS (correos, notas) | Quedan en espera hasta encenderlo |

Los estudiantes pueden abrir el curso y usar el chat sin ellos.

```bash
# Apagarlos
docker stop tutor_local-cms-1 tutor_local-cms-worker-1 tutor_local-lms-worker-1

# Encenderlos de nuevo, por ejemplo para editar un curso. Antes, libera la memoria del modelo
docker exec tutoria_ollama ollama stop gemma4:e2b
docker start tutor_local-cms-1 tutor_local-cms-worker-1 tutor_local-lms-worker-1
```

`tutor local start -d` también los enciende: después, apágalos otra vez antes de usar el chat.

## Verificación con dos usuarios

1. El plugin está en la imagen:
   ```bash
   tutor local exec lms pip show openedx-tutoria-plugin   # Version: 0.1.2
   ```
2. Entra al curso con el usuario A, pulsa "Abrir TutorIA" y envía un mensaje. Repite con el
   usuario B (en otra sesión del navegador).
3. Cada usuario de Open edX debe tener su propio `Student` y su propia sesión:
   ```bash
   docker exec tutoria_postgres psql -U tutoria -d tutoria -c \
     "select s.id, s.external_user_id, count(x.id) as sesiones
        from students s left join sessions x on x.student_id = s.id
       where s.external_user_id is not null group by s.id order by s.id;"
   ```
4. Sin la clave, el endpoint responde 401:
   ```bash
   curl -s -o /dev/null -w "%{http_code}\n" -X POST http://localhost:8000/v1/chat/completions \
     -H "Content-Type: application/json" \
     -d '{"model":"tutoria","messages":[{"role":"user","content":"Hola"}]}'   # 401
   ```
   Con `-H "Authorization: Bearer <PROVIDER_API_KEY>"` responde 200.
5. Con un mismo usuario, escribe en dos cursos distintos. Cada curso debe tener su propia
   sesión:
   ```bash
   docker exec tutoria_postgres psql -U tutoria -d tutoria -c \
     "select id, student_id, external_course_id, status from sessions order by id desc limit 5;"
   ```

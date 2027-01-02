import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import settings
from app.db.database import Base, engine
from app.gateways.openedx_gateway.sync_service import sync_service
from app.mcp_server.server import mcp
from app.routers import admin, analytics, chat, feedback, openai_compat, sessions, students
from app.services import prompt_manager
from app.services.diagnostic_bank import bank_worker
from app.services.embedding_client import EmbeddingModelUnavailableError
from app.services.rag_service import embedding_client
from app.services.router_service import request_router

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # TODO(tech-debt): remove this create_all bootstrap. Alembic migrations are
    # the single source of truth for the schema going forward. This line
    # predates the move to Alembic + PostgreSQL and must be deleted once app
    # startup no longer relies on it (it cannot create the pgvector HNSW index
    # or the vector extension anyway).
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    # Startup check: the RAG pipeline needs the embedding model pulled in Ollama.
    try:
        await embedding_client.verify_available()
        logger.info("Embedding model '%s' is available.", settings.embedding_model)
    except EmbeddingModelUnavailableError as exc:
        if settings.require_embedding_model:
            raise
        logger.warning(
            "RAG embedding model unavailable at startup: %s "
            "Continuing because REQUIRE_EMBEDDING_MODEL is false; RAG requests "
            "will fail until the model is pulled (ollama pull %s).",
            exc, settings.embedding_model,
        )

    # Warm the pedagogical prompt cache from the database (RF-21).
    count = await prompt_manager.warm_cache()
    if count == 0:
        logger.warning(
            "No active prompt templates found. Seed them with: "
            "python -m app.db.seed prompts"
        )

    # LLM provider routing (RF-23): today always local Ollama.
    logger.info(
        "%s initialized (provider routing active; default: ollama).",
        type(request_router).__name__,
    )

    if not settings.provider_api_key:
        logger.warning(
            "PROVIDER_API_KEY is empty: POST /v1/chat/completions accepts requests "
            "without authentication. Set it outside local development."
        )

    # Open edX -> PostgreSQL sync scheduler (RF-22). Disabled by default so the
    # app never depends on Open edX being reachable to start.
    scheduler = None
    if settings.openedx_sync_enabled:
        from apscheduler.schedulers.asyncio import AsyncIOScheduler

        scheduler = AsyncIOScheduler()
        scheduler.add_job(
            sync_service.sync_all,
            "interval",
            hours=settings.openedx_sync_interval_hours,
            id="openedx_sync",
            replace_existing=True,
        )
        scheduler.start()
        logger.info(
            "Open edX sync scheduler ENABLED (every %d h).",
            settings.openedx_sync_interval_hours,
        )
    else:
        logger.info(
            "Open edX sync scheduler DISABLED (set OPENEDX_SYNC_ENABLED=true to enable)."
        )
    app.state.scheduler = scheduler

    # Generates the diagnostic question banks the chats ask for, in the background.
    bank_job = asyncio.create_task(bank_worker.run())

    # MCP streamable-HTTP session manager (Fase 3.II). FastAPI does not run the
    # lifespan of mounted sub-apps, so /mcp only works while this is running.
    async with mcp.session_manager.run():
        logger.info("MCP server mounted at /mcp (streamable HTTP).")
        yield

    # A bank left halfway is generated again at the next start.
    bank_job.cancel()
    await asyncio.wait({bank_job})
    if scheduler is not None:
        scheduler.shutdown(wait=False)
    await engine.dispose()


app = FastAPI(
    title="TutorIA API",
    description="AI-powered virtual tutor for rural higher education in Risaralda, Colombia",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(chat.router)
app.include_router(sessions.router)
app.include_router(students.router)
app.include_router(feedback.router)
app.include_router(analytics.router)
app.include_router(admin.router)
# OpenAI-compatible provider for Open edX AI Extensions, at /v1/chat/completions.
app.include_router(openai_compat.router)

# MCP server (tool: chat_with_tutor). Creating the sub-app also creates the
# session manager that the lifespan above runs.
app.mount("/mcp", mcp.streamable_http_app())


@app.get("/health")
async def health_check():
    return {"status": "ok", "version": "0.1.0"}

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # LLM (Ollama, OpenAI-compatible interface)
    llm_base_url: str = "http://localhost:11434/v1"
    llm_api_key: str = "ollama"
    llm_model: str = "gemma4:e2b"
    llm_temperature: float = 0.7
    llm_max_tokens: int = 2048

    # Claude API — inert placeholders for a future phase (RF-23). Adding Claude
    # later is a config change, not a code change: set the key, flip the flag.
    claude_api_key: str | None = None
    claude_model: str = "claude-3-5-sonnet-20241022"
    use_classifier: bool = False

    # -- Gamification --------------------------------------------------------
    # PROVISIONAL VALUES — pending finalization with Dra. Grajales per RF-24.
    # These are placeholders to enable end-to-end system testing. Adjust before
    # the pilot. They live here (and in badges.criteria_json) precisely so the
    # numbers can change without touching gamification_service code.
    gamification_xp_per_message: int = 5              # PROVISIONAL
    gamification_xp_per_correct_answer: int = 15      # PROVISIONAL
    gamification_xp_per_module_completed: int = 100   # PROVISIONAL
    gamification_streak_hours_window: int = 36        # PROVISIONAL

    # Database — unified PostgreSQL with pgvector (relational data + vectors + prompts)
    database_url: str = "postgresql+asyncpg://tutoria:tutoria@localhost:5432/tutoria"

    # Embeddings (RAG). Uses Ollama's native API (/api/embeddings), which is a
    # different base URL than the OpenAI-compatible chat endpoint above.
    # nomic-embed-text produces 768-dim vectors, matching content_chunks.embedding.
    ollama_base_url: str = "http://localhost:11434"
    embedding_model: str = "nomic-embed-text"
    embedding_timeout: float = 30.0
    # When True, the app refuses to start unless the embedding model is available
    # in Ollama. Kept False in dev so the API (e.g. /docs) is reachable without
    # Ollama; set True in production so a misconfigured RAG stack fails loudly.
    require_embedding_model: bool = False

    # -- Open edX MongoDB gateway (RF-22) ------------------------------------
    # Left unset in dev when Open edX is not reachable; sync is off by default
    # so the app never depends on Open edX being up to start.
    openedx_mongo_url: str | None = None
    openedx_mongo_db: str | None = None
    openedx_sync_enabled: bool = False
    openedx_sync_interval_hours: int = 6

    # -- Open edX MySQL gateway (RF-22) --------------------------------------
    # Enrollments live in MySQL (student_courseenrollment), not MongoDB. Left
    # unset in dev; enrollment sync degrades gracefully when not configured.
    openedx_mysql_host: str | None = None
    openedx_mysql_port: int = 3306
    openedx_mysql_user: str | None = None
    openedx_mysql_password: str | None = None
    openedx_mysql_db: str | None = None

    # -- Open edX AI Extensions provider (OpenAI-compatible endpoint) --------
    # Student that /v1/chat/completions speaks for when the request carries no
    # integer `user` (the Open edX auth_user.id). Only for manual tests: Open
    # edX requests always carry the user, which maps to its own student.
    openedx_default_student_id: int = 1
    # Bearer token Open edX must send to /v1/chat/completions. Empty disables
    # the check (local dev only; a warning is logged at startup). Set it in
    # production.
    provider_api_key: str = ""
    # Characters of the open unit's content added to the system prompt. The
    # context window (OLLAMA_CONTEXT_LENGTH) also has to hold the whole session.
    course_context_max_chars: int = 4000

    # -- Sessions --------------------------------------------------------------
    # Transports that do not track sessions themselves (the Open edX provider
    # endpoint) continue the student's latest session only if its last activity
    # is this recent; otherwise it is closed and a new one starts.
    session_inactivity_minutes: int = 60

    # Token for the manual admin sync trigger.
    # TODO: replace with proper auth (Open edX JWT / IAM) in a later phase.
    admin_token: str | None = None

    # Application
    app_env: str = "development"
    app_debug: bool = True
    app_host: str = "0.0.0.0"
    app_port: int = 8000
    cors_origins: list[str] = ["http://localhost", "http://localhost:18000"]


settings = Settings()

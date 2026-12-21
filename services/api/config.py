"""
LicenTrace — Central Settings
--------------------------------------
ALL LLM model identifiers MUST be read from this module.
Never hard-code model names in service or agent code.
"""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # -------------------------------------------------------------------------
    # Database
    # -------------------------------------------------------------------------
    database_url: str = "postgresql+asyncpg://rguser:rgpass123@localhost:5433/regraph"
    sync_database_url: str = "postgresql://rguser:rgpass123@localhost:5433/regraph"

    # -------------------------------------------------------------------------
    # Redis
    # -------------------------------------------------------------------------
    redis_url: str = "redis://localhost:6379"

    # -------------------------------------------------------------------------
    # LLM Providers — Primary: local Gemma 4 via Ollama
    # -------------------------------------------------------------------------
    # Primary: Ollama / llama.cpp (local, offline, privacy-preserving)
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "gemma4"                  # general alias

    # Gemma 4 role-specific model tags (set separately so batch/vision can use
    # a larger or quantised variant without affecting interactive latency)
    ollama_gemma_interactive_model: str = "gemma4"
    ollama_gemma_batch_model: str = "gemma4"
    ollama_gemma_vision_model: str = "gemma4"     # multimodal vision/OCR model

    # llama.cpp OpenAI-compat server
    llamacpp_base_url: str = "http://localhost:8080"
    llamacpp_model: str = "gemma4"

    # Fallback 1: Groq (opt-in; no business documents sent)
    groq_api_key: str = ""
    groq_model: str = "llama-3.3-70b-versatile"

    # Fallback 2: Gemini API (opt-in; no business documents sent by default)
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.0-flash"

    # Fallback 3: OpenRouter (opt-in)
    openrouter_api_key: str = ""
    openrouter_model: str = "google/gemma-3-27b-it"

    # -------------------------------------------------------------------------
    # LLM Router settings
    # -------------------------------------------------------------------------
    # Routing mode: "auto" | "local" | "fallback"
    llm_routing_mode: str = "auto"

    # Fallback global toggle
    fallback_enabled: bool = False

    # Data policy: "public_only" | "redacted_documents"
    fallback_data_policy: str = "public_only"

    # Circuit breaker: open after this many consecutive local failures
    circuit_breaker_failure_threshold: int = 3
    # Seconds to wait before half-open probe
    circuit_breaker_recovery_seconds: int = 60

    # Response cache (content-hash based, 0 = disabled)
    llm_response_cache_ttl_seconds: int = 3600

    # -------------------------------------------------------------------------
    # Embeddings + Vector Store
    # -------------------------------------------------------------------------
    embedding_model: str = "models/text-embedding-004"
    chroma_persist_dir: str = "./chroma_db"

    # -------------------------------------------------------------------------
    # Mock Regulatory Portals (IRDA Watcher targets)
    # -------------------------------------------------------------------------
    mock_gstn_url: str = "https://gstn-xi.vercel.app/"
    mock_epfo_url: str = "https://epfo-coral.vercel.app/"
    mock_fssai_url: str = "https://fssai-nine.vercel.app/"
    mock_pt_url: str = "https://state-pt.vercel.app/"

    # -------------------------------------------------------------------------
    # Auth & Security
    # -------------------------------------------------------------------------
    clerk_secret_key: str = ""
    clerk_webhook_secret: str = ""
    vault_encryption_key: str = ""

    # -------------------------------------------------------------------------
    # API / WebSocket
    # -------------------------------------------------------------------------
    api_base_url: str = "http://localhost:8001"
    web_origins: list[str] = ["http://localhost:3000", "http://127.0.0.1:3000"]

    # -------------------------------------------------------------------------
    # Feature Flags
    # -------------------------------------------------------------------------
    allow_remote_llm_fallback: bool = False
    demo_mode: bool = False

    model_config = SettingsConfigDict(
        env_file=("../../.env", "../.env", ".env"),
        extra="ignore",
        protected_namespaces=(),
    )


settings = Settings()

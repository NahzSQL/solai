"""
SolAI Configuration
Loads all settings from environment variables with sensible defaults.
"""

from pydantic_settings import BaseSettings
from functools import lru_cache


class Settings(BaseSettings):
    # ── Database ──
    database_url: str = "postgresql+asyncpg://solai:change_me_in_production@db:5432/solai"
    database_url_sync: str = "postgresql://solai:change_me_in_production@db:5432/solai"

    # ── LLM ──
    anthropic_api_key: str = ""
    openai_api_key: str = ""
    llm_provider: str = "openai"
    llm_model: str = "gpt-4o-mini"
    llm_model_cheap: str = "gpt-4o-mini"
    llm_max_tokens: int = 1024
    llm_temperature: float = 0.1

    # ── Embeddings ──
    embedding_model: str = "text-embedding-3-small"
    embedding_dimensions: int = 1536

    # ── RAG ──
    chunk_size: int = 512
    chunk_overlap: int = 50
    top_k_results: int = 5
    search_mode: str = "hybrid"         # "vector", "keyword", or "hybrid"
    hybrid_alpha: float = 0.7           # weight for vector score in hybrid (0.0 = keyword only, 1.0 = vector only)

    # ── Cache ──
    enable_llm_cache: bool = True
    cache_ttl_seconds: int = 3600

    # ── Application ──
    app_host: str = "0.0.0.0"
    app_port: int = 8000
    log_level: str = "INFO"
    environment: str = "development"

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"


@lru_cache()
def get_settings() -> Settings:
    return Settings()

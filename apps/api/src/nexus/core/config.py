from functools import lru_cache

from pydantic import AliasChoices, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """All runtime configuration. Every field can be set with a NEXUS_-prefixed env var."""

    # Reads apps/api/.env or the repo-root .env when started from apps/api.
    model_config = SettingsConfigDict(
        env_file=(".env", "../../.env"), env_prefix="NEXUS_", extra="ignore"
    )

    env: str = "dev"
    database_url: str = "sqlite:///./nexus.db"

    jwt_secret: str = "dev-only-change-me"
    jwt_ttl_minutes: int = 60
    cors_origins: list[str] = ["http://localhost:3000"]

    # LLM (Claude). Server-side only: the key is read here and passed to the SDK client; it is
    # never sent to the browser. Without a key the SDK falls back to an `ant auth login` profile.
    anthropic_api_key: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("ANTHROPIC_API_KEY", "NEXUS_ANTHROPIC_API_KEY"),
    )
    llm_enabled: bool = True
    llm_timeout_seconds: float = 120.0
    llm_model: str = "claude-opus-5-5"
    llm_effort: str = "medium"  # low | medium | high | xhigh | max
    llm_max_tokens: int = 16000
    llm_fallbacks: bool = True  # server-side refusal fallbacks

    # Retrieval
    # Embeddings. "bge-small-en-v1.5" runs BAAI's model locally (downloaded once into
    # embedding_cache_dir, never calling an external API). "hash" is the dependency-free
    # word-hashing embedder used by tests and as the fallback.
    embedding_model: str = "bge-small-en-v1.5"
    embedding_cache_dir: str = "~/.cache/nexus/models"
    embedding_allow_download: bool = True  # False: use only a model already in the cache
    embedding_dim: int = 384  # hash embedder only; BGE-small is always 384
    # With a semantic model, a chunk with no word in common with the question still counts as
    # evidence when its similarity reaches this. 0.55 kept every expected document on the
    # paraphrase benchmark without admitting more unanswerable questions (docs/EVALUATION.md).
    semantic_evidence_threshold: float = 0.55
    # How the meaning (dense) and keyword (BM25) rankings are merged: "rrf" combines rank
    # positions; "weighted" combines normalised scores, alpha = share given to meaning;
    # "auto" = weighted with a semantic embedder, rrf with the hash embedder.
    fusion: str = "auto"
    fusion_alpha: float = 0.7
    chunk_size: int = 800
    chunk_overlap: int = 120
    retrieval_top_k: int = 6

    # Uploads
    max_upload_mb: int = 20

    @property
    def is_prod(self) -> bool:
        return self.env == "prod"


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    if settings.is_prod and settings.jwt_secret == "dev-only-change-me":
        raise RuntimeError("NEXUS_JWT_SECRET must be set in production")
    return settings

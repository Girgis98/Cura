from __future__ import annotations

import secrets
from functools import cached_property, lru_cache
from typing import Literal
from urllib.parse import urlparse

from pydantic import Field, PrivateAttr, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_LOCAL_RUNTIME_PROVIDER_TYPES = frozenset({"ollama", "hugging_face_local", "infinity", "vllm"})


class Settings(BaseSettings):
    """Runtime configuration with development-safe and production-strict defaults."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_prefix="CURA_",
        extra="ignore",
    )

    app_name: str = "Cura AI Health Assistant"
    environment: Literal["development", "test", "staging", "production"] = "development"
    api_v1_prefix: str = "/api/v1"
    database_url: str = "postgresql+psycopg://cura:cura@postgres:5432/cura"
    jwt_secret_key: SecretStr | None = None
    jwt_issuer: str = "cura-api"
    jwt_audience: str = "cura-web"
    access_token_expire_minutes: int = Field(default=60, ge=5, le=1440)
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"
    allowed_hosts: str = "localhost,127.0.0.1,testserver"
    max_request_bytes: int = Field(default=1_048_576, ge=1_024, le=10_485_760)
    max_upload_bytes: int = Field(default=26_214_400, ge=1_024, le=104_857_600)
    document_storage_path: str = "/data/documents"
    credential_encryption_key: SecretStr | None = None
    provider_internal_hosts: str = "ollama,vllm-chat,vllm-embeddings,vllm-reranker,infinity"
    # Deployment operators explicitly opt in to local runtimes. This is kept
    # separate from Docker Compose profiles because native Hugging Face runs
    # inside the application image rather than in a separate container.
    local_runtime_allowlist: str = ""
    local_embedding_model: str = "Alibaba-NLP/gte-Qwen2-1.5B-instruct"
    local_embedding_max_input_tokens: int = Field(default=8_192, ge=256, le=32_768)
    pending_review_retention_days: int = Field(default=30, ge=0, le=3_650)
    rate_limit_requests_per_minute: int = Field(default=60, ge=1, le=10_000)
    otel_service_name: str = Field(default="cura-backend", min_length=1, max_length=120)
    otlp_endpoint: str | None = None
    langfuse_enabled: bool = False
    langfuse_host: str | None = None
    langfuse_public_key: SecretStr | None = None
    langfuse_secret_key: SecretStr | None = None
    langfuse_timeout_seconds: int = Field(default=5, ge=1, le=30)
    langfuse_sample_rate: float = Field(default=1.0, ge=0.0, le=1.0)
    review_agent_can_approve: bool = False
    seed_demo_users: bool = False
    demo_user_password: SecretStr = SecretStr("demo-password-2026")
    # Token-aware conversation memory. These map to conversation_memory.* in docs.
    conversation_memory_enabled: bool = True
    conversation_memory_context_usage_threshold: float = Field(default=0.85, ge=0.5, le=0.99)
    conversation_memory_reserved_output_tokens: int = Field(default=2_048, ge=64, le=32_768)
    conversation_memory_minimum_recent_messages_to_keep: int = Field(default=6, ge=2, le=40)
    conversation_memory_summary_max_tokens: int = Field(default=1_500, ge=128, le=8_192)
    conversation_memory_fallback_context_window: int = Field(default=8_192, ge=1_024, le=1_048_576)

    _ephemeral_jwt_secret: str = PrivateAttr(default_factory=lambda: secrets.token_urlsafe(48))

    @model_validator(mode="after")
    def validate_security_sensitive_settings(self) -> Settings:
        unsupported_local_runtimes = (
            self.parsed_local_runtime_allowlist - _LOCAL_RUNTIME_PROVIDER_TYPES
        )
        if unsupported_local_runtimes:
            raise ValueError("CURA_LOCAL_RUNTIME_ALLOWLIST contains an unsupported local runtime")
        configured_secret = self.jwt_secret_key.get_secret_value() if self.jwt_secret_key else ""
        if configured_secret and len(configured_secret) < 32:
            raise ValueError("CURA_JWT_SECRET_KEY must contain at least 32 characters")
        if self.environment != "development" and not configured_secret:
            raise ValueError("CURA_JWT_SECRET_KEY is required outside development")
        configured_encryption_key = (
            self.credential_encryption_key.get_secret_value()
            if self.credential_encryption_key
            else ""
        )
        if self.environment != "development" and not configured_encryption_key:
            raise ValueError("CURA_CREDENTIAL_ENCRYPTION_KEY is required outside development")
        if self.seed_demo_users and self.environment != "development":
            raise ValueError("CURA_SEED_DEMO_USERS is permitted only in development")
        if self.langfuse_enabled:
            public_key = (
                self.langfuse_public_key.get_secret_value() if self.langfuse_public_key else ""
            )
            secret_key = (
                self.langfuse_secret_key.get_secret_value() if self.langfuse_secret_key else ""
            )
            if not public_key or not secret_key:
                raise ValueError(
                    "CURA_LANGFUSE_PUBLIC_KEY and CURA_LANGFUSE_SECRET_KEY are required "
                    "when CURA_LANGFUSE_ENABLED=true"
                )
            if not self.langfuse_host:
                raise ValueError(
                    "CURA_LANGFUSE_HOST is required when CURA_LANGFUSE_ENABLED=true to "
                    "avoid an implicit external telemetry destination"
                )
            parsed_langfuse_host = urlparse(self.langfuse_host)
            if (
                parsed_langfuse_host.scheme not in {"http", "https"}
                or not parsed_langfuse_host.netloc
            ):
                raise ValueError("CURA_LANGFUSE_HOST must be an absolute HTTP(S) URL")
            if parsed_langfuse_host.username or parsed_langfuse_host.password:
                raise ValueError("CURA_LANGFUSE_HOST must not contain credentials")
            if self.environment != "development" and parsed_langfuse_host.scheme != "https":
                raise ValueError("CURA_LANGFUSE_HOST must use HTTPS outside development")
        return self

    @cached_property
    def jwt_signing_key(self) -> str:
        configured_secret = self.jwt_secret_key.get_secret_value() if self.jwt_secret_key else ""
        if configured_secret:
            return configured_secret
        return self._ephemeral_jwt_secret

    @property
    def parsed_cors_origins(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def parsed_allowed_hosts(self) -> list[str]:
        return [host.strip() for host in self.allowed_hosts.split(",") if host.strip()]

    @property
    def is_development(self) -> bool:
        return self.environment == "development"

    @property
    def parsed_provider_internal_hosts(self) -> frozenset[str]:
        return frozenset(
            host.strip().lower() for host in self.provider_internal_hosts.split(",") if host.strip()
        )

    @property
    def parsed_local_runtime_allowlist(self) -> frozenset[str]:
        return frozenset(
            runtime.strip().lower()
            for runtime in self.local_runtime_allowlist.split(",")
            if runtime.strip()
        )

    @property
    def configured_credential_encryption_key(self) -> str | None:
        if self.credential_encryption_key is None:
            return None
        value = self.credential_encryption_key.get_secret_value()
        return value or None


@lru_cache
def get_settings() -> Settings:
    return Settings()

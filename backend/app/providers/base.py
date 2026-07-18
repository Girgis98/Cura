"""Application-owned provider contracts.

LangChain integrations are adapters behind these protocols.  The contracts keep
provider-specific classes from owning privacy policy, authorization, handoff,
or durable application state.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Protocol, runtime_checkable


class ProviderType(StrEnum):
    OPENAI = "openai"
    AZURE_OPENAI = "azure_openai"
    ANTHROPIC = "anthropic"
    GEMINI = "gemini"
    OPENROUTER = "openrouter"
    GROQ = "groq"
    OLLAMA = "ollama"
    HUGGING_FACE_LOCAL = "hugging_face_local"
    INFINITY = "infinity"
    VLLM = "vllm"
    OPENAI_COMPATIBLE = "openai_compatible"
    MISTRAL = "mistral"
    CEREBRAS = "cerebras"
    GITHUB_MODELS = "github_models"
    CLOUDFLARE_WORKERS_AI = "cloudflare_workers_ai"
    HUGGING_FACE_INFERENCE = "hugging_face_inference"
    NVIDIA_NIM = "nvidia_nim"
    COHERE = "cohere"
    SAMBANOVA = "sambanova"
    FIREWORKS = "fireworks"
    BASETEN = "baseten"
    NEBIUS = "nebius"
    DEEPSEEK = "deepseek"
    AI21 = "ai21"
    CHUTES = "chutes"
    VERCEL_AI_GATEWAY = "vercel_ai_gateway"


class ProviderRole(StrEnum):
    GENERATION = "generation"
    EMBEDDINGS = "embeddings"
    RERANKING = "reranking"
    SAFETY_CLASSIFIER = "safety_classifier"
    QUERY_REWRITE = "query_rewrite"
    CONVERSATION_SUMMARY = "conversation_summary"


class CapabilitySource(StrEnum):
    PROVIDER_METADATA = "provider_metadata"
    INTERNAL_CATALOG = "internal_catalog"
    RUNTIME_PROBE = "runtime_probe"
    ADMIN_DECLARATION = "admin_declaration"


class ChatMessageRole(StrEnum):
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"


class GenerationEventType(StrEnum):
    TOKEN_DELTA = "token.delta"
    COMPLETED = "message.completed"
    ERROR = "error"


class ProviderErrorCode(StrEnum):
    INVALID_CREDENTIALS = "INVALID_CREDENTIALS"
    MODEL_NOT_FOUND = "MODEL_NOT_FOUND"
    RATE_LIMITED = "RATE_LIMITED"
    PROVIDER_TIMEOUT = "PROVIDER_TIMEOUT"
    PROVIDER_UNAVAILABLE = "PROVIDER_UNAVAILABLE"
    UNSUPPORTED_CAPABILITY = "UNSUPPORTED_CAPABILITY"
    PRIVACY_POLICY_BLOCKED = "PRIVACY_POLICY_BLOCKED"
    EMBEDDING_DIMENSION_MISMATCH = "EMBEDDING_DIMENSION_MISMATCH"
    INVALID_PROVIDER_RESPONSE = "INVALID_PROVIDER_RESPONSE"


class ProviderError(RuntimeError):
    """Normalized, secret-safe provider failure suitable for API handling."""

    def __init__(
        self,
        code: ProviderErrorCode,
        message: str,
        *,
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.retryable = retryable


@dataclass(frozen=True)
class ModelCapabilities:
    """Verified model capabilities; unknown remains ``None``, never ``True``."""

    chat: bool | None = None
    streaming: bool | None = None
    embeddings: bool | None = None
    reranking: bool | None = None
    structured_output: bool | None = None
    tool_calling: bool | None = None
    vision: bool | None = None
    context_window: int | None = None
    max_output_tokens: int | None = None
    embedding_dimensions: int | None = None
    input_cost_per_million: Decimal | None = None
    output_cost_per_million: Decimal | None = None
    capability_source: CapabilitySource = CapabilitySource.INTERNAL_CATALOG
    last_verified_at: datetime | None = None


@dataclass(frozen=True)
class ProviderModel:
    model_id: str
    display_name: str
    capabilities: ModelCapabilities
    description: str | None = None
    pricing: dict[str, Decimal] | None = None
    metadata: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class ChatMessage:
    role: ChatMessageRole
    content: str


@dataclass(frozen=True)
class GenerationSettings:
    temperature: float = 0.0
    max_output_tokens: int | None = None
    timeout_seconds: float = 30.0
    retries: int = 0
    prefer_structured_output: bool = True


@dataclass(frozen=True)
class EmbeddingSettings:
    batch_size: int = 32
    max_input_length: int | None = None
    normalize: bool | None = None
    query_prefix: str = ""
    document_prefix: str = ""
    input_type: str = "document"


@dataclass(frozen=True)
class RerankingResult:
    index: int
    score: float


@dataclass(frozen=True)
class GenerationEvent:
    event_type: GenerationEventType
    delta: str | None = None
    actual_model: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None


@runtime_checkable
class GenerationProvider(Protocol):
    async def discover_models(self) -> list[ProviderModel]:
        """Return models visible to the configured connection."""

    async def validate_model(self, model_id: str) -> ModelCapabilities:
        """Probe a model and return only directly observed capability values."""

    def stream_chat(
        self,
        *,
        model_id: str,
        messages: Sequence[ChatMessage],
        settings: GenerationSettings,
    ) -> AsyncIterator[GenerationEvent]:
        """Stream generation events from a validated model."""


@runtime_checkable
class EmbeddingProvider(Protocol):
    async def discover_models(self) -> list[ProviderModel]:
        """Return models visible to the configured connection."""

    async def embed(
        self,
        *,
        model_id: str,
        texts: Sequence[str],
        settings: EmbeddingSettings,
    ) -> list[list[float]]:
        """Create embeddings without silently swapping the requested model."""


@runtime_checkable
class RerankingProvider(Protocol):
    async def discover_models(self) -> list[ProviderModel]:
        """Return models visible to the configured connection."""

    async def rerank(
        self,
        *,
        model_id: str,
        query: str,
        documents: Sequence[str],
        top_k: int,
    ) -> list[RerankingResult]:
        """Rank candidate documents for a query."""

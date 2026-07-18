"""Catalog-driven provider descriptors independent from live credentials."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum

from app.providers.base import ProviderRole, ProviderType
from app.providers.policy import AccessTier, SensitiveDataPolicy, default_sensitive_data_policy


class ProviderIntegrationFamily(StrEnum):
    NATIVE_LANGCHAIN = "native_langchain"
    OPENAI_COMPATIBLE = "openai_compatible"
    GATEWAY = "gateway"
    SPECIAL = "special"


@dataclass(frozen=True)
class ProviderDescriptor:
    """Static connection metadata, not a claim about a model's capabilities."""

    provider_type: ProviderType
    display_name: str
    integration_family: ProviderIntegrationFamily
    roles: frozenset[ProviderRole]
    access_tier: AccessTier
    connection_fields: tuple[str, ...]
    is_local: bool = False
    supports_model_discovery: bool = True
    supports_runtime_validation: bool = True

    @property
    def default_sensitive_data_policy(self) -> SensitiveDataPolicy:
        return default_sensitive_data_policy(self.access_tier)


class ProviderNotFoundError(KeyError):
    """Raised when an API caller requests a provider outside the trusted catalog."""


class ProviderRegistry:
    """Immutable lookup table used to generate trusted provider setup forms."""

    def __init__(self, descriptors: Iterable[ProviderDescriptor]) -> None:
        by_type: dict[ProviderType, ProviderDescriptor] = {}
        for descriptor in descriptors:
            if descriptor.provider_type in by_type:
                raise ValueError(f"Duplicate provider descriptor: {descriptor.provider_type.value}")
            by_type[descriptor.provider_type] = descriptor
        self._by_type = by_type

    def list(self) -> tuple[ProviderDescriptor, ...]:
        return tuple(sorted(self._by_type.values(), key=lambda descriptor: descriptor.display_name))

    def get(self, provider_type: ProviderType | str) -> ProviderDescriptor:
        try:
            normalized_type = ProviderType(provider_type)
            return self._by_type[normalized_type]
        except (KeyError, ValueError) as error:
            raise ProviderNotFoundError("Provider is not in the trusted catalog") from error


def _descriptor(
    provider_type: ProviderType,
    display_name: str,
    integration_family: ProviderIntegrationFamily,
    roles: frozenset[ProviderRole],
    access_tier: AccessTier,
    connection_fields: tuple[str, ...],
    *,
    is_local: bool = False,
) -> ProviderDescriptor:
    return ProviderDescriptor(
        provider_type=provider_type,
        display_name=display_name,
        integration_family=integration_family,
        roles=roles,
        access_tier=access_tier,
        connection_fields=connection_fields,
        is_local=is_local,
    )


_GENERATION = frozenset(
    {
        ProviderRole.GENERATION,
        ProviderRole.QUERY_REWRITE,
        ProviderRole.CONVERSATION_SUMMARY,
    }
)
_GENERATION_AND_EMBEDDINGS = _GENERATION | frozenset({ProviderRole.EMBEDDINGS})
_LOCAL_ALL = _GENERATION_AND_EMBEDDINGS | frozenset({ProviderRole.RERANKING})
_EMBEDDINGS = frozenset({ProviderRole.EMBEDDINGS})

CATALOG_DESCRIPTORS: tuple[ProviderDescriptor, ...] = (
    _descriptor(
        ProviderType.OPENAI,
        "OpenAI",
        ProviderIntegrationFamily.NATIVE_LANGCHAIN,
        _GENERATION_AND_EMBEDDINGS,
        AccessTier.PAID,
        ("api_key",),
    ),
    _descriptor(
        ProviderType.AZURE_OPENAI,
        "Azure OpenAI",
        ProviderIntegrationFamily.OPENAI_COMPATIBLE,
        _GENERATION_AND_EMBEDDINGS,
        AccessTier.PAID,
        ("api_key", "endpoint", "api_version", "deployment"),
    ),
    _descriptor(
        ProviderType.ANTHROPIC,
        "Anthropic",
        ProviderIntegrationFamily.NATIVE_LANGCHAIN,
        _GENERATION,
        AccessTier.PAID,
        ("api_key",),
    ),
    _descriptor(
        ProviderType.GEMINI,
        "Gemini",
        ProviderIntegrationFamily.NATIVE_LANGCHAIN,
        _GENERATION_AND_EMBEDDINGS,
        AccessTier.UNKNOWN,
        ("api_key",),
    ),
    _descriptor(
        ProviderType.OPENROUTER,
        "OpenRouter",
        ProviderIntegrationFamily.GATEWAY,
        _GENERATION,
        AccessTier.UNKNOWN,
        ("api_key", "application_title", "application_url"),
    ),
    _descriptor(
        ProviderType.GROQ,
        "Groq",
        ProviderIntegrationFamily.NATIVE_LANGCHAIN,
        _GENERATION,
        AccessTier.UNKNOWN,
        ("api_key",),
    ),
    _descriptor(
        ProviderType.OLLAMA,
        "Ollama",
        ProviderIntegrationFamily.NATIVE_LANGCHAIN,
        _GENERATION_AND_EMBEDDINGS,
        AccessTier.LOCAL,
        ("base_url", "api_key"),
        is_local=True,
    ),
    _descriptor(
        ProviderType.HUGGING_FACE_LOCAL,
        "Hugging Face Transformers · local",
        ProviderIntegrationFamily.SPECIAL,
        _LOCAL_ALL,
        AccessTier.LOCAL,
        ("device", "model_id"),
        is_local=True,
    ),
    _descriptor(
        ProviderType.INFINITY,
        "Infinity embeddings",
        ProviderIntegrationFamily.SPECIAL,
        _EMBEDDINGS,
        AccessTier.LOCAL,
        ("base_url",),
        is_local=True,
    ),
    _descriptor(
        ProviderType.VLLM,
        "vLLM",
        ProviderIntegrationFamily.OPENAI_COMPATIBLE,
        _LOCAL_ALL,
        AccessTier.LOCAL,
        ("base_url", "bearer_token"),
        is_local=True,
    ),
    _descriptor(
        ProviderType.OPENAI_COMPATIBLE,
        "Generic OpenAI-compatible",
        ProviderIntegrationFamily.OPENAI_COMPATIBLE,
        _GENERATION_AND_EMBEDDINGS,
        AccessTier.UNKNOWN,
        ("base_url", "api_key"),
    ),
    _descriptor(
        ProviderType.MISTRAL,
        "Mistral",
        ProviderIntegrationFamily.NATIVE_LANGCHAIN,
        _GENERATION_AND_EMBEDDINGS,
        AccessTier.PAID,
        ("api_key",),
    ),
    _descriptor(
        ProviderType.CEREBRAS,
        "Cerebras",
        ProviderIntegrationFamily.OPENAI_COMPATIBLE,
        _GENERATION,
        AccessTier.UNKNOWN,
        ("api_key",),
    ),
    _descriptor(
        ProviderType.GITHUB_MODELS,
        "GitHub Models",
        ProviderIntegrationFamily.GATEWAY,
        _GENERATION_AND_EMBEDDINGS,
        AccessTier.UNKNOWN,
        ("api_key",),
    ),
    _descriptor(
        ProviderType.CLOUDFLARE_WORKERS_AI,
        "Cloudflare Workers AI",
        ProviderIntegrationFamily.SPECIAL,
        _GENERATION_AND_EMBEDDINGS,
        AccessTier.PAID,
        ("account_id", "api_token"),
    ),
    _descriptor(
        ProviderType.HUGGING_FACE_INFERENCE,
        "Hugging Face Inference Providers",
        ProviderIntegrationFamily.GATEWAY,
        _GENERATION_AND_EMBEDDINGS,
        AccessTier.UNKNOWN,
        ("api_key",),
    ),
    _descriptor(
        ProviderType.NVIDIA_NIM,
        "NVIDIA NIM",
        ProviderIntegrationFamily.OPENAI_COMPATIBLE,
        _LOCAL_ALL,
        AccessTier.PAID,
        ("base_url", "api_key"),
    ),
    _descriptor(
        ProviderType.COHERE,
        "Cohere",
        ProviderIntegrationFamily.SPECIAL,
        _GENERATION_AND_EMBEDDINGS | frozenset({ProviderRole.RERANKING}),
        AccessTier.PAID,
        ("api_key",),
    ),
    _descriptor(
        ProviderType.SAMBANOVA,
        "SambaNova",
        ProviderIntegrationFamily.OPENAI_COMPATIBLE,
        _GENERATION,
        AccessTier.UNKNOWN,
        ("base_url", "api_key"),
    ),
    _descriptor(
        ProviderType.FIREWORKS,
        "Fireworks",
        ProviderIntegrationFamily.OPENAI_COMPATIBLE,
        _GENERATION_AND_EMBEDDINGS,
        AccessTier.UNKNOWN,
        ("base_url", "api_key"),
    ),
    _descriptor(
        ProviderType.BASETEN,
        "Baseten",
        ProviderIntegrationFamily.OPENAI_COMPATIBLE,
        _GENERATION_AND_EMBEDDINGS,
        AccessTier.UNKNOWN,
        ("base_url", "api_key"),
    ),
    _descriptor(
        ProviderType.NEBIUS,
        "Nebius",
        ProviderIntegrationFamily.OPENAI_COMPATIBLE,
        _GENERATION_AND_EMBEDDINGS,
        AccessTier.UNKNOWN,
        ("base_url", "api_key"),
    ),
    _descriptor(
        ProviderType.DEEPSEEK,
        "DeepSeek",
        ProviderIntegrationFamily.OPENAI_COMPATIBLE,
        _GENERATION,
        AccessTier.UNKNOWN,
        ("base_url", "api_key"),
    ),
    _descriptor(
        ProviderType.AI21,
        "AI21",
        ProviderIntegrationFamily.SPECIAL,
        _GENERATION,
        AccessTier.PAID,
        ("api_key",),
    ),
    _descriptor(
        ProviderType.CHUTES,
        "Chutes",
        ProviderIntegrationFamily.OPENAI_COMPATIBLE,
        _GENERATION,
        AccessTier.UNKNOWN,
        ("base_url", "api_key"),
    ),
    _descriptor(
        ProviderType.VERCEL_AI_GATEWAY,
        "Vercel AI Gateway",
        ProviderIntegrationFamily.GATEWAY,
        _GENERATION,
        AccessTier.UNKNOWN,
        ("api_key",),
    ),
)

DEFAULT_PROVIDER_REGISTRY = ProviderRegistry(CATALOG_DESCRIPTORS)

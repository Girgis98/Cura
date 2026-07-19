from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field, SecretStr, field_validator


class ProviderFormFieldPublic(BaseModel):
    key: str
    label: str
    type: str
    required: bool
    help_text: str | None = None
    secret: bool = False
    default_value: str | int | bool | None = None


class ProviderCatalogEntryPublic(BaseModel):
    provider_type: str
    display_name: str
    deployment_modes: list[str]
    access_tier: str
    sensitive_data_policy: str
    roles: list[str]
    connection_fields: list[ProviderFormFieldPublic]


class ProviderCatalogResponse(BaseModel):
    items: list[ProviderCatalogEntryPublic]


class ProviderConnectionInput(BaseModel):
    name: Annotated[str, Field(min_length=1, max_length=200)]
    provider_type: Annotated[str, Field(min_length=1, max_length=100)]
    deployment_mode: Annotated[str, Field(pattern="^(local|cloud|hybrid)$")]
    base_url: Annotated[str | None, Field(max_length=1024)] = None
    credential: SecretStr | None = None
    connection_settings: dict[str, str | int | float | bool] = Field(default_factory=dict)
    access_tier: str | None = None
    sensitive_data_policy: str | None = None
    allow_local_to_cloud_fallback: bool = False
    privacy_acknowledged: bool = False

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        normalized = " ".join(value.split())
        if not normalized:
            raise ValueError("Connection name is required")
        return normalized


class ProviderConnectionCreate(ProviderConnectionInput):
    pass


class ProviderConnectionTestRequest(ProviderConnectionInput):
    pass


class ProviderConnectionPatch(BaseModel):
    name: Annotated[str | None, Field(min_length=1, max_length=200)] = None
    base_url: Annotated[str | None, Field(max_length=1024)] = None
    credential: SecretStr | None = None
    connection_settings: dict[str, str | int | float | bool] | None = None
    sensitive_data_policy: str | None = None
    allow_local_to_cloud_fallback: bool | None = None
    privacy_acknowledged: bool = False


class ProviderConnectionPublic(BaseModel):
    id: str
    name: str
    provider_type: str
    deployment_mode: str
    base_url: str | None = None
    connection_settings: dict[str, str | int | float | bool] = Field(default_factory=dict)
    secret_hint: str | None = None
    status: str
    sensitive_data_policy: str
    access_tier: str
    last_validated_at: datetime | None = None
    last_error_code: str | None = None
    created_at: datetime
    updated_at: datetime


class ProviderConnectionResponse(BaseModel):
    connection: ProviderConnectionPublic


class ProviderConnectionListResponse(BaseModel):
    items: list[ProviderConnectionPublic]


class ModelCapabilitiesPublic(BaseModel):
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
    input_cost_per_million: float | None = None
    output_cost_per_million: float | None = None
    capability_source: str
    last_verified_at: datetime | None = None


class ProviderModelPublic(BaseModel):
    id: str
    provider_model_id: str
    display_name: str
    capabilities: ModelCapabilitiesPublic
    context_window: int | None = None
    embedding_dimensions: int | None = None
    pricing: dict[str, object] = Field(default_factory=dict)
    last_validated_at: datetime | None = None
    status: str


class ProviderModelsResponse(BaseModel):
    items: list[ProviderModelPublic]


class LocalProviderDiscoveryRequest(BaseModel):
    source: Literal["runtime", "catalog"] = "runtime"
    framework: Literal["all", "huggingface", "vllm", "ollama", "infinity"] = "all"
    role: Literal["generation", "embeddings", "reranking"] | None = None
    query: Annotated[str | None, Field(max_length=200)] = None


class LocalDiscoveredModelPublic(BaseModel):
    provider_type: str
    provider_display_name: str
    provider_model_id: str
    display_name: str
    capabilities: ModelCapabilitiesPublic
    context_window: int | None = None
    embedding_dimensions: int | None = None
    source: Literal["runtime", "catalog"] = "runtime"
    installed: bool | None = None


class LocalProviderDiscoveryItem(BaseModel):
    provider_type: str
    display_name: str
    base_url: str | None = None
    framework: Literal["huggingface", "vllm", "ollama", "infinity"]
    source: Literal["runtime", "catalog"]
    roles: list[str]
    status: Literal["available", "unavailable"]
    error: str | None = None
    models: list[LocalDiscoveredModelPublic] = Field(default_factory=list)


class LocalProviderDiscoveryResponse(BaseModel):
    items: list[LocalProviderDiscoveryItem]


class OllamaModelPullRequest(BaseModel):
    model_id: Annotated[
        str,
        Field(
            min_length=1,
            max_length=255,
            pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/-]*$",
        ),
    ]


class ModelValidationResponse(BaseModel):
    model: ProviderModelPublic


class ModelProfileCreate(BaseModel):
    name: Annotated[str, Field(min_length=1, max_length=200)]
    role: Annotated[str, Field(min_length=1, max_length=80)]
    provider_connection_id: str
    provider_model_id: Annotated[str, Field(min_length=1, max_length=255)]
    settings: dict[str, object] = Field(default_factory=dict)


class ModelProfilePatch(BaseModel):
    name: Annotated[str | None, Field(min_length=1, max_length=200)] = None
    settings: dict[str, object] | None = None
    is_enabled: bool | None = None


class ModelProfilePublic(BaseModel):
    id: str
    name: str
    role: str
    provider_connection_id: str
    provider_model_id: str
    settings: dict[str, object]
    is_enabled: bool
    embedding_dimensions: int | None = None
    created_at: datetime
    updated_at: datetime


class ModelProfileResponse(BaseModel):
    profile: ModelProfilePublic


class ModelProfileListResponse(BaseModel):
    items: list[ModelProfilePublic]


class RuntimeConfigurationInput(BaseModel):
    generation_profile_id: str | None = None
    embedding_profile_id: str | None = None
    reranking_profile_id: str | None = None
    safety_profile_id: str | None = None
    deployment_mode: Annotated[str, Field(pattern="^(local|cloud|hybrid)$")]
    privacy_acknowledged: bool = False
    allow_local_to_cloud_fallback: bool = False


class RuntimeConfigurationValidation(BaseModel):
    valid: bool
    errors: list[str] = Field(default_factory=list)
    context_leaves_private_environment: bool = False
    embedding_index_status: str | None = None


class RuntimeConfigurationPublic(BaseModel):
    id: str
    version: int
    deployment_mode: str
    generation_profile_id: str | None = None
    embedding_profile_id: str | None = None
    reranking_profile_id: str | None = None
    safety_profile_id: str | None = None
    context_leaves_private_environment: bool
    local_to_cloud_fallback_allowed: bool
    embedding_index_status: str | None = None
    activated_at: datetime | None = None
    retired_at: datetime | None = None


class RuntimeConfigurationResponse(BaseModel):
    configuration: RuntimeConfigurationPublic | None = None


class RuntimeConfigurationListResponse(BaseModel):
    items: list[RuntimeConfigurationPublic]


class AssistantStatusResponse(BaseModel):
    """Patient-safe readiness signal for chat UI (not full runtime detail)."""

    ready: bool
    deployment_mode: str | None = None
    context_leaves_private_environment: bool = False
    sensitive_data_policy: str | None = None


class EmbeddingIndexRebuildRequest(BaseModel):
    embedding_profile_id: str
    dimensions: Annotated[int | None, Field(default=None, ge=1, le=16_384)] = None


class EmbeddingIndexPublic(BaseModel):
    id: str
    version: int
    provider: str
    model: str
    dimensions: int
    status: str
    configuration_hash: str
    activated_at: datetime | None = None
    retired_at: datetime | None = None
    documents_total: int | None = None
    documents_completed: int | None = None
    chunks_expected: int | None = None
    chunks_embedded: int | None = None
    progress_percent: int | None = None


class EmbeddingIndexResponse(BaseModel):
    index: EmbeddingIndexPublic


class EmbeddingIndexListResponse(BaseModel):
    items: list[EmbeddingIndexPublic]

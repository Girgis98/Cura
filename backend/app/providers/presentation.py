"""Provider persistence and API presentation mappings.

The provider application service owns configuration and lifecycle decisions.
This module owns the lossless conversions between provider/domain records,
stored JSON, and the public Pydantic DTOs used by the provider routes.  Keeping
those concerns together prevents the service from becoming the route layer's
serialization dependency hub.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.domain import (
    EmbeddingIndex,
    ModelProfile,
    ProviderConnection,
    RuntimeConfiguration,
)
from app.models.domain import ProviderModel as ProviderModelRecord
from app.models.enums import EmbeddingIndexStatus
from app.providers.base import ModelCapabilities
from app.schemas.providers import (
    ModelCapabilitiesPublic,
    ModelProfilePublic,
    ProviderConnectionPublic,
    ProviderModelPublic,
    RuntimeConfigurationPublic,
)


def model_capabilities_public(capabilities: ModelCapabilities) -> ModelCapabilitiesPublic:
    """Convert provider-native capabilities into the stable public contract."""

    return ModelCapabilitiesPublic(
        chat=capabilities.chat,
        streaming=capabilities.streaming,
        embeddings=capabilities.embeddings,
        reranking=capabilities.reranking,
        structured_output=capabilities.structured_output,
        tool_calling=capabilities.tool_calling,
        vision=capabilities.vision,
        context_window=capabilities.context_window,
        max_output_tokens=capabilities.max_output_tokens,
        embedding_dimensions=capabilities.embedding_dimensions,
        input_cost_per_million=(
            float(capabilities.input_cost_per_million)
            if capabilities.input_cost_per_million is not None
            else None
        ),
        output_cost_per_million=(
            float(capabilities.output_cost_per_million)
            if capabilities.output_cost_per_million is not None
            else None
        ),
        capability_source=capabilities.capability_source.value,
        last_verified_at=capabilities.last_verified_at,
    )


def capabilities_json(capabilities: ModelCapabilities) -> dict[str, object]:
    """Serialize provider capabilities for the JSON persistence column."""

    return model_capabilities_public(capabilities).model_dump(mode="json")


def capabilities_from_json(value: dict[str, object]) -> ModelCapabilitiesPublic:
    """Validate stored capability JSON before returning it through the API."""

    return ModelCapabilitiesPublic.model_validate(value)


def model_metadata_json(value: dict[str, str]) -> dict[str, object]:
    """Widen provider-supplied scalar metadata for the JSON persistence field."""

    return {key: item for key, item in value.items()}


def provider_connection_public(connection: ProviderConnection) -> ProviderConnectionPublic:
    """Return a safe public view of a connection without its credential."""

    settings = {
        str(key): value
        for key, value in (connection.connection_settings_json or {}).items()
        if isinstance(value, (str, int, float, bool))
    }
    return ProviderConnectionPublic(
        id=connection.id,
        name=connection.name,
        provider_type=connection.provider_type,
        deployment_mode=connection.deployment_mode.value,
        base_url=connection.base_url,
        connection_settings=settings,
        secret_hint=connection.secret_hint,
        status=connection.status.value,
        sensitive_data_policy=connection.sensitive_data_policy.value,
        access_tier=connection.access_tier.value,
        last_validated_at=connection.last_validated_at,
        last_error_code=connection.last_error_code,
        created_at=connection.created_at,
        updated_at=connection.updated_at,
    )


def provider_model_public(model: ProviderModelRecord) -> ProviderModelPublic:
    """Return the validated public model metadata contract."""

    return ProviderModelPublic(
        id=model.id,
        provider_model_id=model.provider_model_id,
        display_name=model.display_name,
        capabilities=capabilities_from_json(model.capabilities_json),
        context_window=model.context_window,
        embedding_dimensions=model.embedding_dimensions,
        pricing=model.pricing_json,
        last_validated_at=model.last_validated_at,
        status=model.status,
    )


def model_profile_public(
    profile: ModelProfile, session: Session | None = None
) -> ModelProfilePublic:
    """Return the public model-profile contract."""

    embedding_dimensions: int | None = None
    if session is not None and profile.role.value == "embeddings":
        model = session.scalar(
            select(ProviderModelRecord).where(
                ProviderModelRecord.provider_connection_id == profile.provider_connection_id,
                ProviderModelRecord.provider_model_id == profile.provider_model_id,
            )
        )
        if model is not None:
            embedding_dimensions = model.embedding_dimensions
    return ModelProfilePublic(
        id=profile.id,
        name=profile.name,
        role=profile.role.value,
        provider_connection_id=profile.provider_connection_id,
        provider_model_id=profile.provider_model_id,
        settings=profile.settings_json,
        is_enabled=profile.is_enabled,
        embedding_dimensions=embedding_dimensions,
        created_at=profile.created_at,
        updated_at=profile.updated_at,
    )


def runtime_public(session: Session, config: RuntimeConfiguration) -> RuntimeConfigurationPublic:
    """Return runtime configuration state together with active-index status."""

    policy = config.privacy_policy_json
    active_index = session.scalar(
        select(EmbeddingIndex).where(EmbeddingIndex.status == EmbeddingIndexStatus.ACTIVE)
    )
    return RuntimeConfigurationPublic(
        id=config.id,
        version=config.version,
        deployment_mode=config.deployment_mode.value,
        generation_profile_id=config.generation_profile_id,
        embedding_profile_id=config.embedding_profile_id,
        reranking_profile_id=config.reranking_profile_id,
        safety_profile_id=config.safety_profile_id,
        context_leaves_private_environment=bool(
            policy.get("context_leaves_private_environment", False)
        ),
        local_to_cloud_fallback_allowed=bool(policy.get("local_to_cloud_fallback_allowed", False)),
        embedding_index_status=active_index.status.value if active_index else None,
        activated_at=config.activated_at,
        retired_at=config.retired_at,
    )

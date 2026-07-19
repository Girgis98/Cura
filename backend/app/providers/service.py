from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Protocol

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.audit.service import record_audit_event
from app.core.config import Settings, get_settings
from app.models.domain import (
    EmbeddingIndex,
    ModelProfile,
    ProviderConnection,
    RuntimeConfiguration,
)
from app.models.domain import (
    ProviderModel as ProviderModelRecord,
)
from app.models.enums import (
    DeploymentMode as ModelDeploymentMode,
)
from app.models.enums import (
    EmbeddingIndexStatus,
    ModelProfileRole,
    ProviderConnectionStatus,
)
from app.models.user import User
from app.observability.metrics import (
    record_provider_validation_failure,
    set_provider_connection_health,
)
from app.providers.adapters import (
    GeminiAdapter,
    InfinityAdapter,
    NativeHuggingFaceRuntimeAdapter,
    OllamaAdapter,
    OpenAICompatibleAdapter,
)
from app.providers.base import (
    ChatMessage,
    EmbeddingSettings,
    GenerationEvent,
    GenerationSettings,
    ModelCapabilities,
    ProviderError,
    ProviderModel,
    ProviderRole,
    ProviderType,
)
from app.providers.policy import (
    AccessTier,
    DataUse,
    ProviderPolicyViolation,
    ProviderUsagePolicy,
    SensitiveDataPolicy,
    assert_provider_permitted,
    default_sensitive_data_policy,
)

# Explicit aliases preserve the established service-level presentation exports.
# New route code imports the mappings from ``presentation`` directly.
from app.providers.presentation import (
    capabilities_json as _capabilities_json,
)
from app.providers.presentation import (
    model_metadata_json as _model_metadata_json,
)
from app.providers.presentation import (
    model_profile_public as model_profile_public,
)
from app.providers.presentation import (
    provider_connection_public as provider_connection_public,
)
from app.providers.presentation import (
    provider_model_public as provider_model_public,
)
from app.providers.presentation import (
    runtime_public as runtime_public,
)
from app.providers.registry import DEFAULT_PROVIDER_REGISTRY, ProviderDescriptor
from app.schemas.providers import (
    AssistantStatusResponse,
    ModelProfileCreate,
    ProviderConnectionInput,
    RuntimeConfigurationInput,
    RuntimeConfigurationValidation,
)
from app.security.crypto import CredentialCipher, CredentialEncryptionError, mask_secret
from app.security.ssrf import EndpointPolicy


class ProviderConfigurationError(ValueError):
    """Safe configuration error suitable for administrator-facing validation."""


class Adapter(Protocol):
    async def discover_models(self) -> list[ProviderModel]: ...

    async def validate_model(self, model_id: str) -> ModelCapabilities: ...

    async def embed(
        self,
        *,
        model_id: str,
        texts: list[str],
        settings: EmbeddingSettings,
    ) -> list[list[float]]: ...

    def stream_chat(
        self,
        *,
        model_id: str,
        messages: Sequence[ChatMessage],
        settings: GenerationSettings,
    ) -> AsyncIterator[GenerationEvent]: ...


_DEFAULT_BASE_URLS: dict[ProviderType, str] = {
    ProviderType.OPENAI: "https://api.openai.com/v1",
    ProviderType.OPENROUTER: "https://openrouter.ai/api/v1",
    ProviderType.GROQ: "https://api.groq.com/openai/v1",
    ProviderType.GEMINI: "https://generativelanguage.googleapis.com/v1beta",
    ProviderType.OLLAMA: "http://ollama:11434",
    ProviderType.VLLM: "http://vllm-chat:8000/v1",
    ProviderType.INFINITY: "http://infinity:7997",
}

_SECRET_CONNECTION_FIELDS = frozenset({"api_key", "api_token", "bearer_token"})
_ENDPOINT_CONNECTION_FIELDS = frozenset({"base_url", "endpoint"})


def is_zero_cost_model(model: ProviderModelRecord) -> bool:
    """Use live discovery pricing, not a provider-specific name suffix."""

    prompt = model.pricing_json.get("prompt")
    completion = model.pricing_json.get("completion")
    if prompt is None or completion is None:
        return False
    try:
        return Decimal(str(prompt)) == Decimal("0") and Decimal(str(completion)) == Decimal("0")
    except (InvalidOperation, ValueError):
        return False


def _coerce_tier(value: str | None, descriptor: ProviderDescriptor) -> AccessTier:
    try:
        return AccessTier(value) if value else descriptor.access_tier
    except ValueError as error:
        raise ProviderConfigurationError("The provider access tier is invalid") from error


def _coerce_policy(value: str | None, tier: AccessTier) -> SensitiveDataPolicy:
    try:
        return SensitiveDataPolicy(value) if value else default_sensitive_data_policy(tier)
    except ValueError as error:
        raise ProviderConfigurationError("The sensitive-data policy is invalid") from error


def _descriptor(provider_type: str) -> ProviderDescriptor:
    try:
        return DEFAULT_PROVIDER_REGISTRY.get(provider_type)
    except KeyError as error:
        raise ProviderConfigurationError("The provider is not in the trusted catalog") from error


def assert_local_provider_enabled(descriptor: ProviderDescriptor, *, settings: Settings) -> None:
    """Enforce the deployment operator's local-runtime boundary.

    Compose profiles control process startup and this application allowlist
    controls what an administrator may configure. Keeping both checks avoids
    turning a stale connection into an unreviewed route to a local service.
    """

    if (
        descriptor.is_local
        and descriptor.provider_type.value not in settings.parsed_local_runtime_allowlist
    ):
        raise ProviderConfigurationError(
            "This local runtime is disabled for this deployment. "
            "Update CURA_LOCAL_RUNTIME_ALLOWLIST and restart the deployment."
        )


def _resolve_base_url(
    payload: ProviderConnectionInput,
    descriptor: ProviderDescriptor,
    *,
    endpoint: str | None = None,
) -> str | None:
    base_url = payload.base_url.strip() if payload.base_url else None
    if not base_url and endpoint:
        base_url = endpoint.strip()
    if base_url:
        return base_url
    return _DEFAULT_BASE_URLS.get(descriptor.provider_type)


def _normalise_connection_value(
    value: str | int | float | bool, *, key: str
) -> str | int | float | bool:
    if isinstance(value, str):
        normalized = value.strip()
        if not normalized:
            raise ProviderConfigurationError(f"The {key.replace('_', ' ')} value is required")
        if len(normalized) > 2_000 or "\r" in normalized or "\n" in normalized:
            raise ProviderConfigurationError("A provider connection setting is invalid")
        return normalized
    return value


def normalize_connection_settings(
    provider_type: str,
    values: dict[str, str | int | float | bool],
) -> tuple[dict[str, str | int | float | bool], str | None]:
    """Validate catalog form attributes and separate endpoint aliases.

    The public API accepts only fields the trusted catalog advertises.  Secret
    aliases are explicitly rejected here so API clients cannot accidentally
    persist a credential in JSON instead of encrypted storage.
    """

    descriptor = _descriptor(provider_type)
    supported = set(descriptor.connection_fields)
    unknown = set(values) - supported
    if unknown:
        raise ProviderConfigurationError("The provider connection contains unsupported settings")
    secret_values = set(values) & _SECRET_CONNECTION_FIELDS
    if secret_values:
        raise ProviderConfigurationError(
            "Credentials must be supplied through the credential field"
        )

    normalized = {key: _normalise_connection_value(value, key=key) for key, value in values.items()}
    endpoint = normalized.pop("endpoint", None)
    normalized.pop("base_url", None)
    return normalized, endpoint if isinstance(endpoint, str) else None


def _credential_cipher(settings: Settings) -> CredentialCipher:
    key = settings.configured_credential_encryption_key
    if key is None:
        raise ProviderConfigurationError(
            "CURA_CREDENTIAL_ENCRYPTION_KEY must be configured before saving credentials"
        )
    try:
        return CredentialCipher(key)
    except CredentialEncryptionError as error:
        raise ProviderConfigurationError("The credential encryption key is invalid") from error


def _encrypt_credential(value: str | None, *, settings: Settings) -> tuple[str | None, str | None]:
    if not value:
        return None, None
    return _credential_cipher(settings).encrypt(value), mask_secret(value)


def _decrypt_credential(connection: ProviderConnection, *, settings: Settings) -> str | None:
    if not connection.credential_ciphertext:
        return None
    return _credential_cipher(settings).decrypt(connection.credential_ciphertext)


def _validate_privacy_choice(
    *,
    policy: SensitiveDataPolicy,
    descriptor: ProviderDescriptor,
    privacy_acknowledged: bool,
    allow_local_to_cloud_fallback: bool,
) -> None:
    if policy is SensitiveDataPolicy.APPROVED and not privacy_acknowledged:
        raise ProviderConfigurationError(
            "Explicit privacy acknowledgement is required for approval"
        )
    if allow_local_to_cloud_fallback and not privacy_acknowledged:
        raise ProviderConfigurationError(
            "Explicit privacy acknowledgement is required for cloud fallback"
        )
    if descriptor.is_local and allow_local_to_cloud_fallback:
        raise ProviderConfigurationError(
            "Fallback must be configured on an approved cloud secondary"
        )


def create_connection(
    session: Session,
    *,
    payload: ProviderConnectionInput,
    actor: User,
    settings: Settings | None = None,
) -> ProviderConnection:
    active_settings = settings or get_settings()
    descriptor = _descriptor(payload.provider_type)
    assert_local_provider_enabled(descriptor, settings=active_settings)
    tier = _coerce_tier(payload.access_tier, descriptor)
    policy = _coerce_policy(payload.sensitive_data_policy, tier)
    _validate_privacy_choice(
        policy=policy,
        descriptor=descriptor,
        privacy_acknowledged=payload.privacy_acknowledged,
        allow_local_to_cloud_fallback=payload.allow_local_to_cloud_fallback,
    )
    try:
        deployment_mode = ModelDeploymentMode(payload.deployment_mode)
    except ValueError as error:
        raise ProviderConfigurationError("The deployment mode is invalid") from error
    connection_settings, endpoint = normalize_connection_settings(
        descriptor.provider_type.value, payload.connection_settings
    )
    base_url = _resolve_base_url(payload, descriptor, endpoint=endpoint)
    credential = payload.credential.get_secret_value() if payload.credential else None
    ciphertext, hint = _encrypt_credential(credential, settings=active_settings)
    connection = ProviderConnection(
        name=payload.name,
        provider_type=descriptor.provider_type.value,
        deployment_mode=deployment_mode,
        base_url=base_url,
        connection_settings_json=connection_settings,
        credential_ciphertext=ciphertext,
        secret_hint=hint,
        status=ProviderConnectionStatus.DRAFT,
        # These policy types are the persisted enums too. Keeping a single
        # vocabulary prevents lossy value-to-value conversion at this boundary.
        sensitive_data_policy=policy,
        access_tier=tier,
        allow_local_to_cloud_fallback=payload.allow_local_to_cloud_fallback,
        created_by=actor.id,
    )
    session.add(connection)
    session.flush()
    record_audit_event(
        session,
        action="provider_connection.created",
        resource_type="provider_connection",
        resource_id=connection.id,
        actor_id=actor.id,
        metadata={
            "provider_type": connection.provider_type,
            "deployment_mode": connection.deployment_mode.value,
            "sensitive_data_policy": connection.sensitive_data_policy.value,
        },
    )
    return connection


def _local_runtime_policy(settings: Settings, *, ports: frozenset[int]) -> EndpointPolicy:
    return EndpointPolicy(
        allowed_https_ports=frozenset({443}),
        allowed_http_hosts=settings.parsed_provider_internal_hosts,
        allowed_http_ports=ports,
        allowed_internal_hosts=settings.parsed_provider_internal_hosts,
    )


def adapter_for_connection(
    connection: ProviderConnection,
    *,
    settings: Settings | None = None,
) -> Adapter:
    active_settings = settings or get_settings()
    try:
        provider_type = ProviderType(connection.provider_type)
    except ValueError as error:  # pragma: no cover - DB constrained by catalog service
        raise ProviderConfigurationError("The provider type is unsupported") from error
    assert_local_provider_enabled(_descriptor(provider_type.value), settings=active_settings)
    if provider_type is ProviderType.HUGGING_FACE_LOCAL:
        connection_settings = connection.connection_settings_json or {}
        device = connection_settings.get("device")
        configured_model = connection_settings.get("model_id")
        default_model = (
            configured_model
            if isinstance(configured_model, str) and configured_model.strip()
            else active_settings.local_embedding_model
        )
        return NativeHuggingFaceRuntimeAdapter(
            default_model=default_model,
            default_max_input_tokens=active_settings.local_embedding_max_input_tokens,
            device=device if isinstance(device, str) and device else None,
        )
    if not connection.base_url:
        raise ProviderConfigurationError("This provider requires a configured endpoint")
    credential = _decrypt_credential(connection, settings=active_settings)
    if provider_type is ProviderType.OLLAMA:
        return OllamaAdapter(base_url=connection.base_url, api_key=credential)
    if provider_type is ProviderType.GEMINI:
        return GeminiAdapter(base_url=connection.base_url, api_key=credential or "")
    if provider_type is ProviderType.VLLM:
        return OpenAICompatibleAdapter(
            base_url=connection.base_url,
            api_key=credential,
            endpoint_policy=_local_runtime_policy(active_settings, ports=frozenset({8000})),
        )
    if provider_type is ProviderType.INFINITY:
        return InfinityAdapter(
            base_url=connection.base_url,
            api_key=credential,
            endpoint_policy=_local_runtime_policy(active_settings, ports=frozenset({7997})),
        )
    extra_headers = None
    if provider_type is ProviderType.OPENROUTER:
        settings_json = connection.connection_settings_json or {}
        app_url = settings_json.get("application_url", "https://cura.local")
        app_title = settings_json.get("application_title", "Cura AI Health Assistant")
        if not isinstance(app_url, str) or not isinstance(app_title, str):
            raise ProviderConfigurationError("OpenRouter connection settings are invalid")
        extra_headers = {"HTTP-Referer": app_url, "X-Title": app_title}
    return OpenAICompatibleAdapter(
        base_url=connection.base_url,
        api_key=credential,
        extra_headers=extra_headers,
    )


async def discover_models(
    session: Session,
    *,
    connection: ProviderConnection,
    settings: Settings | None = None,
) -> list[ProviderModelRecord]:
    adapter = adapter_for_connection(connection, settings=settings)
    try:
        discovered = await adapter.discover_models()
    except ProviderError as error:
        connection.status = ProviderConnectionStatus.INVALID
        connection.last_error_code = error.code.value
        record_provider_validation_failure(
            provider=connection.provider_type,
            error_code=error.code.value,
        )
        set_provider_connection_health(provider=connection.provider_type, is_healthy=False)
        session.flush()
        raise
    records: list[ProviderModelRecord] = []
    for model in discovered:
        record = session.scalar(
            select(ProviderModelRecord).where(
                ProviderModelRecord.provider_connection_id == connection.id,
                ProviderModelRecord.provider_model_id == model.model_id,
            )
        )
        if record is None:
            record = ProviderModelRecord(
                provider_connection_id=connection.id,
                provider_model_id=model.model_id,
                display_name=model.display_name,
                capabilities_json=_capabilities_json(model.capabilities),
                capability_source=model.capabilities.capability_source.value,
                context_window=model.capabilities.context_window,
                embedding_dimensions=model.capabilities.embedding_dimensions,
                pricing_json={key: str(value) for key, value in (model.pricing or {}).items()},
                access_metadata_json=_model_metadata_json(model.metadata),
                status="discovered",
            )
            session.add(record)
        else:
            record.display_name = model.display_name
            record.capabilities_json = _capabilities_json(model.capabilities)
            record.capability_source = model.capabilities.capability_source.value
            record.context_window = model.capabilities.context_window
            record.embedding_dimensions = model.capabilities.embedding_dimensions
            record.pricing_json = {key: str(value) for key, value in (model.pricing or {}).items()}
            record.access_metadata_json = _model_metadata_json(model.metadata)
        records.append(record)
    connection.status = ProviderConnectionStatus.VALID
    connection.last_error_code = None
    connection.last_validated_at = datetime.now(UTC)
    set_provider_connection_health(provider=connection.provider_type, is_healthy=True)
    session.flush()
    return records


async def pull_ollama_model(
    session: Session,
    *,
    connection: ProviderConnection,
    model_id: str,
    settings: Settings | None = None,
) -> list[ProviderModelRecord]:
    """Pull an administrator-selected Ollama model into the internal volume.

    This deliberately calls the already-running internal Ollama API. It never
    gets Docker-socket access and cannot start arbitrary host containers.
    """

    if connection.provider_type != ProviderType.OLLAMA.value:
        raise ProviderConfigurationError("Only an Ollama connection can pull local models")
    adapter = adapter_for_connection(connection, settings=settings)
    if not isinstance(adapter, OllamaAdapter):  # defensive guard for future adapters
        raise ProviderConfigurationError("The selected connection cannot pull local models")
    await adapter.pull_model(model_id)
    return await discover_models(session, connection=connection, settings=settings)


async def validate_model(
    session: Session,
    *,
    connection: ProviderConnection,
    model_id: str,
    settings: Settings | None = None,
) -> ProviderModelRecord:
    adapter = adapter_for_connection(connection, settings=settings)
    try:
        capabilities = await adapter.validate_model(model_id)
    except ProviderError as error:
        connection.status = ProviderConnectionStatus.INVALID
        connection.last_error_code = error.code.value
        record_provider_validation_failure(
            provider=connection.provider_type,
            error_code=error.code.value,
        )
        set_provider_connection_health(provider=connection.provider_type, is_healthy=False)
        session.flush()
        raise
    record = session.scalar(
        select(ProviderModelRecord).where(
            ProviderModelRecord.provider_connection_id == connection.id,
            ProviderModelRecord.provider_model_id == model_id,
        )
    )
    if record is None:
        record = ProviderModelRecord(
            provider_connection_id=connection.id,
            provider_model_id=model_id,
            display_name=model_id,
            capabilities_json=_capabilities_json(capabilities),
            capability_source=capabilities.capability_source.value,
            context_window=capabilities.context_window,
            embedding_dimensions=capabilities.embedding_dimensions,
            pricing_json={},
            status="validated",
        )
        session.add(record)
    else:
        record.capabilities_json = _capabilities_json(capabilities)
        record.capability_source = capabilities.capability_source.value
        record.context_window = capabilities.context_window
        record.embedding_dimensions = capabilities.embedding_dimensions
        record.status = "validated"
    record.last_validated_at = datetime.now(UTC)
    connection.status = ProviderConnectionStatus.VALID
    connection.last_validated_at = datetime.now(UTC)
    connection.last_error_code = None
    set_provider_connection_health(provider=connection.provider_type, is_healthy=True)
    session.flush()
    return record


def create_model_profile(
    session: Session,
    *,
    payload: ModelProfileCreate,
    actor: User,
) -> ModelProfile:
    connection = session.get(ProviderConnection, payload.provider_connection_id)
    if connection is None:
        raise ProviderConfigurationError("Provider connection not found")
    descriptor = _descriptor(connection.provider_type)
    assert_local_provider_enabled(descriptor, settings=get_settings())
    try:
        role = ModelProfileRole(payload.role)
        provider_role = ProviderRole(payload.role)
    except ValueError as error:
        raise ProviderConfigurationError("The model profile role is invalid") from error
    if provider_role not in descriptor.roles:
        raise ProviderConfigurationError("The selected provider does not support this model role")
    if connection.status != ProviderConnectionStatus.VALID:
        raise ProviderConfigurationError(
            "Validate the provider connection before assigning a model"
        )
    model = session.scalar(
        select(ProviderModelRecord).where(
            ProviderModelRecord.provider_connection_id == connection.id,
            ProviderModelRecord.provider_model_id == payload.provider_model_id,
        )
    )
    if model is None:
        raise ProviderConfigurationError(
            "Discover the selected model on this connection before creating a profile"
        )
    if model.status != "validated":
        raise ProviderConfigurationError("Validate the selected model before creating a profile")
    required_capability = {
        ModelProfileRole.GENERATION: "chat",
        ModelProfileRole.EMBEDDINGS: "embeddings",
        ModelProfileRole.RERANKING: "reranking",
    }.get(role)
    if required_capability and model.capabilities_json.get(required_capability) is not True:
        raise ProviderConfigurationError(
            f"The selected model has not been validated for {role.value}"
        )
    profile = ModelProfile(
        name=payload.name,
        role=role,
        provider_connection_id=connection.id,
        provider_model_id=payload.provider_model_id,
        settings_json=payload.settings,
    )
    session.add(profile)
    session.flush()
    record_audit_event(
        session,
        action="model_profile.created",
        resource_type="model_profile",
        resource_id=profile.id,
        actor_id=actor.id,
        metadata={"role": profile.role.value, "provider_type": connection.provider_type},
    )
    return profile


def _profile(session: Session, profile_id: str | None) -> ModelProfile | None:
    if profile_id is None:
        return None
    profile = session.get(ModelProfile, profile_id)
    if profile is None or not profile.is_enabled:
        raise ProviderConfigurationError("A selected model profile is unavailable")
    return profile


def _connection_for_profile(
    session: Session, profile: ModelProfile | None
) -> ProviderConnection | None:
    if profile is None:
        return None
    connection = session.get(ProviderConnection, profile.provider_connection_id)
    if connection is None or connection.status != ProviderConnectionStatus.VALID:
        raise ProviderConfigurationError("A selected provider connection is unavailable")
    assert_local_provider_enabled(_descriptor(connection.provider_type), settings=get_settings())
    return connection


def _context_leaves_private_environment(connections: list[ProviderConnection]) -> bool:
    return any(
        connection.deployment_mode != ModelDeploymentMode.LOCAL for connection in connections
    )


def validate_runtime_configuration(
    session: Session,
    *,
    payload: RuntimeConfigurationInput,
) -> RuntimeConfigurationValidation:
    errors: list[str] = []
    try:
        generation = _profile(session, payload.generation_profile_id)
        embedding = _profile(session, payload.embedding_profile_id)
        reranking = _profile(session, payload.reranking_profile_id)
        safety = _profile(session, payload.safety_profile_id)
        if generation is None or embedding is None:
            errors.append("Generation and embedding profiles are required")
        selected = [profile for profile in (generation, embedding, reranking, safety) if profile]
        connections = [
            connection
            for connection in (_connection_for_profile(session, profile) for profile in selected)
            if connection is not None
        ]
    except ProviderConfigurationError as error:
        errors.append(str(error))
        connections = []
        embedding = None
    context_leaves = _context_leaves_private_environment(connections)
    if context_leaves and not payload.privacy_acknowledged:
        errors.append(
            "Explicit privacy acknowledgement is required when context leaves the environment"
        )
    if payload.allow_local_to_cloud_fallback and not payload.privacy_acknowledged:
        errors.append("Explicit privacy acknowledgement is required for local-to-cloud fallback")
    for connection in connections:
        usage_policy = ProviderUsagePolicy(
            access_tier=connection.access_tier,
            sensitive_data_policy=connection.sensitive_data_policy,
            is_local_provider=connection.deployment_mode == ModelDeploymentMode.LOCAL,
            allow_local_to_cloud_fallback=connection.allow_local_to_cloud_fallback,
        )
        try:
            assert_provider_permitted(provider_policy=usage_policy, data_use=DataUse.PATIENT_FACING)
        except ProviderError:
            errors.append("All patient-facing provider connections must be explicitly approved")
            break
    active_index = session.scalar(
        select(EmbeddingIndex).where(EmbeddingIndex.status == EmbeddingIndexStatus.ACTIVE)
    )
    if embedding is None:
        index_status = None
    elif active_index is None:
        ready_index = session.scalar(
            select(EmbeddingIndex).where(EmbeddingIndex.status == EmbeddingIndexStatus.READY)
        )
        if ready_index is not None:
            errors.append(
                f"Embedding index v{ready_index.version} is ready — activate it in Advanced before going live"
            )
            index_status = ready_index.status.value
        else:
            building_index = session.scalar(
                select(EmbeddingIndex).where(
                    EmbeddingIndex.status == EmbeddingIndexStatus.BUILDING
                )
            )
            if building_index is not None:
                errors.append(
                    f"Embedding index v{building_index.version} is still building — wait for it to finish, then activate it"
                )
                index_status = building_index.status.value
            else:
                errors.append("A completed embedding index is required before activation")
                index_status = None
    else:
        index_status = active_index.status.value
        embedding_connection = _connection_for_profile(session, embedding)
        if (
            embedding_connection is None
            or active_index.provider != embedding_connection.provider_type
            or active_index.model != embedding.provider_model_id
        ):
            errors.append(
                "The active embedding index does not match the selected embedding profile"
            )
    return RuntimeConfigurationValidation(
        valid=not errors,
        errors=errors,
        context_leaves_private_environment=context_leaves,
        embedding_index_status=index_status,
    )


def activate_runtime_configuration(
    session: Session,
    *,
    payload: RuntimeConfigurationInput,
    actor: User,
) -> RuntimeConfiguration:
    validation = validate_runtime_configuration(session, payload=payload)
    if not validation.valid:
        raise ProviderConfigurationError("; ".join(validation.errors))
    prior = session.scalar(
        select(RuntimeConfiguration).where(RuntimeConfiguration.is_active.is_(True))
    )
    if prior is not None:
        prior.is_active = False
        prior.retired_at = datetime.now(UTC)
        session.flush()
    next_version = (session.scalar(select(func.max(RuntimeConfiguration.version))) or 0) + 1
    config = RuntimeConfiguration(
        version=next_version,
        generation_profile_id=payload.generation_profile_id,
        embedding_profile_id=payload.embedding_profile_id,
        reranking_profile_id=payload.reranking_profile_id,
        safety_profile_id=payload.safety_profile_id,
        deployment_mode=ModelDeploymentMode(payload.deployment_mode),
        privacy_policy_json={
            "context_leaves_private_environment": validation.context_leaves_private_environment,
            "local_to_cloud_fallback_allowed": payload.allow_local_to_cloud_fallback,
        },
        is_active=True,
        activated_by=actor.id,
        activated_at=datetime.now(UTC),
    )
    session.add(config)
    session.flush()
    record_audit_event(
        session,
        action="runtime_configuration.activated",
        resource_type="runtime_configuration",
        resource_id=config.id,
        actor_id=actor.id,
        metadata={
            "version": config.version,
            "deployment_mode": config.deployment_mode.value,
            "context_leaves_private_environment": validation.context_leaves_private_environment,
        },
    )
    return config


def current_runtime_configuration(session: Session) -> RuntimeConfiguration | None:
    return session.scalar(
        select(RuntimeConfiguration).where(RuntimeConfiguration.is_active.is_(True))
    )


def patient_facing_assistant_status(session: Session) -> AssistantStatusResponse:
    """Return whether patient chat can generate answers with the active runtime.

    Exposes only readiness and privacy-safe fields — never connection secrets,
    profile IDs, or catalog detail.
    """

    runtime = current_runtime_configuration(session)
    if runtime is None or runtime.generation_profile_id is None:
        return AssistantStatusResponse(ready=False)

    profile = session.get(ModelProfile, runtime.generation_profile_id)
    if profile is None or not profile.is_enabled:
        return AssistantStatusResponse(
            ready=False,
            deployment_mode=runtime.deployment_mode.value,
            context_leaves_private_environment=bool(
                runtime.privacy_policy_json.get("context_leaves_private_environment", False)
            ),
        )

    connection = session.get(ProviderConnection, profile.provider_connection_id)
    if connection is None:
        return AssistantStatusResponse(
            ready=False,
            deployment_mode=runtime.deployment_mode.value,
            context_leaves_private_environment=bool(
                runtime.privacy_policy_json.get("context_leaves_private_environment", False)
            ),
        )

    usage_policy = ProviderUsagePolicy(
        access_tier=connection.access_tier,
        sensitive_data_policy=connection.sensitive_data_policy,
        is_local_provider=connection.deployment_mode.value == "local",
        allow_local_to_cloud_fallback=connection.allow_local_to_cloud_fallback,
    )
    try:
        assert_provider_permitted(provider_policy=usage_policy, data_use=DataUse.PATIENT_FACING)
    except ProviderPolicyViolation:
        return AssistantStatusResponse(
            ready=False,
            deployment_mode=runtime.deployment_mode.value,
            context_leaves_private_environment=bool(
                runtime.privacy_policy_json.get("context_leaves_private_environment", False)
            ),
            sensitive_data_policy=connection.sensitive_data_policy.value,
        )

    return AssistantStatusResponse(
        ready=True,
        deployment_mode=runtime.deployment_mode.value,
        context_leaves_private_environment=bool(
            runtime.privacy_policy_json.get("context_leaves_private_environment", False)
        ),
        sensitive_data_policy=connection.sensitive_data_policy.value,
    )


def rollback_runtime_configuration(
    session: Session,
    *,
    version: int,
    actor: User,
) -> RuntimeConfiguration:
    source = session.scalar(
        select(RuntimeConfiguration).where(RuntimeConfiguration.version == version)
    )
    if source is None:
        raise ProviderConfigurationError("The requested configuration version was not found")
    payload = RuntimeConfigurationInput(
        generation_profile_id=source.generation_profile_id,
        embedding_profile_id=source.embedding_profile_id,
        reranking_profile_id=source.reranking_profile_id,
        safety_profile_id=source.safety_profile_id,
        deployment_mode=source.deployment_mode.value,
        privacy_acknowledged=True,
        allow_local_to_cloud_fallback=bool(
            source.privacy_policy_json.get("local_to_cloud_fallback_allowed", False)
        ),
    )
    config = activate_runtime_configuration(session, payload=payload, actor=actor)
    record_audit_event(
        session,
        action="runtime_configuration.rolled_back",
        resource_type="runtime_configuration",
        resource_id=config.id,
        actor_id=actor.id,
        metadata={"source_version": version, "new_version": config.version},
    )
    return config

from __future__ import annotations

from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_user, require_roles
from app.audit.service import record_audit_event
from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.models.domain import (
    EmbeddingIndex,
    ModelProfile,
    ProviderConnection,
    ProviderModel,
    RuntimeConfiguration,
)
from app.models.enums import DeploymentMode as ModelDeploymentMode
from app.models.enums import ProviderConnectionStatus, SensitiveDataPolicy
from app.models.user import User, UserRole
from app.providers import DEFAULT_PROVIDER_REGISTRY, ProviderError, ProviderRole, ProviderType
from app.providers.base import CapabilitySource, ModelCapabilities
from app.providers.base import ProviderModel as DiscoveredProviderModel
from app.providers.catalog_search import (
    CatalogFramework,
    catalog_frameworks,
    provider_for_framework,
    search_catalog,
)
from app.providers.catalog_search import (
    provider_display_name as catalog_provider_display_name,
)
from app.providers.embedding_indexes import (
    activate_embedding_index,
    embedding_index_build_progress,
    start_embedding_rebuild,
)
from app.providers.presentation import (
    model_capabilities_public,
    model_profile_public,
    provider_connection_public,
    provider_model_public,
    runtime_public,
)
from app.providers.service import (
    ProviderConfigurationError,
    _encrypt_credential,
    activate_runtime_configuration,
    adapter_for_connection,
    create_connection,
    create_model_profile,
    current_runtime_configuration,
    discover_models,
    is_zero_cost_model,
    normalize_connection_settings,
    patient_facing_assistant_status,
    pull_ollama_model,
    rollback_runtime_configuration,
    validate_model,
    validate_runtime_configuration,
)
from app.schemas.providers import (
    AssistantStatusResponse,
    EmbeddingIndexListResponse,
    EmbeddingIndexPublic,
    EmbeddingIndexRebuildRequest,
    EmbeddingIndexResponse,
    LocalDiscoveredModelPublic,
    LocalProviderDiscoveryItem,
    LocalProviderDiscoveryRequest,
    LocalProviderDiscoveryResponse,
    ModelProfileCreate,
    ModelProfileListResponse,
    ModelProfilePatch,
    ModelProfileResponse,
    ModelValidationResponse,
    OllamaModelPullRequest,
    ProviderCatalogEntryPublic,
    ProviderCatalogResponse,
    ProviderConnectionCreate,
    ProviderConnectionListResponse,
    ProviderConnectionPatch,
    ProviderConnectionResponse,
    ProviderConnectionTestRequest,
    ProviderFormFieldPublic,
    ProviderModelsResponse,
    RuntimeConfigurationInput,
    RuntimeConfigurationListResponse,
    RuntimeConfigurationResponse,
    RuntimeConfigurationValidation,
)

router = APIRouter(tags=["provider administration"])
_admin_only = require_roles(UserRole.ADMIN)
AdminOnly = Annotated[User, Depends(_admin_only)]
CurrentUser = Annotated[User, Depends(get_current_user)]
DbSession = Annotated[Session, Depends(get_db)]


def _connection_or_404(session: Session, connection_id: str) -> ProviderConnection:
    connection = session.get(ProviderConnection, connection_id)
    if connection is None:
        raise HTTPException(status_code=404, detail="Provider connection not found")
    return connection


def _profile_or_404(session: Session, profile_id: str) -> ModelProfile:
    profile = session.get(ModelProfile, profile_id)
    if profile is None:
        raise HTTPException(status_code=404, detail="Model profile not found")
    return profile


def _provider_error(error: Exception) -> HTTPException:
    if isinstance(error, ProviderError):
        return HTTPException(
            status_code=422, detail={"code": error.code.value, "message": str(error)}
        )
    return HTTPException(status_code=422, detail="Provider configuration is invalid")


def _embedding_index_public(session: Session, index: EmbeddingIndex) -> EmbeddingIndexPublic:
    progress = embedding_index_build_progress(session, index)
    return EmbeddingIndexPublic(
        id=index.id,
        version=index.version,
        provider=index.provider,
        model=index.model,
        dimensions=index.dimensions,
        status=index.status.value,
        configuration_hash=index.configuration_hash,
        activated_at=index.activated_at,
        retired_at=index.retired_at,
        documents_total=progress["documents_total"],
        documents_completed=progress["documents_completed"],
        chunks_expected=progress["chunks_expected"],
        chunks_embedded=progress["chunks_embedded"],
        progress_percent=progress["progress_percent"],
    )


_DEFAULT_LOCAL_ENDPOINTS: dict[ProviderType, str] = {
    ProviderType.OLLAMA: "http://ollama:11434",
    ProviderType.INFINITY: "http://infinity:7997",
    ProviderType.VLLM: "http://vllm-chat:8000/v1",
}

_VLLM_ROLE_ENDPOINTS = {
    "generation": "http://vllm-chat:8000/v1",
    "embeddings": "http://vllm-embeddings:8000/v1",
    "reranking": "http://vllm-reranker:8000/v1",
}

_LOCAL_FRAMEWORK_BY_PROVIDER: dict[ProviderType, CatalogFramework] = {
    ProviderType.HUGGING_FACE_LOCAL: "huggingface",
    ProviderType.INFINITY: "infinity",
    ProviderType.OLLAMA: "ollama",
    ProviderType.VLLM: "vllm",
}

_EMBEDDING_NAME_HINTS = (
    "embed",
    "gte-",
    "/gte",
    "e5-",
    "bge-",
    "nomic-embed",
    "text-embedding",
    "minilm",
)
_RERANK_NAME_HINTS = ("rerank", "re-rank", "cross-encoder", "cross_encoder")


def _preferred_local_catalog_models(
    *,
    role: ProviderRole,
    query: str,
    settings: Settings,
) -> list[DiscoveredProviderModel]:
    """Surface Compose defaults even when they are outside Hub top-download pages."""

    preferred_ids: list[str] = []
    if role is ProviderRole.EMBEDDINGS:
        preferred_ids.append(settings.local_embedding_model)
    models: list[DiscoveredProviderModel] = []
    for model_id in preferred_ids:
        if not model_id or (query and query not in model_id.casefold()):
            continue
        models.append(
            DiscoveredProviderModel(
                model_id=model_id,
                display_name=model_id,
                capabilities=ModelCapabilities(
                    embeddings=role is ProviderRole.EMBEDDINGS,
                    chat=role is ProviderRole.GENERATION,
                    streaming=role is ProviderRole.GENERATION,
                    reranking=role is ProviderRole.RERANKING,
                    capability_source=CapabilitySource.INTERNAL_CATALOG,
                ),
                description="Configured local default for this deployment",
                metadata={"catalog": "local-default"},
            )
        )
    return models


def _name_suggests_role(model_id: str, role: str) -> bool | None:
    """Best-effort role guess from model ids when capabilities are still unknown."""

    needle = model_id.casefold()
    looks_embed = any(hint in needle for hint in _EMBEDDING_NAME_HINTS)
    looks_rerank = any(hint in needle for hint in _RERANK_NAME_HINTS)
    if role == "embeddings":
        if looks_embed:
            return True
        if looks_rerank:
            return False
        return None
    if role == "reranking":
        if looks_rerank:
            return True
        if looks_embed:
            return False
        return None
    if looks_embed or looks_rerank:
        return False
    return None


def _model_matches_discovery_role(
    *,
    model_id: str,
    capabilities: ModelCapabilities,
    role: str | None,
    assumed_role: str | None = None,
) -> bool:
    """Filter discovered models to the role the administrator asked for.

    Role-specific runtimes (for example dedicated vLLM chat/embed/rerank
    endpoints) may pass ``assumed_role`` because every model on that endpoint
    serves that lane even when provider metadata left capabilities blank.
    """

    if role is None:
        return True
    if assumed_role is not None:
        return assumed_role == role

    caps = capabilities
    if role == "generation":
        if caps.chat is True:
            return True
        if caps.embeddings is True or caps.reranking is True:
            return False
        hint = _name_suggests_role(model_id, role)
        return True if hint is None else hint
    if role == "embeddings":
        if caps.embeddings is True:
            return True
        if caps.chat is True or caps.reranking is True:
            return False
        hint = _name_suggests_role(model_id, role)
        return True if hint is None else hint
    if caps.reranking is True:
        return True
    if caps.chat is True or caps.embeddings is True:
        return False
    hint = _name_suggests_role(model_id, role)
    return True if hint is None else hint


def _connection_fields(
    provider_type: ProviderType,
    keys: tuple[str, ...],
) -> list[ProviderFormFieldPublic]:
    labels = {
        "api_key": "API key",
        "bearer_token": "Bearer token",
        "base_url": "Base URL",
        "endpoint": "Endpoint",
        "api_version": "API version",
        "deployment": "Deployment",
        "application_title": "Application title",
        "application_url": "Application URL",
        "account_id": "Account ID",
        "api_token": "API token",
        "model_id": "Default local model ID",
    }
    local_credential = provider_type in {
        ProviderType.OLLAMA,
        ProviderType.VLLM,
    }
    optional_keys = {"base_url", "application_title", "application_url", "device", "model_id"}

    def field_help(key: str) -> str | None:
        if key == "base_url":
            return {
                ProviderType.OLLAMA: "Optional; defaults to the internal Ollama service.",
                ProviderType.INFINITY: "Optional; defaults to the internal Infinity service using the configured embedding model.",
                ProviderType.VLLM: "Defaults to the role you are setting up: vllm-chat, vllm-embeddings, or vllm-reranker.",
            }.get(provider_type)
        if key == "device":
            return "Optional local device override, for example cuda or cpu."
        if key == "model_id":
            return "Optional Hugging Face model ID. Search the public catalog above to choose one."
        return None

    return [
        ProviderFormFieldPublic(
            key=key,
            label=labels.get(key, key.replace("_", " ").title()),
            type="password"
            if key in {"api_key", "bearer_token", "api_token"}
            else "url"
            if "url" in key or key == "endpoint"
            else "text",
            required=key not in optional_keys
            and not (local_credential and key in {"api_key", "bearer_token"}),
            secret=key in {"api_key", "bearer_token", "api_token"},
            help_text=field_help(key),
            default_value=_DEFAULT_LOCAL_ENDPOINTS.get(provider_type)
            if key == "base_url"
            else None,
        )
        for key in keys
    ]


@router.get("/providers/catalog", response_model=ProviderCatalogResponse)
def provider_catalog(current_user: AdminOnly) -> ProviderCatalogResponse:
    del current_user
    settings = get_settings()
    return ProviderCatalogResponse(
        items=[
            ProviderCatalogEntryPublic(
                provider_type=descriptor.provider_type.value,
                display_name=descriptor.display_name,
                deployment_modes=["local"] if descriptor.is_local else ["cloud", "hybrid"],
                access_tier=descriptor.access_tier.value,
                sensitive_data_policy=descriptor.default_sensitive_data_policy.value,
                roles=sorted(role.value for role in descriptor.roles),
                connection_fields=_connection_fields(
                    descriptor.provider_type,
                    descriptor.connection_fields,
                ),
            )
            for descriptor in DEFAULT_PROVIDER_REGISTRY.list()
            if (
                not descriptor.is_local
                or descriptor.provider_type.value in settings.parsed_local_runtime_allowlist
            )
        ]
    )


@router.post("/provider-connections/test", response_model=ProviderModelsResponse)
async def test_provider_connection(
    payload: ProviderConnectionTestRequest,
    current_user: AdminOnly,
    session: DbSession,
) -> ProviderModelsResponse:
    try:
        # The test request is rolled back below, but PostgreSQL still enforces
        # the connection-name uniqueness constraint during the transaction.
        # Give the transient record an internal-only suffix so testing an
        # already-saved connection cannot fail with a duplicate-name error.
        temporary_payload = payload.model_copy(
            update={"name": f"{payload.name} [connection-test-{uuid4().hex[:8]}]"}
        )
        temporary = create_connection(
            session,
            payload=temporary_payload,
            actor=current_user,
            settings=get_settings(),
        )
        models = await discover_models(session, connection=temporary, settings=get_settings())
    except (ProviderConfigurationError, ProviderError) as error:
        session.rollback()
        raise _provider_error(error) from error
    session.rollback()
    return ProviderModelsResponse(items=[provider_model_public(model) for model in models])


@router.post(
    "/provider-connections/local-discovery",
    response_model=LocalProviderDiscoveryResponse,
)
async def discover_local_provider_models(
    payload: LocalProviderDiscoveryRequest,
    current_user: AdminOnly,
) -> LocalProviderDiscoveryResponse:
    """Search enabled local runtimes or public framework catalogs.

    This is intentionally read-only. Runtime mode probes operator-approved
    Compose services; catalog mode queries fixed public framework catalogs.
    A candidate still must be saved, discovered, and capability-validated on a
    durable connection before it can become a runtime profile.
    """

    del current_user
    settings = get_settings()
    requested_role = payload.role
    query = payload.query.strip().casefold() if payload.query else ""
    if payload.source == "catalog":
        role = ProviderRole(requested_role or "generation")
        catalog_items: list[LocalProviderDiscoveryItem] = []
        for framework in catalog_frameworks(payload.framework):
            provider_type = provider_for_framework(framework)
            if provider_type.value not in settings.parsed_local_runtime_allowlist:
                continue
            descriptor = DEFAULT_PROVIDER_REGISTRY.get(provider_type)
            if role not in descriptor.roles:
                continue
            display_name = catalog_provider_display_name(provider_type, role)
            try:
                _, models = await search_catalog(
                    framework=framework,
                    role=role,
                    query=query,
                )
                preferred = _preferred_local_catalog_models(
                    role=role, query=query, settings=settings
                )
                if preferred:
                    preferred_ids = {model.model_id for model in preferred}
                    models = [
                        *preferred,
                        *[model for model in models if model.model_id not in preferred_ids],
                    ]
                catalog_items.append(
                    LocalProviderDiscoveryItem(
                        provider_type=provider_type.value,
                        display_name=display_name,
                        base_url=(
                            _VLLM_ROLE_ENDPOINTS[role.value]
                            if provider_type is ProviderType.VLLM
                            else _DEFAULT_LOCAL_ENDPOINTS.get(provider_type)
                        ),
                        framework=framework,
                        source="catalog",
                        roles=[role.value],
                        status="available",
                        models=[
                            LocalDiscoveredModelPublic(
                                provider_type=provider_type.value,
                                provider_display_name=display_name,
                                provider_model_id=model.model_id,
                                display_name=model.display_name,
                                capabilities=model_capabilities_public(model.capabilities),
                                context_window=model.capabilities.context_window,
                                embedding_dimensions=model.capabilities.embedding_dimensions,
                                source="catalog",
                                installed=False,
                            )
                            for model in models
                        ],
                    )
                )
            except Exception:
                catalog_items.append(
                    LocalProviderDiscoveryItem(
                        provider_type=provider_type.value,
                        display_name=display_name,
                        base_url=(
                            _VLLM_ROLE_ENDPOINTS[role.value]
                            if provider_type is ProviderType.VLLM
                            else _DEFAULT_LOCAL_ENDPOINTS.get(provider_type)
                        ),
                        framework=framework,
                        source="catalog",
                        roles=[role.value],
                        status="unavailable",
                        error="The selected remote model catalog is unavailable.",
                    )
                )
        return LocalProviderDiscoveryResponse(items=catalog_items)
    items: list[LocalProviderDiscoveryItem] = []
    selected_frameworks = set(catalog_frameworks(payload.framework))
    for descriptor in DEFAULT_PROVIDER_REGISTRY.list():
        if (
            not descriptor.is_local
            or descriptor.provider_type.value not in settings.parsed_local_runtime_allowlist
        ):
            continue
        framework = _LOCAL_FRAMEWORK_BY_PROVIDER[descriptor.provider_type]
        if framework not in selected_frameworks:
            continue
        if requested_role and requested_role not in {role.value for role in descriptor.roles}:
            continue

        role_targets: list[str | None]
        targets: list[tuple[str, str, str | None, str | None]]
        if descriptor.provider_type is ProviderType.VLLM:
            role_targets = [requested_role] if requested_role else list(_VLLM_ROLE_ENDPOINTS)
            targets = [
                (
                    descriptor.provider_type.value,
                    f"{descriptor.display_name} · {role}",
                    _VLLM_ROLE_ENDPOINTS[role],
                    role,
                )
                for role in role_targets
                if role in _VLLM_ROLE_ENDPOINTS
            ]
        else:
            targets = [
                (
                    descriptor.provider_type.value,
                    descriptor.display_name,
                    _DEFAULT_LOCAL_ENDPOINTS.get(descriptor.provider_type),
                    None,
                )
            ]

        for target_type, display_name, base_url, assumed_role in targets:
            matched_role = assumed_role or requested_role
            item_roles = (
                [matched_role] if matched_role else sorted(role.value for role in descriptor.roles)
            )
            connection = ProviderConnection(
                name=f"local-discovery-{uuid4().hex}",
                provider_type=target_type,
                deployment_mode=ModelDeploymentMode.LOCAL,
                base_url=base_url,
                connection_settings_json={},
            )
            try:
                adapter = adapter_for_connection(connection, settings=settings)
                models = await adapter.discover_models()
                candidates = [
                    model
                    for model in models
                    if (
                        (
                            not query
                            or query in model.model_id.casefold()
                            or query in model.display_name.casefold()
                        )
                        and _model_matches_discovery_role(
                            model_id=model.model_id,
                            capabilities=model.capabilities,
                            role=requested_role,
                            assumed_role=assumed_role,
                        )
                    )
                ]
                if not candidates:
                    continue
                items.append(
                    LocalProviderDiscoveryItem(
                        provider_type=target_type,
                        display_name=display_name,
                        base_url=base_url,
                        framework=framework,
                        source="runtime",
                        roles=item_roles,
                        status="available",
                        models=[
                            LocalDiscoveredModelPublic(
                                provider_type=target_type,
                                provider_display_name=display_name,
                                provider_model_id=model.model_id,
                                display_name=model.display_name,
                                capabilities=model_capabilities_public(model.capabilities),
                                context_window=model.capabilities.context_window,
                                embedding_dimensions=model.capabilities.embedding_dimensions,
                                source="runtime",
                                installed=True,
                            )
                            for model in candidates
                        ],
                    )
                )
            except ProviderError as error:
                items.append(
                    LocalProviderDiscoveryItem(
                        provider_type=target_type,
                        display_name=display_name,
                        base_url=base_url,
                        framework=framework,
                        source="runtime",
                        roles=item_roles,
                        status="unavailable",
                        error=str(error),
                    )
                )
            except Exception:
                items.append(
                    LocalProviderDiscoveryItem(
                        provider_type=target_type,
                        display_name=display_name,
                        base_url=base_url,
                        framework=framework,
                        source="runtime",
                        roles=item_roles,
                        status="unavailable",
                        error="Unable to reach this local runtime.",
                    )
                )
    return LocalProviderDiscoveryResponse(items=items)


@router.post(
    "/provider-connections",
    response_model=ProviderConnectionResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_provider_connection(
    payload: ProviderConnectionCreate,
    current_user: AdminOnly,
    session: DbSession,
) -> ProviderConnectionResponse:
    try:
        connection = create_connection(
            session, payload=payload, actor=current_user, settings=get_settings()
        )
        session.commit()
        session.refresh(connection)
    except ProviderConfigurationError as error:
        session.rollback()
        raise _provider_error(error) from error
    except IntegrityError as error:
        session.rollback()
        raise HTTPException(
            status_code=409, detail="A provider connection with that name exists"
        ) from error
    return ProviderConnectionResponse(connection=provider_connection_public(connection))


@router.get("/provider-connections", response_model=ProviderConnectionListResponse)
def list_provider_connections(
    current_user: AdminOnly, session: DbSession
) -> ProviderConnectionListResponse:
    del current_user
    connections = list(
        session.scalars(
            select(ProviderConnection)
            .where(ProviderConnection.status != ProviderConnectionStatus.DISABLED)
            .order_by(ProviderConnection.name)
        )
    )
    return ProviderConnectionListResponse(
        items=[provider_connection_public(connection) for connection in connections]
    )


@router.get("/provider-connections/{connection_id}", response_model=ProviderConnectionResponse)
def read_provider_connection(
    connection_id: str,
    current_user: AdminOnly,
    session: DbSession,
) -> ProviderConnectionResponse:
    del current_user
    return ProviderConnectionResponse(
        connection=provider_connection_public(_connection_or_404(session, connection_id))
    )


@router.patch("/provider-connections/{connection_id}", response_model=ProviderConnectionResponse)
def update_provider_connection(
    connection_id: str,
    payload: ProviderConnectionPatch,
    current_user: AdminOnly,
    session: DbSession,
) -> ProviderConnectionResponse:
    connection = _connection_or_404(session, connection_id)
    if payload.name is not None:
        connection.name = " ".join(payload.name.split())
    if payload.base_url is not None:
        connection.base_url = payload.base_url.strip() or None
    if payload.credential is not None:
        try:
            ciphertext, hint = _encrypt_credential(
                payload.credential.get_secret_value(), settings=get_settings()
            )
        except ProviderConfigurationError as error:
            raise _provider_error(error) from error
        connection.credential_ciphertext = ciphertext
        connection.secret_hint = hint
    if payload.connection_settings is not None:
        try:
            normalized_settings, endpoint = normalize_connection_settings(
                connection.provider_type, payload.connection_settings
            )
        except ProviderConfigurationError as error:
            raise _provider_error(error) from error
        connection.connection_settings_json = {
            key: value for key, value in normalized_settings.items()
        }
        if endpoint is not None and payload.base_url is None:
            connection.base_url = endpoint
    if payload.sensitive_data_policy is not None:
        try:
            proposed_policy = SensitiveDataPolicy(payload.sensitive_data_policy)
        except ValueError as error:
            raise HTTPException(
                status_code=422, detail="The sensitive-data policy is invalid"
            ) from error
        if proposed_policy is SensitiveDataPolicy.APPROVED and not payload.privacy_acknowledged:
            raise HTTPException(
                status_code=422, detail="Explicit privacy acknowledgement is required"
            )
        connection.sensitive_data_policy = proposed_policy
    if payload.allow_local_to_cloud_fallback is not None:
        if payload.allow_local_to_cloud_fallback and not payload.privacy_acknowledged:
            raise HTTPException(
                status_code=422, detail="Explicit privacy acknowledgement is required"
            )
        connection.allow_local_to_cloud_fallback = payload.allow_local_to_cloud_fallback
    try:
        session.commit()
        session.refresh(connection)
    except IntegrityError as error:
        session.rollback()
        raise HTTPException(
            status_code=409, detail="A provider connection with that name exists"
        ) from error
    return ProviderConnectionResponse(connection=provider_connection_public(connection))


@router.delete("/provider-connections/{connection_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_provider_connection(
    connection_id: str, current_user: AdminOnly, session: DbSession
) -> None:
    connection = _connection_or_404(session, connection_id)

    # Runtime configurations are immutable and intentionally retain their
    # profile references for audit/history.  A connection that has ever been
    # used by a profile therefore cannot always be physically deleted.  Keep
    # that history intact by retiring the connection and disabling its
    # profiles; the inventory endpoint hides retired connections so they do
    # not reappear after the request or a page reload.
    profiles = list(
        session.scalars(
            select(ModelProfile).where(ModelProfile.provider_connection_id == connection.id)
        )
    )
    active = current_runtime_configuration(session)
    required_profile_ids = {
        profile_id
        for profile_id in (
            active.generation_profile_id if active is not None else None,
            active.embedding_profile_id if active is not None else None,
        )
        if profile_id is not None
    }
    if any(profile.id in required_profile_ids for profile in profiles):
        raise HTTPException(
            status_code=409,
            detail=(
                "This provider connection supplies the active generation or embeddings role. "
                "Activate a replacement profile before deleting it."
            ),
        )

    if profiles:
        connection.status = ProviderConnectionStatus.DISABLED
        for profile in profiles:
            profile.is_enabled = False
        record_audit_event(
            session,
            action="provider_connection.deleted",
            resource_type="provider_connection",
            resource_id=connection.id,
            actor_id=current_user.id,
            metadata={"retained_for_runtime_history": True, "profiles_disabled": len(profiles)},
        )
    else:
        session.delete(connection)
        record_audit_event(
            session,
            action="provider_connection.deleted",
            resource_type="provider_connection",
            resource_id=connection.id,
            actor_id=current_user.id,
            metadata={"retained_for_runtime_history": False, "profiles_disabled": 0},
        )
    try:
        session.commit()
    except IntegrityError as error:
        session.rollback()
        raise HTTPException(
            status_code=409, detail="The provider connection is referenced by a profile"
        ) from error


@router.post(
    "/provider-connections/{connection_id}/discover-models", response_model=ProviderModelsResponse
)
async def discover_connection_models(
    connection_id: str,
    current_user: AdminOnly,
    session: DbSession,
) -> ProviderModelsResponse:
    del current_user
    connection = _connection_or_404(session, connection_id)
    try:
        models = await discover_models(session, connection=connection, settings=get_settings())
        session.commit()
    except ProviderError as error:
        session.rollback()
        raise _provider_error(error) from error
    return ProviderModelsResponse(items=[provider_model_public(model) for model in models])


@router.post(
    "/provider-connections/{connection_id}/models/pull", response_model=ProviderModelsResponse
)
async def pull_connection_ollama_model(
    connection_id: str,
    payload: OllamaModelPullRequest,
    current_user: AdminOnly,
    session: DbSession,
) -> ProviderModelsResponse:
    connection = _connection_or_404(session, connection_id)
    try:
        models = await pull_ollama_model(
            session,
            connection=connection,
            model_id=payload.model_id,
            settings=get_settings(),
        )
        record_audit_event(
            session,
            action="provider_connection.ollama_model_pulled",
            resource_type="provider_connection",
            resource_id=connection.id,
            actor_id=current_user.id,
            metadata={"model_id": payload.model_id},
        )
        session.commit()
    except (ProviderConfigurationError, ProviderError) as error:
        session.rollback()
        raise _provider_error(error) from error
    return ProviderModelsResponse(items=[provider_model_public(model) for model in models])


@router.get("/provider-connections/{connection_id}/models", response_model=ProviderModelsResponse)
def list_connection_models(
    connection_id: str,
    current_user: AdminOnly,
    session: DbSession,
    zero_price_only: bool = Query(default=False),
) -> ProviderModelsResponse:
    del current_user
    _connection_or_404(session, connection_id)
    models = list(
        session.scalars(
            select(ProviderModel)
            .where(ProviderModel.provider_connection_id == connection_id)
            .order_by(ProviderModel.display_name)
        )
    )
    if zero_price_only:
        models = [model for model in models if is_zero_cost_model(model)]
    return ProviderModelsResponse(items=[provider_model_public(model) for model in models])


@router.post(
    "/provider-connections/{connection_id}/models/{model_id:path}/validate",
    response_model=ModelValidationResponse,
)
async def validate_connection_model(
    connection_id: str,
    model_id: str,
    current_user: AdminOnly,
    session: DbSession,
) -> ModelValidationResponse:
    del current_user
    connection = _connection_or_404(session, connection_id)
    try:
        model = await validate_model(
            session, connection=connection, model_id=model_id, settings=get_settings()
        )
        session.commit()
    except ProviderError as error:
        session.rollback()
        raise _provider_error(error) from error
    return ModelValidationResponse(model=provider_model_public(model))


@router.post(
    "/model-profiles", response_model=ModelProfileResponse, status_code=status.HTTP_201_CREATED
)
def create_profile(
    payload: ModelProfileCreate,
    current_user: AdminOnly,
    session: DbSession,
) -> ModelProfileResponse:
    try:
        profile = create_model_profile(session, payload=payload, actor=current_user)
        session.commit()
        session.refresh(profile)
    except ProviderConfigurationError as error:
        session.rollback()
        raise _provider_error(error) from error
    except IntegrityError as error:
        session.rollback()
        raise HTTPException(
            status_code=409, detail="A model profile with that name exists"
        ) from error
    return ModelProfileResponse(profile=model_profile_public(profile, session))


@router.get("/model-profiles", response_model=ModelProfileListResponse)
def list_model_profiles(current_user: AdminOnly, session: DbSession) -> ModelProfileListResponse:
    del current_user
    profiles = list(session.scalars(select(ModelProfile).order_by(ModelProfile.name)))
    return ModelProfileListResponse(
        items=[model_profile_public(profile, session) for profile in profiles]
    )


@router.post(
    "/embedding-indexes/rebuild",
    response_model=EmbeddingIndexResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def rebuild_embedding_index(
    payload: EmbeddingIndexRebuildRequest,
    current_user: AdminOnly,
    session: DbSession,
) -> EmbeddingIndexResponse:
    try:
        index = start_embedding_rebuild(
            session,
            embedding_profile_id=payload.embedding_profile_id,
            dimensions=payload.dimensions,
            actor=current_user,
        )
        session.commit()
        session.refresh(index)
    except ProviderConfigurationError as error:
        session.rollback()
        raise _provider_error(error) from error
    return EmbeddingIndexResponse(index=_embedding_index_public(session, index))


@router.get("/embedding-indexes", response_model=EmbeddingIndexListResponse)
def list_embedding_indexes(
    current_user: AdminOnly, session: DbSession
) -> EmbeddingIndexListResponse:
    del current_user
    indexes = list(session.scalars(select(EmbeddingIndex).order_by(EmbeddingIndex.version.desc())))
    return EmbeddingIndexListResponse(
        items=[_embedding_index_public(session, index) for index in indexes]
    )


@router.post("/embedding-indexes/{version}/activate", response_model=EmbeddingIndexResponse)
def activate_embedding_index_route(
    version: int,
    current_user: AdminOnly,
    session: DbSession,
) -> EmbeddingIndexResponse:
    try:
        index = activate_embedding_index(session, version=version, actor=current_user)
        session.commit()
        session.refresh(index)
    except ProviderConfigurationError as error:
        session.rollback()
        raise _provider_error(error) from error
    return EmbeddingIndexResponse(index=_embedding_index_public(session, index))


@router.patch("/model-profiles/{profile_id}", response_model=ModelProfileResponse)
def update_profile(
    profile_id: str,
    payload: ModelProfilePatch,
    current_user: AdminOnly,
    session: DbSession,
) -> ModelProfileResponse:
    profile = _profile_or_404(session, profile_id)
    if payload.is_enabled is False and profile.is_enabled:
        active = current_runtime_configuration(session)
        if (
            active is not None
            and profile.role.value == "generation"
            and active.generation_profile_id == profile.id
        ):
            raise HTTPException(
                status_code=409,
                detail="The active generation profile cannot be disabled; activate a replacement first",
            )
        if (
            active is not None
            and profile.role.value == "embeddings"
            and active.embedding_profile_id == profile.id
        ):
            raise HTTPException(
                status_code=409,
                detail="The active embeddings profile cannot be disabled; activate a replacement first",
            )
    changed_fields: dict[str, object] = {}
    if payload.name is not None:
        normalized_name = " ".join(payload.name.split())
        if normalized_name != profile.name:
            profile.name = normalized_name
            changed_fields["name"] = "updated"
    if payload.settings is not None and payload.settings != profile.settings_json:
        profile.settings_json = payload.settings
        changed_fields["settings"] = "updated"
    if payload.is_enabled is not None and payload.is_enabled != profile.is_enabled:
        profile.is_enabled = payload.is_enabled
        changed_fields["is_enabled"] = payload.is_enabled
    if changed_fields:
        record_audit_event(
            session,
            action="model_profile.updated",
            resource_type="model_profile",
            resource_id=profile.id,
            actor_id=current_user.id,
            metadata={"role": profile.role.value, **changed_fields},
        )
    try:
        session.commit()
        session.refresh(profile)
    except IntegrityError as error:
        session.rollback()
        raise HTTPException(
            status_code=409, detail="A model profile with that name exists"
        ) from error
    return ModelProfileResponse(profile=model_profile_public(profile, session))


@router.delete("/model-profiles/{profile_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_profile(profile_id: str, current_user: AdminOnly, session: DbSession) -> None:
    del current_user
    profile = _profile_or_404(session, profile_id)
    session.delete(profile)
    try:
        session.commit()
    except IntegrityError as error:
        session.rollback()
        raise HTTPException(
            status_code=409, detail="The model profile is referenced by a configuration"
        ) from error


@router.get("/assistant/status", response_model=AssistantStatusResponse)
def read_assistant_status(
    current_user: CurrentUser,
    session: DbSession,
) -> AssistantStatusResponse:
    """Patient-safe readiness for chat; any authenticated principal may call it."""

    del current_user
    return patient_facing_assistant_status(session)


@router.get("/runtime-configurations/current", response_model=RuntimeConfigurationResponse)
def read_current_runtime_configuration(
    current_user: AdminOnly,
    session: DbSession,
) -> RuntimeConfigurationResponse:
    del current_user
    config = current_runtime_configuration(session)
    return RuntimeConfigurationResponse(
        configuration=runtime_public(session, config) if config else None
    )


@router.post("/runtime-configurations/validate", response_model=RuntimeConfigurationValidation)
def validate_runtime(
    payload: RuntimeConfigurationInput,
    current_user: AdminOnly,
    session: DbSession,
) -> RuntimeConfigurationValidation:
    del current_user
    return validate_runtime_configuration(session, payload=payload)


@router.post("/runtime-configurations/activate", response_model=RuntimeConfigurationResponse)
def activate_runtime(
    payload: RuntimeConfigurationInput,
    current_user: AdminOnly,
    session: DbSession,
) -> RuntimeConfigurationResponse:
    try:
        config = activate_runtime_configuration(session, payload=payload, actor=current_user)
        session.commit()
        session.refresh(config)
    except ProviderConfigurationError as error:
        session.rollback()
        raise _provider_error(error) from error
    return RuntimeConfigurationResponse(configuration=runtime_public(session, config))


@router.get("/runtime-configurations/history", response_model=RuntimeConfigurationListResponse)
def runtime_history(
    current_user: AdminOnly, session: DbSession
) -> RuntimeConfigurationListResponse:
    del current_user
    configs = list(
        session.scalars(select(RuntimeConfiguration).order_by(RuntimeConfiguration.version.desc()))
    )
    return RuntimeConfigurationListResponse(
        items=[runtime_public(session, config) for config in configs]
    )


@router.post(
    "/runtime-configurations/{version}/rollback", response_model=RuntimeConfigurationResponse
)
def rollback_runtime(
    version: int,
    current_user: AdminOnly,
    session: DbSession,
) -> RuntimeConfigurationResponse:
    try:
        config = rollback_runtime_configuration(session, version=version, actor=current_user)
        session.commit()
        session.refresh(config)
    except ProviderConfigurationError as error:
        session.rollback()
        raise _provider_error(error) from error
    return RuntimeConfigurationResponse(configuration=runtime_public(session, config))

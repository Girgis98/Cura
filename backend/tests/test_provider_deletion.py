from __future__ import annotations

import pytest
from app.api.v1.providers import delete_provider_connection, list_provider_connections
from app.models.domain import AuditEvent, ModelProfile, ProviderConnection, RuntimeConfiguration
from app.models.enums import (
    AccessTier,
    DeploymentMode,
    ModelProfileRole,
    ProviderConnectionStatus,
    SensitiveDataPolicy,
)
from app.models.user import User, UserRole, UserStatus
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session


@pytest.fixture()
def provider_session() -> Session:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    # Keep this focused on the provider lifecycle tables; the complete domain
    # metadata includes PostgreSQL-only vector/full-text columns.
    for table in (
        User.__table__,
        ProviderConnection.__table__,
        ModelProfile.__table__,
        RuntimeConfiguration.__table__,
        AuditEvent.__table__,
    ):
        table.create(engine)
    session = Session(engine)
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def _admin(session: Session) -> User:
    user = User(
        id="admin-id",
        email="admin@example.test",
        display_name="Admin",
        password_hash="hash",
        role=UserRole.ADMIN,
        status=UserStatus.ACTIVE,
    )
    session.add(user)
    session.commit()
    return user


def _connection(session: Session, *, identifier: str = "connection-id") -> ProviderConnection:
    connection = ProviderConnection(
        id=identifier,
        name=f"Connection {identifier}",
        provider_type="vllm",
        deployment_mode=DeploymentMode.LOCAL,
        connection_settings_json={},
        status=ProviderConnectionStatus.VALID,
        sensitive_data_policy=SensitiveDataPolicy.UNREVIEWED,
        access_tier=AccessTier.LOCAL,
        allow_local_to_cloud_fallback=False,
        created_by="admin-id",
    )
    session.add(connection)
    session.commit()
    return connection


def _profile(
    session: Session,
    *,
    connection: ProviderConnection,
    profile_id: str,
    role: ModelProfileRole,
    enabled: bool = True,
) -> ModelProfile:
    profile = ModelProfile(
        id=profile_id,
        name=f"Profile {profile_id}",
        role=role,
        provider_connection_id=connection.id,
        provider_model_id="model-id",
        settings_json={},
        is_enabled=enabled,
    )
    session.add(profile)
    session.commit()
    return profile


def test_delete_retires_referenced_connection_and_hides_it(provider_session: Session) -> None:
    admin = _admin(provider_session)
    connection = _connection(provider_session)
    profile = _profile(
        provider_session,
        connection=connection,
        profile_id="reranker-profile",
        role=ModelProfileRole.RERANKING,
    )
    provider_session.add(
        RuntimeConfiguration(
            id="runtime-id",
            version=1,
            generation_profile_id=None,
            embedding_profile_id=None,
            reranking_profile_id=profile.id,
            safety_profile_id=None,
            deployment_mode=DeploymentMode.LOCAL,
            privacy_policy_json={},
            is_active=True,
        )
    )
    provider_session.commit()

    delete_provider_connection(connection.id, admin, provider_session)

    provider_session.refresh(connection)
    provider_session.refresh(profile)
    assert connection.status is ProviderConnectionStatus.DISABLED
    assert profile.is_enabled is False
    assert list_provider_connections(admin, provider_session).items == []


def test_delete_rejects_active_required_connection(provider_session: Session) -> None:
    admin = _admin(provider_session)
    connection = _connection(provider_session, identifier="required-connection")
    profile = _profile(
        provider_session,
        connection=connection,
        profile_id="generation-profile",
        role=ModelProfileRole.GENERATION,
    )
    provider_session.add(
        RuntimeConfiguration(
            id="required-runtime-id",
            version=1,
            generation_profile_id=profile.id,
            embedding_profile_id=None,
            reranking_profile_id=None,
            safety_profile_id=None,
            deployment_mode=DeploymentMode.LOCAL,
            privacy_policy_json={},
            is_active=True,
        )
    )
    provider_session.commit()

    with pytest.raises(HTTPException) as error:
        delete_provider_connection(connection.id, admin, provider_session)

    assert error.value.status_code == 409
    provider_session.refresh(connection)
    assert connection.status is ProviderConnectionStatus.VALID


def test_delete_hard_deletes_unused_connection(provider_session: Session) -> None:
    admin = _admin(provider_session)
    connection = _connection(provider_session, identifier="unused-connection")

    delete_provider_connection(connection.id, admin, provider_session)

    assert provider_session.get(ProviderConnection, connection.id) is None
    assert list_provider_connections(admin, provider_session).items == []

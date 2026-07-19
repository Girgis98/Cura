"""Assistant readiness and configuration-unavailable response classification."""

from __future__ import annotations

from collections.abc import Generator

import pytest
from app.models.domain import ModelProfile, ProviderConnection, RuntimeConfiguration
from app.models.enums import (
    AccessTier,
    DeploymentMode,
    MessageResponseKind,
    ModelProfileRole,
    ProviderConnectionStatus,
    SensitiveDataPolicy,
)
from app.models.user import User, UserRole, UserStatus
from app.providers.service import patient_facing_assistant_status
from app.rag.workflow import _CONFIGURATION_UNAVAILABLE
from sqlalchemy import create_engine
from sqlalchemy.orm import Session


@pytest.fixture()
def readiness_session() -> Generator[Session, None, None]:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    for table in (
        User.__table__,
        ProviderConnection.__table__,
        ModelProfile.__table__,
        RuntimeConfiguration.__table__,
    ):
        table.create(engine)
    session = Session(engine)
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def test_configuration_unavailable_is_distinct_from_evidence_labels() -> None:
    assert MessageResponseKind.PROVIDER_NOT_CONFIGURED.value == "provider_not_configured"
    assert "insufficient" not in MessageResponseKind.PROVIDER_NOT_CONFIGURED.value
    assert "provider setup" in _CONFIGURATION_UNAVAILABLE.lower()
    assert "representative" in _CONFIGURATION_UNAVAILABLE.lower()


def test_patient_facing_assistant_status_not_ready_without_runtime(
    readiness_session: Session,
) -> None:
    status = patient_facing_assistant_status(readiness_session)
    assert status.ready is False
    assert status.deployment_mode is None


def test_patient_facing_assistant_status_ready_with_approved_generation(
    readiness_session: Session,
) -> None:
    admin = User(
        id="admin-id",
        email="admin@example.test",
        display_name="Admin",
        password_hash="hash",
        role=UserRole.ADMIN,
        status=UserStatus.ACTIVE,
    )
    connection = ProviderConnection(
        id="connection-id",
        name="Local generation",
        provider_type="ollama",
        deployment_mode=DeploymentMode.LOCAL,
        connection_settings_json={},
        status=ProviderConnectionStatus.VALID,
        sensitive_data_policy=SensitiveDataPolicy.APPROVED,
        access_tier=AccessTier.LOCAL,
        allow_local_to_cloud_fallback=False,
        created_by="admin-id",
    )
    profile = ModelProfile(
        id="generation-profile",
        name="Generation",
        role=ModelProfileRole.GENERATION,
        provider_connection_id=connection.id,
        provider_model_id="llama",
        settings_json={},
        is_enabled=True,
    )
    runtime = RuntimeConfiguration(
        id="runtime-id",
        version=1,
        generation_profile_id=profile.id,
        embedding_profile_id=None,
        deployment_mode=DeploymentMode.LOCAL,
        privacy_policy_json={"context_leaves_private_environment": False},
        is_active=True,
    )
    readiness_session.add_all([admin, connection, profile, runtime])
    readiness_session.commit()

    status = patient_facing_assistant_status(readiness_session)
    assert status.ready is True
    assert status.deployment_mode == "local"
    assert status.sensitive_data_policy == "approved"
    assert status.context_leaves_private_environment is False

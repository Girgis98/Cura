from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace

from app.models.enums import (
    AccessTier,
    DeploymentMode,
    ProviderConnectionStatus,
    SensitiveDataPolicy,
)
from app.providers.base import CapabilitySource, ModelCapabilities
from app.providers.presentation import (
    capabilities_from_json,
    capabilities_json,
    model_capabilities_public,
    provider_connection_public,
    provider_model_public,
)
from app.providers.service import (
    provider_connection_public as legacy_provider_connection_public,
)


def test_capability_presentation_round_trips_provider_values_as_public_json() -> None:
    capabilities = ModelCapabilities(
        chat=True,
        embeddings=True,
        context_window=8_192,
        input_cost_per_million=Decimal("0.125"),
        output_cost_per_million=Decimal("0.5"),
        capability_source=CapabilitySource.RUNTIME_PROBE,
    )

    public = model_capabilities_public(capabilities)
    persisted = capabilities_json(capabilities)

    assert public.input_cost_per_million == 0.125
    assert public.output_cost_per_million == 0.5
    assert persisted["capability_source"] == "runtime_probe"
    assert capabilities_from_json(persisted) == public


def test_connection_and_model_presentation_keep_credentials_private() -> None:
    now = datetime.now(UTC)
    connection = SimpleNamespace(
        id="connection-1",
        name="Local embeddings",
        provider_type="infinity",
        deployment_mode=DeploymentMode.LOCAL,
        base_url="http://infinity:7997",
        connection_settings_json={"device": "cuda", "nested": {"ignored": True}},
        credential_ciphertext="must-not-leak",
        secret_hint="••••test",
        status=ProviderConnectionStatus.VALID,
        sensitive_data_policy=SensitiveDataPolicy.APPROVED,
        access_tier=AccessTier.LOCAL,
        last_validated_at=now,
        last_error_code=None,
        created_at=now,
        updated_at=now,
    )
    model = SimpleNamespace(
        id="model-1",
        provider_model_id="Alibaba-NLP/gte-Qwen2-1.5B-instruct",
        display_name="gte-Qwen2",
        capabilities_json={
            "chat": None,
            "streaming": None,
            "embeddings": True,
            "reranking": None,
            "structured_output": None,
            "tool_calling": None,
            "vision": None,
            "context_window": 32_768,
            "max_output_tokens": None,
            "embedding_dimensions": 1_536,
            "input_cost_per_million": None,
            "output_cost_per_million": None,
            "capability_source": "runtime_probe",
            "last_verified_at": None,
        },
        context_window=32_768,
        embedding_dimensions=1_536,
        pricing_json={"prompt": "0", "completion": "0"},
        last_validated_at=now,
        status="validated",
    )

    connection_public = provider_connection_public(connection)
    model_public = provider_model_public(model)

    assert connection_public.connection_settings == {"device": "cuda"}
    assert "credential_ciphertext" not in connection_public.model_dump()
    assert model_public.capabilities.embeddings is True
    assert model_public.pricing == {"prompt": "0", "completion": "0"}


def test_service_keeps_presentation_helper_compatibility_export() -> None:
    assert legacy_provider_connection_public is provider_connection_public

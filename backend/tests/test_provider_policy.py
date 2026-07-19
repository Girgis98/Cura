from __future__ import annotations

import pytest
from app.providers.base import (
    CapabilitySource,
    ModelCapabilities,
    ProviderErrorCode,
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
    can_use_provider,
    default_sensitive_data_policy,
)
from app.providers.registry import (
    CATALOG_DESCRIPTORS,
    DEFAULT_PROVIDER_REGISTRY,
    ProviderDescriptor,
    ProviderIntegrationFamily,
    ProviderNotFoundError,
    ProviderRegistry,
)


def test_provider_policy_reuses_persisted_policy_enums() -> None:
    """Provider policy and database persistence share one canonical vocabulary."""

    from app.models.enums import AccessTier as PersistedAccessTier
    from app.models.enums import SensitiveDataPolicy as PersistedSensitiveDataPolicy

    assert AccessTier is PersistedAccessTier
    assert SensitiveDataPolicy is PersistedSensitiveDataPolicy


def test_catalog_contains_full_and_descriptor_provider_scope() -> None:
    expected = {
        ProviderType.OPENAI,
        ProviderType.AZURE_OPENAI,
        ProviderType.ANTHROPIC,
        ProviderType.GEMINI,
        ProviderType.OPENROUTER,
        ProviderType.GROQ,
        ProviderType.OLLAMA,
        ProviderType.HUGGING_FACE_LOCAL,
        ProviderType.INFINITY,
        ProviderType.VLLM,
        ProviderType.OPENAI_COMPATIBLE,
        ProviderType.MISTRAL,
        ProviderType.CEREBRAS,
        ProviderType.GITHUB_MODELS,
        ProviderType.CLOUDFLARE_WORKERS_AI,
        ProviderType.HUGGING_FACE_INFERENCE,
        ProviderType.NVIDIA_NIM,
    }

    assert expected <= {descriptor.provider_type for descriptor in CATALOG_DESCRIPTORS}
    assert DEFAULT_PROVIDER_REGISTRY.get(ProviderType.OLLAMA).is_local
    assert DEFAULT_PROVIDER_REGISTRY.get(ProviderType.HUGGING_FACE_LOCAL).is_local
    assert DEFAULT_PROVIDER_REGISTRY.get(ProviderType.INFINITY).is_local
    openrouter = DEFAULT_PROVIDER_REGISTRY.get("openrouter")
    assert openrouter.integration_family is ProviderIntegrationFamily.GATEWAY
    assert ProviderRole.RERANKING in DEFAULT_PROVIDER_REGISTRY.get(ProviderType.VLLM).roles


def test_local_framework_roles_are_independent_and_not_mislabeled() -> None:
    """Local Hugging Face can serve all lanes; Infinity is embeddings-only."""

    hugging_face_roles = DEFAULT_PROVIDER_REGISTRY.get(ProviderType.HUGGING_FACE_LOCAL).roles
    assert {
        ProviderRole.GENERATION,
        ProviderRole.EMBEDDINGS,
        ProviderRole.RERANKING,
    } <= hugging_face_roles
    assert DEFAULT_PROVIDER_REGISTRY.get(ProviderType.INFINITY).roles == frozenset(
        {ProviderRole.EMBEDDINGS}
    )


def test_registry_rejects_duplicates_and_unknown_provider_types() -> None:
    descriptor = ProviderDescriptor(
        provider_type=ProviderType.OPENAI,
        display_name="OpenAI",
        integration_family=ProviderIntegrationFamily.NATIVE_LANGCHAIN,
        roles=frozenset({ProviderRole.GENERATION}),
        access_tier=AccessTier.PAID,
        connection_fields=("api_key",),
    )
    with pytest.raises(ValueError):
        ProviderRegistry((descriptor, descriptor))
    with pytest.raises(ProviderNotFoundError):
        DEFAULT_PROVIDER_REGISTRY.get("not-a-provider")


@pytest.mark.parametrize(
    ("tier", "expected"),
    (
        (AccessTier.LOCAL, SensitiveDataPolicy.UNREVIEWED),
        (AccessTier.PAID, SensitiveDataPolicy.UNREVIEWED),
        (AccessTier.UNKNOWN, SensitiveDataPolicy.UNREVIEWED),
        (AccessTier.PERMANENT_FREE, SensitiveDataPolicy.DEMO_ONLY),
        (AccessTier.FREE_TIER, SensitiveDataPolicy.DEMO_ONLY),
        (AccessTier.TRIAL_CREDIT, SensitiveDataPolicy.DEMO_ONLY),
    ),
)
def test_access_tier_uses_conservative_default_policy(
    tier: AccessTier,
    expected: SensitiveDataPolicy,
) -> None:
    assert default_sensitive_data_policy(tier) is expected


def test_patient_traffic_requires_explicit_approval() -> None:
    unreviewed = ProviderUsagePolicy(
        access_tier=AccessTier.LOCAL,
        sensitive_data_policy=SensitiveDataPolicy.UNREVIEWED,
        is_local_provider=True,
    )
    approved = ProviderUsagePolicy(
        access_tier=AccessTier.PAID,
        sensitive_data_policy=SensitiveDataPolicy.APPROVED,
        is_local_provider=False,
    )

    with pytest.raises(ProviderPolicyViolation) as error:
        assert_provider_permitted(provider_policy=unreviewed, data_use=DataUse.PATIENT_FACING)
    assert error.value.code is ProviderErrorCode.PRIVACY_POLICY_BLOCKED
    assert can_use_provider(provider_policy=approved, data_use=DataUse.PATIENT_FACING)


def test_demo_and_deidentified_uses_have_separate_allowlists() -> None:
    demo_only = ProviderUsagePolicy(
        access_tier=AccessTier.FREE_TIER,
        sensitive_data_policy=SensitiveDataPolicy.DEMO_ONLY,
        is_local_provider=False,
    )
    deidentified_only = ProviderUsagePolicy(
        access_tier=AccessTier.PAID,
        sensitive_data_policy=SensitiveDataPolicy.DEIDENTIFIED_ONLY,
        is_local_provider=False,
    )

    assert can_use_provider(provider_policy=demo_only, data_use=DataUse.SYNTHETIC_DEMO)
    assert not can_use_provider(provider_policy=demo_only, data_use=DataUse.DEIDENTIFIED_EVALUATION)
    assert can_use_provider(
        provider_policy=deidentified_only,
        data_use=DataUse.DEIDENTIFIED_EVALUATION,
    )
    assert not can_use_provider(provider_policy=deidentified_only, data_use=DataUse.PATIENT_FACING)


def test_local_to_cloud_fallback_is_blocked_unless_explicitly_approved() -> None:
    cloud_target = ProviderUsagePolicy(
        access_tier=AccessTier.PAID,
        sensitive_data_policy=SensitiveDataPolicy.APPROVED,
        is_local_provider=False,
    )
    with pytest.raises(ProviderPolicyViolation):
        assert_provider_permitted(
            provider_policy=cloud_target,
            data_use=DataUse.PATIENT_FACING,
            fallback_from_local=True,
        )

    explicitly_approved_target = ProviderUsagePolicy(
        access_tier=AccessTier.PAID,
        sensitive_data_policy=SensitiveDataPolicy.APPROVED,
        is_local_provider=False,
        allow_local_to_cloud_fallback=True,
    )
    assert_provider_permitted(
        provider_policy=explicitly_approved_target,
        data_use=DataUse.PATIENT_FACING,
        fallback_from_local=True,
    )


def test_unknown_model_capabilities_remain_unknown() -> None:
    capabilities = ModelCapabilities(capability_source=CapabilitySource.INTERNAL_CATALOG)

    assert capabilities.chat is None
    assert capabilities.embeddings is None
    assert capabilities.reranking is None

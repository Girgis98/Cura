"""Privacy and access-tier policy for provider selection.

These rules are intentionally application-owned and run before a provider
adapter receives a prompt, retrieved passage, or credential.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from app.providers.base import ProviderError, ProviderErrorCode


class AccessTier(StrEnum):
    LOCAL = "local"
    PERMANENT_FREE = "permanent_free"
    FREE_TIER = "free_tier"
    TRIAL_CREDIT = "trial_credit"
    PAID = "paid"
    UNKNOWN = "unknown"


class SensitiveDataPolicy(StrEnum):
    APPROVED = "approved"
    DEIDENTIFIED_ONLY = "deidentified_only"
    DEMO_ONLY = "demo_only"
    BLOCKED = "blocked"
    UNREVIEWED = "unreviewed"


class DataUse(StrEnum):
    PATIENT_FACING = "patient_facing"
    SYNTHETIC_DEMO = "synthetic_demo"
    DEIDENTIFIED_EVALUATION = "deidentified_evaluation"


class DeploymentMode(StrEnum):
    FULLY_LOCAL = "fully_local"
    CLOUD = "cloud"
    HYBRID = "hybrid"


class ProviderPolicyViolation(ProviderError):
    """Normalized policy failure that must never trigger an alternate provider."""

    def __init__(self) -> None:
        super().__init__(
            ProviderErrorCode.PRIVACY_POLICY_BLOCKED,
            "The selected provider is not approved for this data use",
            retryable=False,
        )


@dataclass(frozen=True)
class ProviderUsagePolicy:
    """Persistable provider policy inputs used at request time."""

    access_tier: AccessTier
    sensitive_data_policy: SensitiveDataPolicy
    is_local_provider: bool
    allow_local_to_cloud_fallback: bool = False


def default_sensitive_data_policy(access_tier: AccessTier) -> SensitiveDataPolicy:
    """Return the conservative default for a newly configured provider."""

    if access_tier in {
        AccessTier.PERMANENT_FREE,
        AccessTier.FREE_TIER,
        AccessTier.TRIAL_CREDIT,
    }:
        return SensitiveDataPolicy.DEMO_ONLY
    return SensitiveDataPolicy.UNREVIEWED


def effective_sensitive_data_policy(
    *,
    access_tier: AccessTier,
    configured_policy: SensitiveDataPolicy | None,
) -> SensitiveDataPolicy:
    """Use conservative tier defaults until an administrator explicitly reviews it."""

    return configured_policy or default_sensitive_data_policy(access_tier)


def assert_provider_permitted(
    *,
    provider_policy: ProviderUsagePolicy,
    data_use: DataUse,
    fallback_from_local: bool = False,
) -> None:
    """Enforce sensitive-data use and explicit local-to-cloud fallback consent.

    ``fallback_from_local`` must be set by orchestration code only when a local
    primary provider failed.  A retry mechanism must not turn this into an
    implicit cloud fallback.
    """

    if (
        fallback_from_local
        and not provider_policy.is_local_provider
        and not provider_policy.allow_local_to_cloud_fallback
    ):
        raise ProviderPolicyViolation()

    allowed_policies = _allowed_policies_for(data_use)
    if provider_policy.sensitive_data_policy not in allowed_policies:
        raise ProviderPolicyViolation()


def can_use_provider(
    *,
    provider_policy: ProviderUsagePolicy,
    data_use: DataUse,
    fallback_from_local: bool = False,
) -> bool:
    """Boolean counterpart for UI previews; enforcement must use the assertion."""

    try:
        assert_provider_permitted(
            provider_policy=provider_policy,
            data_use=data_use,
            fallback_from_local=fallback_from_local,
        )
    except ProviderPolicyViolation:
        return False
    return True


def _allowed_policies_for(data_use: DataUse) -> frozenset[SensitiveDataPolicy]:
    if data_use is DataUse.PATIENT_FACING:
        return frozenset({SensitiveDataPolicy.APPROVED})
    if data_use is DataUse.SYNTHETIC_DEMO:
        return frozenset({SensitiveDataPolicy.APPROVED, SensitiveDataPolicy.DEMO_ONLY})
    if data_use is DataUse.DEIDENTIFIED_EVALUATION:
        return frozenset({SensitiveDataPolicy.APPROVED, SensitiveDataPolicy.DEIDENTIFIED_ONLY})
    raise ValueError(f"Unsupported data use: {data_use}")

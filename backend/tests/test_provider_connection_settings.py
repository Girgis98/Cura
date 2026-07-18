from __future__ import annotations

import ipaddress
from types import SimpleNamespace
from typing import cast

import pytest
from app.api.v1.providers import provider_catalog
from app.core.config import Settings
from app.providers.adapters import InfinityAdapter
from app.providers.registry import DEFAULT_PROVIDER_REGISTRY
from app.providers.service import (
    ProviderConfigurationError,
    adapter_for_connection,
    assert_local_provider_enabled,
    normalize_connection_settings,
)
from app.security.ssrf import ValidatedEndpoint


def test_catalog_connection_settings_persist_non_secret_provider_fields() -> None:
    settings, endpoint = normalize_connection_settings(
        "openrouter",
        {
            "application_title": "Cura private deployment",
            "application_url": "https://cura.example.test",
        },
    )

    assert endpoint is None
    assert settings == {
        "application_title": "Cura private deployment",
        "application_url": "https://cura.example.test",
    }


def test_endpoint_alias_is_consumed_as_base_url_not_persisted_json() -> None:
    settings, endpoint = normalize_connection_settings(
        "azure_openai",
        {
            "endpoint": "https://example.openai.azure.com/",
            "api_version": "2024-10-21",
            "deployment": "health-chat",
        },
    )

    assert endpoint == "https://example.openai.azure.com/"
    assert settings == {"api_version": "2024-10-21", "deployment": "health-chat"}


@pytest.mark.parametrize(
    "values",
    [
        {"api_key": "must-use-encrypted-credential"},
        {"unknown_field": "not-catalog-backed"},
        {"application_title": "unsafe\nheader"},
    ],
)
def test_connection_settings_reject_secrets_unknown_fields_and_header_injection(
    values: dict[str, str],
) -> None:
    with pytest.raises(ProviderConfigurationError):
        normalize_connection_settings("openrouter", values)


def test_disabled_local_runtime_cannot_be_configured() -> None:
    settings = Settings(local_runtime_allowlist="ollama")

    assert_local_provider_enabled(DEFAULT_PROVIDER_REGISTRY.get("ollama"), settings=settings)

    with pytest.raises(ProviderConfigurationError, match="disabled for this deployment"):
        assert_local_provider_enabled(DEFAULT_PROVIDER_REGISTRY.get("infinity"), settings=settings)


def test_provider_catalog_hides_local_runtimes_disabled_by_deployment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "app.api.v1.providers.get_settings", lambda: Settings(local_runtime_allowlist="ollama")
    )

    catalog = provider_catalog(cast(object, None))
    provider_types = {item.provider_type for item in catalog.items}

    assert "ollama" in provider_types
    assert "infinity" not in provider_types
    assert "vllm" not in provider_types
    assert "hugging_face_local" not in provider_types


def test_infinity_connection_uses_the_native_v2_adapter_and_upgrades_legacy_url(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen_urls: list[str] = []
    endpoint = ValidatedEndpoint(
        url="http://infinity:7997/",
        scheme="http",
        host="infinity",
        port=7997,
        resolved_addresses=(ipaddress.ip_address("172.19.0.5"),),
    )

    def validate(url: str, **_kwargs: object) -> ValidatedEndpoint:
        seen_urls.append(url)
        return endpoint

    monkeypatch.setattr("app.providers.adapters.validate_endpoint_url", validate)
    connection = SimpleNamespace(
        provider_type="infinity",
        base_url="http://infinity:7997/v1",
        credential_ciphertext=None,
    )

    adapter = adapter_for_connection(
        connection,
        settings=Settings(local_runtime_allowlist="infinity"),
    )

    assert isinstance(adapter, InfinityAdapter)
    assert seen_urls == ["http://infinity:7997/"]

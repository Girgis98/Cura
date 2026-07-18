from __future__ import annotations

import pytest
from app.providers.service import ProviderConfigurationError, normalize_connection_settings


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

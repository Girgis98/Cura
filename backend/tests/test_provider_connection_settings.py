from __future__ import annotations

import ipaddress
from types import SimpleNamespace
from typing import cast

import pytest
from app.api.v1.providers import discover_local_provider_models, provider_catalog
from app.core.config import Settings
from app.providers.adapters import InfinityAdapter
from app.providers.base import (
    CapabilitySource,
    ModelCapabilities,
    ProviderModel,
    ProviderRole,
    ProviderType,
)
from app.providers.registry import DEFAULT_PROVIDER_REGISTRY
from app.providers.service import (
    ProviderConfigurationError,
    adapter_for_connection,
    assert_local_provider_enabled,
    normalize_connection_settings,
)
from app.schemas.providers import LocalProviderDiscoveryRequest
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


def test_local_provider_catalog_exposes_internal_defaults_without_required_tokens(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "app.api.v1.providers.get_settings",
        lambda: Settings(local_runtime_allowlist="ollama,infinity,vllm,hugging_face_local"),
    )
    catalog = provider_catalog(cast(object, None))
    by_type = {item.provider_type: item for item in catalog.items}

    ollama_fields = {field.key: field for field in by_type["ollama"].connection_fields}
    vllm_fields = {field.key: field for field in by_type["vllm"].connection_fields}
    infinity_fields = {field.key: field for field in by_type["infinity"].connection_fields}

    assert ollama_fields["api_key"].required is False
    assert ollama_fields["base_url"].default_value == "http://ollama:11434"
    assert vllm_fields["bearer_token"].required is False
    assert "vllm-embeddings" in str(vllm_fields["base_url"].help_text)
    assert "role you are setting up" in str(vllm_fields["base_url"].help_text)
    assert infinity_fields["base_url"].default_value == "http://infinity:7997"


@pytest.mark.asyncio()
async def test_local_discovery_searches_role_specific_enabled_runtimes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "app.api.v1.providers.get_settings",
        lambda: Settings(local_runtime_allowlist="infinity,vllm"),
    )

    class FakeAdapter:
        async def discover_models(self) -> list[ProviderModel]:
            return [
                ProviderModel(
                    model_id="Alibaba-NLP/gte-Qwen2-1.5B-instruct",
                    display_name="GTE Qwen",
                    capabilities=ModelCapabilities(
                        embeddings=True,
                        capability_source=CapabilitySource.PROVIDER_METADATA,
                    ),
                )
            ]

    monkeypatch.setattr(
        "app.api.v1.providers.adapter_for_connection", lambda *_args, **_kwargs: FakeAdapter()
    )
    response = await discover_local_provider_models(
        LocalProviderDiscoveryRequest(role="embeddings", query="gte"),
        cast(object, None),
    )

    assert [item.display_name for item in response.items] == [
        "Infinity embeddings",
        "vLLM · embeddings",
    ]
    assert response.items[0].models[0].provider_model_id.endswith("instruct")
    assert response.items[1].base_url == "http://vllm-embeddings:8000/v1"


@pytest.mark.asyncio()
async def test_local_runtime_discovery_honors_framework_and_generation_role(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "app.api.v1.providers.get_settings",
        lambda: Settings(local_runtime_allowlist="hugging_face_local,ollama,vllm,infinity"),
    )
    seen_urls: list[str | None] = []

    class FakeAdapter:
        def __init__(self, *, base_url: str | None = None, **_kwargs: object) -> None:
            seen_urls.append(base_url)

        async def discover_models(self) -> list[ProviderModel]:
            return [
                ProviderModel(
                    model_id="Qwen/Qwen3.5-0.8B",
                    display_name="Qwen/Qwen3.5-0.8B",
                    capabilities=ModelCapabilities(
                        capability_source=CapabilitySource.PROVIDER_METADATA,
                    ),
                )
            ]

    def fake_adapter(connection: object, **_kwargs: object) -> FakeAdapter:
        base_url = getattr(connection, "base_url", None)
        return FakeAdapter(base_url=base_url if isinstance(base_url, str) else None)

    monkeypatch.setattr("app.api.v1.providers.adapter_for_connection", fake_adapter)
    response = await discover_local_provider_models(
        LocalProviderDiscoveryRequest(
            source="runtime",
            framework="vllm",
            role="generation",
        ),
        cast(object, None),
    )

    assert [item.display_name for item in response.items] == ["vLLM · generation"]
    assert response.items[0].framework == "vllm"
    assert response.items[0].roles == ["generation"]
    assert [model.provider_model_id for model in response.items[0].models] == [
        "Qwen/Qwen3.5-0.8B"
    ]
    assert seen_urls == ["http://vllm-chat:8000/v1"]


@pytest.mark.asyncio()
async def test_local_runtime_discovery_excludes_non_generation_models_for_shared_runtimes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "app.api.v1.providers.get_settings",
        lambda: Settings(local_runtime_allowlist="hugging_face_local,ollama"),
    )

    class HuggingFaceAdapter:
        async def discover_models(self) -> list[ProviderModel]:
            return [
                ProviderModel(
                    model_id="Alibaba-NLP/gte-Qwen2-1.5B-instruct",
                    display_name="GTE Qwen",
                    capabilities=ModelCapabilities(
                        capability_source=CapabilitySource.INTERNAL_CATALOG,
                    ),
                )
            ]

    class OllamaAdapter:
        async def discover_models(self) -> list[ProviderModel]:
            return [
                ProviderModel(
                    model_id="hf.co/unsloth/Qwen3.5-0.8B-GGUF:Q4_K_M",
                    display_name="hf.co/unsloth/Qwen3.5-0.8B-GGUF:Q4_K_M",
                    capabilities=ModelCapabilities(
                        capability_source=CapabilitySource.PROVIDER_METADATA,
                    ),
                )
            ]

    def fake_adapter(connection: object, **_kwargs: object) -> object:
        provider_type = getattr(connection, "provider_type", None)
        if provider_type == "ollama":
            return OllamaAdapter()
        return HuggingFaceAdapter()

    monkeypatch.setattr("app.api.v1.providers.adapter_for_connection", fake_adapter)
    response = await discover_local_provider_models(
        LocalProviderDiscoveryRequest(
            source="runtime",
            framework="all",
            role="generation",
        ),
        cast(object, None),
    )

    assert [item.display_name for item in response.items] == ["Ollama"]
    assert [model.provider_model_id for model in response.items[0].models] == [
        "hf.co/unsloth/Qwen3.5-0.8B-GGUF:Q4_K_M"
    ]


@pytest.mark.asyncio
async def test_local_catalog_discovery_searches_selected_framework_without_runtime_models(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "app.api.v1.providers.get_settings",
        lambda: Settings(local_runtime_allowlist="infinity,vllm"),
    )

    async def fake_catalog_search(
        *, framework: str, role: ProviderRole, query: str
    ) -> tuple[ProviderType, list[ProviderModel]]:
        assert framework == "vllm"
        assert role is ProviderRole.GENERATION
        assert query == "qwen"
        return ProviderType.VLLM, [
            ProviderModel(
                model_id="Qwen/Qwen2.5-1.5B-Instruct",
                display_name="Qwen/Qwen2.5-1.5B-Instruct",
                capabilities=ModelCapabilities(
                    chat=True, capability_source=CapabilitySource.PROVIDER_METADATA
                ),
            )
        ]

    monkeypatch.setattr("app.api.v1.providers.search_catalog", fake_catalog_search)
    response = await discover_local_provider_models(
        LocalProviderDiscoveryRequest(
            source="catalog",
            framework="vllm",
            role="generation",
            query="qwen",
        ),
        cast(object, None),
    )

    assert len(response.items) == 1
    item = response.items[0]
    assert item.source == "catalog"
    assert item.framework == "vllm"
    assert item.models[0].installed is False
    assert item.models[0].source == "catalog"


@pytest.mark.asyncio
async def test_local_catalog_discovery_prepends_configured_embedding_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "app.api.v1.providers.get_settings",
        lambda: Settings(
            local_runtime_allowlist="vllm",
            local_embedding_model="Alibaba-NLP/gte-Qwen2-1.5B-instruct",
        ),
    )

    async def fake_catalog_search(
        *, framework: str, role: ProviderRole, query: str
    ) -> tuple[ProviderType, list[ProviderModel]]:
        del framework, role, query
        return ProviderType.VLLM, [
            ProviderModel(
                model_id="BAAI/bge-small-en-v1.5",
                display_name="BAAI/bge-small-en-v1.5",
                capabilities=ModelCapabilities(
                    embeddings=True, capability_source=CapabilitySource.PROVIDER_METADATA
                ),
            )
        ]

    monkeypatch.setattr("app.api.v1.providers.search_catalog", fake_catalog_search)
    response = await discover_local_provider_models(
        LocalProviderDiscoveryRequest(
            source="catalog",
            framework="vllm",
            role="embeddings",
        ),
        cast(object, None),
    )

    assert [model.provider_model_id for model in response.items[0].models] == [
        "Alibaba-NLP/gte-Qwen2-1.5B-instruct",
        "BAAI/bge-small-en-v1.5",
    ]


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

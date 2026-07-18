from __future__ import annotations

import ipaddress
import json

import pytest
import respx
from app.providers.adapters import (
    InfinityAdapter,
    NativeHuggingFaceEmbeddingAdapter,
    OllamaAdapter,
    OpenAICompatibleAdapter,
)
from app.providers.base import (
    ChatMessage,
    ChatMessageRole,
    EmbeddingSettings,
    GenerationEventType,
    GenerationSettings,
    ProviderError,
    ProviderErrorCode,
)
from app.security.ssrf import ValidatedEndpoint
from httpx import Response


@pytest.fixture()
def validated_endpoint(monkeypatch: pytest.MonkeyPatch) -> None:
    endpoint = ValidatedEndpoint(
        url="https://provider.test/v1",
        scheme="https",
        host="provider.test",
        port=443,
        resolved_addresses=(ipaddress.ip_address("93.184.216.34"),),
    )
    monkeypatch.setattr(
        "app.providers.adapters.validate_endpoint_url", lambda *_args, **_kwargs: endpoint
    )


@pytest.fixture()
def infinity_endpoint(monkeypatch: pytest.MonkeyPatch) -> None:
    endpoint = ValidatedEndpoint(
        url="https://infinity.test/",
        scheme="https",
        host="infinity.test",
        port=443,
        resolved_addresses=(ipaddress.ip_address("93.184.216.34"),),
    )
    monkeypatch.setattr(
        "app.providers.adapters.validate_endpoint_url", lambda *_args, **_kwargs: endpoint
    )


@pytest.mark.asyncio()
@respx.mock
async def test_openai_compatible_adapter_discovers_models_without_exposing_key(
    validated_endpoint: None,
) -> None:
    route = respx.get("https://provider.test/v1/models").mock(
        return_value=Response(200, json={"data": [{"id": "chat-model", "name": "Chat model"}]})
    )
    adapter = OpenAICompatibleAdapter(base_url="https://provider.test/v1", api_key="secret-value")

    models = await adapter.discover_models()

    assert route.called
    assert models[0].model_id == "chat-model"
    assert models[0].display_name == "Chat model"


@pytest.mark.asyncio()
@respx.mock
async def test_infinity_v2_discovers_embedding_models_at_the_native_api_root(
    infinity_endpoint: None,
) -> None:
    route = respx.get("https://infinity.test/models").mock(
        return_value=Response(
            200,
            json={
                "object": "list",
                "data": [
                    {
                        "id": "Alibaba-NLP/gte-Qwen2-1.5B-instruct",
                        "object": "model",
                        "owned_by": "infinity",
                        "backend": "torch",
                        "capabilities": ["embed"],
                    },
                    {
                        "id": "BAAI/bge-reranker-v2-m3",
                        "capabilities": ["rerank"],
                    },
                ],
            },
        )
    )
    adapter = InfinityAdapter(base_url="https://infinity.test", api_key="secret-value")

    models = await adapter.discover_models()

    assert route.called
    assert [model.model_id for model in models] == ["Alibaba-NLP/gte-Qwen2-1.5B-instruct"]
    assert models[0].capabilities.embeddings is True
    assert models[0].metadata == {
        "object": "model",
        "owned_by": "infinity",
        "backend": "torch",
    }
    assert route.calls[0].request.headers["authorization"] == "Bearer secret-value"


@pytest.mark.asyncio()
@respx.mock
async def test_infinity_v2_embedding_response_is_index_ordered_and_uses_float_format(
    infinity_endpoint: None,
) -> None:
    route = respx.post("https://infinity.test/embeddings").mock(
        return_value=Response(
            200,
            json={
                "object": "list",
                "data": [
                    {"object": "embedding", "index": 1, "embedding": [0.3, 0.4]},
                    {"object": "embedding", "index": 0, "embedding": [0.1, 0.2]},
                ],
            },
        )
    )
    adapter = InfinityAdapter(base_url="https://infinity.test", api_key=None)

    vectors = await adapter.embed(
        model_id="Alibaba-NLP/gte-Qwen2-1.5B-instruct",
        texts=["first", "second"],
        settings=EmbeddingSettings(),
    )

    assert route.called
    assert vectors == [[0.1, 0.2], [0.3, 0.4]]
    assert json.loads(route.calls[0].request.content) == {
        "model": "Alibaba-NLP/gte-Qwen2-1.5B-instruct",
        "input": ["first", "second"],
        "encoding_format": "float",
    }


@pytest.mark.asyncio()
@respx.mock
async def test_infinity_v2_validation_probes_embeddings_and_records_dimensions(
    infinity_endpoint: None,
) -> None:
    respx.post("https://infinity.test/embeddings").mock(
        return_value=Response(
            200,
            json={"data": [{"object": "embedding", "index": 0, "embedding": [0.1, 0.2]}]},
        )
    )
    adapter = InfinityAdapter(base_url="https://infinity.test", api_key=None)

    capabilities = await adapter.validate_model("Alibaba-NLP/gte-Qwen2-1.5B-instruct")

    assert capabilities.embeddings is True
    assert capabilities.embedding_dimensions == 2
    assert capabilities.capability_source.value == "runtime_probe"


def test_infinity_v2_adapter_upgrades_a_saved_legacy_v1_base_url(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen_urls: list[str] = []
    endpoint = ValidatedEndpoint(
        url="https://infinity.test/",
        scheme="https",
        host="infinity.test",
        port=443,
        resolved_addresses=(ipaddress.ip_address("93.184.216.34"),),
    )

    def validate(url: str, **_kwargs: object) -> ValidatedEndpoint:
        seen_urls.append(url)
        return endpoint

    monkeypatch.setattr("app.providers.adapters.validate_endpoint_url", validate)

    adapter = InfinityAdapter(base_url="https://infinity.test/v1/", api_key=None)

    assert seen_urls == ["https://infinity.test/"]
    assert adapter._url("models") == "https://infinity.test/models"


@pytest.mark.asyncio()
@respx.mock
async def test_provider_http_failures_are_normalized_and_secret_safe(
    validated_endpoint: None,
) -> None:
    respx.get("https://provider.test/v1/models").mock(
        return_value=Response(401, text="secret-value")
    )
    adapter = OpenAICompatibleAdapter(base_url="https://provider.test/v1", api_key="secret-value")

    with pytest.raises(ProviderError) as error:
        await adapter.discover_models()

    assert error.value.code is ProviderErrorCode.INVALID_CREDENTIALS
    assert error.value.retryable is False
    assert "secret-value" not in str(error.value)


@pytest.mark.asyncio()
@respx.mock
async def test_embedding_dimension_mismatch_is_rejected(
    validated_endpoint: None,
) -> None:
    respx.post("https://provider.test/v1/embeddings").mock(
        return_value=Response(
            200,
            json={"data": [{"embedding": [0.1, 0.2]}, {"embedding": [0.1, 0.2, 0.3]}]},
        )
    )
    adapter = OpenAICompatibleAdapter(base_url="https://provider.test/v1", api_key="key")

    with pytest.raises(ProviderError) as error:
        await adapter.embed(
            model_id="embedding-model",
            texts=["first", "second"],
            settings=EmbeddingSettings(),
        )

    assert error.value.code is ProviderErrorCode.EMBEDDING_DIMENSION_MISMATCH


@pytest.mark.asyncio()
@respx.mock
async def test_openai_compatible_sse_stream_emits_deltas_and_completion(
    validated_endpoint: None,
) -> None:
    respx.post("https://provider.test/v1/chat/completions").mock(
        return_value=Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=(
                b'data: {"choices":[{"delta":{"content":"Hello"}}]}\n\n'
                b'data: {"choices":[{"delta":{"content":" world"}}]}\n\n'
                b"data: [DONE]\n\n"
            ),
        )
    )
    adapter = OpenAICompatibleAdapter(base_url="https://provider.test/v1", api_key="key")

    events = [
        event
        async for event in adapter.stream_chat(
            model_id="chat-model",
            messages=[ChatMessage(ChatMessageRole.USER, "Hello")],
            settings=GenerationSettings(),
        )
    ]

    assert [event.delta for event in events[:-1]] == ["Hello", " world"]
    assert events[-1].event_type is GenerationEventType.COMPLETED
    assert events[-1].actual_model == "chat-model"


@pytest.mark.asyncio()
@respx.mock
async def test_openai_compatible_adapter_normalizes_vllm_reranking_results(
    validated_endpoint: None,
) -> None:
    route = respx.post("https://provider.test/v1/rerank").mock(
        return_value=Response(
            200,
            json={
                "results": [
                    {"index": 1, "relevance_score": 0.91},
                    {"index": 0, "relevance_score": 0.32},
                ]
            },
        )
    )
    adapter = OpenAICompatibleAdapter(base_url="https://provider.test/v1", api_key="key")

    results = await adapter.rerank(
        model_id="reranker-model",
        query="What is the policy?",
        documents=["First", "Second"],
        top_k=2,
    )

    assert route.called
    assert [(item.index, item.score) for item in results] == [(1, 0.91), (0, 0.32)]


@pytest.mark.asyncio()
@respx.mock
async def test_openai_compatible_adapter_reports_absent_reranker_as_optional_capability(
    validated_endpoint: None,
) -> None:
    respx.post("https://provider.test/v1/rerank").mock(return_value=Response(404))
    adapter = OpenAICompatibleAdapter(base_url="https://provider.test/v1", api_key="key")

    with pytest.raises(ProviderError) as error:
        await adapter.rerank(
            model_id="chat-only-model",
            query="question",
            documents=["document"],
            top_k=1,
        )

    assert error.value.code is ProviderErrorCode.UNSUPPORTED_CAPABILITY


@pytest.mark.asyncio()
async def test_native_hugging_face_adapter_advertises_the_configured_gte_model_without_loading_it() -> (
    None
):
    adapter = NativeHuggingFaceEmbeddingAdapter(
        default_model="Alibaba-NLP/gte-Qwen2-1.5B-instruct",
        default_max_input_tokens=8_192,
    )

    models = await adapter.discover_models()

    assert models[0].model_id == "Alibaba-NLP/gte-Qwen2-1.5B-instruct"
    assert models[0].capabilities.embeddings is True
    assert models[0].capabilities.embedding_dimensions == 1_536
    assert models[0].capabilities.context_window == 32_000


@pytest.mark.asyncio()
@respx.mock
async def test_ollama_pull_requests_an_explicit_model_without_docker_access(
    validated_endpoint: None,
) -> None:
    route = respx.post("https://provider.test/v1/api/pull").mock(
        return_value=Response(200, json={"status": "success"})
    )
    adapter = OllamaAdapter(base_url="https://provider.test/v1")

    await adapter.pull_model("hf.co/unsloth/Qwen3.5-0.8B-GGUF:Q4_K_M")

    assert route.called
    assert json.loads(route.calls[0].request.content) == {
        "model": "hf.co/unsloth/Qwen3.5-0.8B-GGUF:Q4_K_M",
        "stream": False,
    }


@pytest.mark.asyncio()
@respx.mock
async def test_ollama_validation_reports_model_capabilities(
    validated_endpoint: None,
) -> None:
    respx.get("https://provider.test/v1/api/tags").mock(
        return_value=Response(200, json={"models": [{"name": "llama3.2"}]})
    )
    respx.post("https://provider.test/v1/api/show").mock(
        return_value=Response(200, json={"capabilities": ["completion"]})
    )
    adapter = OllamaAdapter(base_url="https://provider.test/v1")

    capabilities = await adapter.validate_model("llama3.2")

    show_route = respx.calls.last
    assert show_route is not None
    assert json.loads(show_route.request.content) == {"model": "llama3.2"}
    assert capabilities.chat is True
    assert capabilities.streaming is True
    assert capabilities.embeddings is False


@pytest.mark.asyncio()
@respx.mock
async def test_openai_compatible_validation_falls_back_to_embeddings(
    validated_endpoint: None,
) -> None:
    respx.post("https://provider.test/v1/chat/completions").mock(
        return_value=Response(404, json={"error": {"message": "chat is unsupported"}})
    )
    respx.post("https://provider.test/v1/embeddings").mock(
        return_value=Response(200, json={"data": [{"embedding": [0.1, 0.2, 0.3]}]})
    )
    adapter = OpenAICompatibleAdapter(base_url="https://provider.test/v1", api_key="secret-value")

    capabilities = await adapter.validate_model("embedding-model")

    assert capabilities.embeddings is True
    assert capabilities.embedding_dimensions == 3

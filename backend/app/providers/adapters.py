"""Concrete, secret-safe adapters for the first-class provider families.

HTTP adapters deliberately keep redirects disabled and accept only a URL that
was validated immediately before construction. Provider-specific LangChain
packages remain available to higher-level workflow adapters; this thin layer
owns discovery, normalized failures, and streaming compatibility boundaries.
"""

from __future__ import annotations

import asyncio
import json
import threading
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager, suppress
from decimal import Decimal, InvalidOperation
from importlib import import_module
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import httpx

from app.providers.base import (
    CapabilitySource,
    ChatMessage,
    ChatMessageRole,
    EmbeddingSettings,
    GenerationEvent,
    GenerationEventType,
    GenerationSettings,
    ModelCapabilities,
    ProviderError,
    ProviderErrorCode,
    ProviderModel,
    RerankingResult,
)
from app.security.ssrf import EndpointPolicy, validate_endpoint_url


def _normalize_error(response: httpx.Response) -> ProviderError:
    status = response.status_code
    if status in {401, 403}:
        code = ProviderErrorCode.INVALID_CREDENTIALS
    elif status == 404:
        code = ProviderErrorCode.MODEL_NOT_FOUND
    elif status == 429:
        code = ProviderErrorCode.RATE_LIMITED
    elif status >= 500:
        code = ProviderErrorCode.PROVIDER_UNAVAILABLE
    else:
        code = ProviderErrorCode.INVALID_PROVIDER_RESPONSE
    return ProviderError(
        code,
        "The configured provider could not complete the request",
        retryable=status >= 500 or status == 429,
    )


def _network_error(error: httpx.HTTPError) -> ProviderError:
    if isinstance(error, httpx.TimeoutException):
        return ProviderError(
            ProviderErrorCode.PROVIDER_TIMEOUT, "The provider timed out", retryable=True
        )
    return ProviderError(
        ProviderErrorCode.PROVIDER_UNAVAILABLE, "The provider is unavailable", retryable=True
    )


def _content_from_delta(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "".join(
            item.get("text", "") if isinstance(item, dict) else str(item) for item in value
        )
    return ""


def _decimal_pricing(value: Any) -> dict[str, Decimal] | None:
    """Keep provider pricing metadata as exact decimals when it is supplied."""

    if not isinstance(value, dict):
        return None
    parsed: dict[str, Decimal] = {}
    for key, raw in value.items():
        try:
            parsed[str(key)] = Decimal(str(raw))
        except (InvalidOperation, ValueError):
            continue
    return parsed or None


class OpenAICompatibleAdapter:
    """OpenAI-compatible adapter for OpenAI, OpenRouter, Groq, vLLM, and gateways."""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str | None,
        endpoint_policy: EndpointPolicy | None = None,
        timeout_seconds: float = 30.0,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        self.endpoint = validate_endpoint_url(base_url, policy=endpoint_policy)
        self.api_key = api_key
        self.timeout_seconds = timeout_seconds
        self.extra_headers = extra_headers or {}

    def _headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        headers.update(self.extra_headers)
        return headers

    def _url(self, suffix: str) -> str:
        return f"{self.endpoint.url.rstrip('/')}/{suffix.lstrip('/')}"

    @asynccontextmanager
    async def _client(self) -> AsyncIterator[httpx.AsyncClient]:
        async with httpx.AsyncClient(
            timeout=self.timeout_seconds,
            follow_redirects=False,
            headers=self._headers(),
        ) as client:
            yield client

    async def discover_models(self) -> list[ProviderModel]:
        try:
            async with self._client() as client:
                response = await client.get(self._url("models"))
                if response.is_error:
                    raise _normalize_error(response)
                payload = response.json()
        except ProviderError:
            raise
        except (httpx.HTTPError, ValueError) as error:
            if isinstance(error, httpx.HTTPError):
                raise _network_error(error) from error
            raise ProviderError(
                ProviderErrorCode.INVALID_PROVIDER_RESPONSE,
                "The provider returned invalid model metadata",
            ) from error
        raw_models = payload.get("data", []) if isinstance(payload, dict) else []
        if not isinstance(raw_models, list):
            raise ProviderError(
                ProviderErrorCode.INVALID_PROVIDER_RESPONSE,
                "The provider returned invalid model metadata",
            )
        models: list[ProviderModel] = []
        for model in raw_models:
            if not isinstance(model, dict) or not isinstance(model.get("id"), str):
                continue
            context_window = model.get("context_length")
            models.append(
                ProviderModel(
                    model_id=str(model["id"]),
                    display_name=str(model.get("name") or model["id"]),
                    capabilities=ModelCapabilities(
                        context_window=context_window
                        if isinstance(context_window, int) and context_window > 0
                        else None,
                        capability_source=CapabilitySource.PROVIDER_METADATA,
                    ),
                    description=str(model.get("description"))
                    if isinstance(model.get("description"), str)
                    else None,
                    pricing=_decimal_pricing(model.get("pricing")),
                    metadata={
                        key: str(value)
                        for key, value in model.items()
                        if key in {"canonical_slug", "architecture", "per_request_limits"}
                        and isinstance(value, (str, int, float))
                    },
                )
            )
        return models

    async def validate_model(self, model_id: str) -> ModelCapabilities:
        payload = {
            "model": model_id,
            "messages": [{"role": "user", "content": "Reply with OK."}],
            "max_tokens": 1,
            "temperature": 0,
            "stream": False,
        }
        chat_error: ProviderError | None = None
        try:
            async with self._client() as client:
                response = await client.post(self._url("chat/completions"), json=payload)
                if response.is_error:
                    raise _normalize_error(response)
                if not isinstance(response.json(), dict):
                    raise ProviderError(
                        ProviderErrorCode.INVALID_PROVIDER_RESPONSE,
                        "The provider returned an invalid validation response",
                    )
        except ProviderError as error:
            chat_error = error
        except (httpx.HTTPError, ValueError) as error:
            if isinstance(error, httpx.HTTPError):
                chat_error = _network_error(error)
            else:
                chat_error = ProviderError(
                    ProviderErrorCode.INVALID_PROVIDER_RESPONSE,
                    "The provider returned an invalid validation response",
                )

        if chat_error is None:
            return ModelCapabilities(
                chat=True,
                streaming=True,
                capability_source=CapabilitySource.RUNTIME_PROBE,
            )

        try:
            vectors = await self.embed(
                model_id=model_id,
                texts=["Embedding validation sample."],
                settings=EmbeddingSettings(batch_size=1, input_type="document"),
            )
        except ProviderError:
            try:
                await self.rerank(
                    model_id=model_id,
                    query="validation",
                    documents=["validation"],
                    top_k=1,
                )
            except ProviderError:
                raise chat_error from None
            return ModelCapabilities(
                reranking=True,
                capability_source=CapabilitySource.RUNTIME_PROBE,
            )
        return ModelCapabilities(
            embeddings=True,
            embedding_dimensions=len(vectors[0]),
            capability_source=CapabilitySource.RUNTIME_PROBE,
        )

    async def stream_chat(
        self,
        *,
        model_id: str,
        messages: Sequence[ChatMessage],
        settings: GenerationSettings,
    ) -> AsyncIterator[GenerationEvent]:
        payload: dict[str, object] = {
            "model": model_id,
            "messages": [
                {"role": message.role.value, "content": message.content} for message in messages
            ],
            "temperature": settings.temperature,
            "stream": True,
        }
        if settings.max_output_tokens is not None:
            payload["max_tokens"] = settings.max_output_tokens
        try:
            async with (
                self._client() as client,
                client.stream("POST", self._url("chat/completions"), json=payload) as response,
            ):
                if response.is_error:
                    await response.aread()
                    raise _normalize_error(response)
                async for line in response.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    encoded = line.removeprefix("data:").strip()
                    if encoded == "[DONE]":
                        yield GenerationEvent(GenerationEventType.COMPLETED, actual_model=model_id)
                        return
                    try:
                        event = json.loads(encoded)
                        choices = event.get("choices", [])
                        delta = choices[0].get("delta", {}) if choices else {}
                        content = _content_from_delta(delta.get("content"))
                    except (AttributeError, IndexError, TypeError, json.JSONDecodeError) as error:
                        raise ProviderError(
                            ProviderErrorCode.INVALID_PROVIDER_RESPONSE,
                            "The provider returned an invalid stream",
                        ) from error
                    if content:
                        yield GenerationEvent(GenerationEventType.TOKEN_DELTA, delta=content)
        except ProviderError:
            raise
        except httpx.HTTPError as error:
            raise _network_error(error) from error
        yield GenerationEvent(GenerationEventType.COMPLETED, actual_model=model_id)

    async def embed(
        self,
        *,
        model_id: str,
        texts: Sequence[str],
        settings: EmbeddingSettings,
    ) -> list[list[float]]:
        payload = {"model": model_id, "input": list(texts)}
        try:
            async with self._client() as client:
                response = await client.post(self._url("embeddings"), json=payload)
                if response.is_error:
                    raise _normalize_error(response)
                body = response.json()
        except ProviderError:
            raise
        except (httpx.HTTPError, ValueError) as error:
            if isinstance(error, httpx.HTTPError):
                raise _network_error(error) from error
            raise ProviderError(
                ProviderErrorCode.INVALID_PROVIDER_RESPONSE,
                "The provider returned invalid embeddings",
            ) from error
        raw_vectors = body.get("data", []) if isinstance(body, dict) else []
        try:
            vectors = [list(map(float, item["embedding"])) for item in raw_vectors]
        except (KeyError, TypeError, ValueError) as error:
            raise ProviderError(
                ProviderErrorCode.INVALID_PROVIDER_RESPONSE,
                "The provider returned invalid embeddings",
            ) from error
        if len(vectors) != len(texts) or not vectors or any(not vector for vector in vectors):
            raise ProviderError(
                ProviderErrorCode.INVALID_PROVIDER_RESPONSE,
                "The provider returned invalid embeddings",
            )
        dimensions = len(vectors[0])
        if any(len(vector) != dimensions for vector in vectors):
            raise ProviderError(
                ProviderErrorCode.EMBEDDING_DIMENSION_MISMATCH,
                "The provider returned inconsistent embedding dimensions",
            )
        return vectors

    async def rerank(
        self,
        *,
        model_id: str,
        query: str,
        documents: Sequence[str],
        top_k: int,
    ) -> list[RerankingResult]:
        """Call the OpenAI-compatible vLLM/Cohere-style rerank endpoint.

        This is intentionally optional: standard OpenAI-compatible chat
        servers often do not implement ``/rerank``.  An absent endpoint is a
        normalized unsupported-capability result so the RAG workflow can keep
        its safe RRF order rather than changing providers or failing chat.
        """

        if not documents or top_k < 1:
            return []
        payload = {
            "model": model_id,
            "query": query,
            "documents": list(documents),
            "top_n": min(top_k, len(documents)),
        }
        try:
            async with self._client() as client:
                response = await client.post(self._url("rerank"), json=payload)
                if response.status_code in {404, 405, 501}:
                    raise ProviderError(
                        ProviderErrorCode.UNSUPPORTED_CAPABILITY,
                        "The configured provider does not support reranking",
                    )
                if response.is_error:
                    raise _normalize_error(response)
                body = response.json()
        except ProviderError:
            raise
        except (httpx.HTTPError, ValueError) as error:
            if isinstance(error, httpx.HTTPError):
                raise _network_error(error) from error
            raise ProviderError(
                ProviderErrorCode.INVALID_PROVIDER_RESPONSE,
                "The provider returned invalid reranking results",
            ) from error
        raw_results = body.get("results", body.get("data", [])) if isinstance(body, dict) else []
        if not isinstance(raw_results, list):
            raise ProviderError(
                ProviderErrorCode.INVALID_PROVIDER_RESPONSE,
                "The provider returned invalid reranking results",
            )
        results: list[RerankingResult] = []
        for item in raw_results:
            if not isinstance(item, dict):
                continue
            index = item.get("index")
            score = item.get("relevance_score", item.get("score"))
            if (
                isinstance(index, bool)
                or not isinstance(index, int)
                or not isinstance(score, (int, float))
            ):
                continue
            if 0 <= index < len(documents):
                results.append(RerankingResult(index=index, score=float(score)))
        if not results:
            raise ProviderError(
                ProviderErrorCode.INVALID_PROVIDER_RESPONSE,
                "The provider returned no usable reranking results",
            )
        return results


def _infinity_native_base_url(base_url: str) -> str:
    """Upgrade the old OpenAI-style Infinity URL to Infinity v2's API root.

    Infinity v2 is OpenAI-schema aligned for embeddings, but it deliberately
    exposes the endpoints at ``/models`` and ``/embeddings`` rather than under
    ``/v1``.  Keeping this small compatibility conversion lets an existing
    administrator connection continue to work after the adapter upgrade while
    still passing query strings, fragments, and credentials through the normal
    endpoint validator (which rejects them).
    """

    parsed = urlsplit(base_url.strip())
    if parsed.path.rstrip("/") != "/v1":
        return base_url
    return urlunsplit((parsed.scheme, parsed.netloc, "/", parsed.query, parsed.fragment))


class InfinityAdapter:
    """Native adapter for Infinity v2's root-level embedding API.

    Infinity's request and response bodies follow the OpenAI embedding schema,
    but its v2 server intentionally serves ``GET /models`` and
    ``POST /embeddings`` at the root.  It is therefore not interchangeable
    with a generic adapter configured at ``.../v1``.
    """

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str | None = None,
        endpoint_policy: EndpointPolicy | None = None,
        timeout_seconds: float = 30.0,
    ) -> None:
        self.endpoint = validate_endpoint_url(
            _infinity_native_base_url(base_url), policy=endpoint_policy
        )
        self.api_key = api_key
        self.timeout_seconds = timeout_seconds

    def _headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def _url(self, suffix: str) -> str:
        return f"{self.endpoint.url.rstrip('/')}/{suffix.lstrip('/')}"

    @asynccontextmanager
    async def _client(self) -> AsyncIterator[httpx.AsyncClient]:
        async with httpx.AsyncClient(
            timeout=self.timeout_seconds,
            follow_redirects=False,
            headers=self._headers(),
        ) as client:
            yield client

    async def discover_models(self) -> list[ProviderModel]:
        try:
            async with self._client() as client:
                response = await client.get(self._url("models"))
                if response.is_error:
                    raise _normalize_error(response)
                payload = response.json()
        except ProviderError:
            raise
        except (httpx.HTTPError, ValueError) as error:
            if isinstance(error, httpx.HTTPError):
                raise _network_error(error) from error
            raise ProviderError(
                ProviderErrorCode.INVALID_PROVIDER_RESPONSE,
                "Infinity returned invalid model metadata",
            ) from error

        raw_models = payload.get("data", []) if isinstance(payload, dict) else []
        if not isinstance(raw_models, list):
            raise ProviderError(
                ProviderErrorCode.INVALID_PROVIDER_RESPONSE,
                "Infinity returned invalid model metadata",
            )

        models: list[ProviderModel] = []
        for model in raw_models:
            if not isinstance(model, dict) or not isinstance(model.get("id"), str):
                continue
            raw_capabilities = model.get("capabilities")
            capabilities = (
                {value for value in raw_capabilities if isinstance(value, str)}
                if isinstance(raw_capabilities, list)
                else set()
            )
            # A single Infinity v2 process may host rerankers and multimodal
            # models too.  This provider role is embeddings only, so do not
            # offer a non-embedding model for index creation.
            if "embed" not in capabilities:
                continue
            context_window = model.get("context_length", model.get("max_input_length"))
            dimensions = model.get("embedding_dimensions", model.get("dimensions"))
            models.append(
                ProviderModel(
                    model_id=model["id"],
                    display_name=str(model.get("name") or model["id"]),
                    capabilities=ModelCapabilities(
                        embeddings=True,
                        context_window=context_window
                        if isinstance(context_window, int) and context_window > 0
                        else None,
                        embedding_dimensions=dimensions
                        if isinstance(dimensions, int) and dimensions > 0
                        else None,
                        capability_source=CapabilitySource.PROVIDER_METADATA,
                    ),
                    description=str(model.get("description"))
                    if isinstance(model.get("description"), str)
                    else None,
                    metadata={
                        key: str(value)
                        for key, value in model.items()
                        if key in {"backend", "owned_by", "object"}
                        and isinstance(value, (str, int, float))
                    },
                )
            )
        return models

    async def validate_model(self, model_id: str) -> ModelCapabilities:
        vectors = await self.embed(
            model_id=model_id,
            texts=["Embedding validation sample."],
            settings=EmbeddingSettings(batch_size=1, input_type="document"),
        )
        return ModelCapabilities(
            embeddings=True,
            embedding_dimensions=len(vectors[0]),
            capability_source=CapabilitySource.RUNTIME_PROBE,
        )

    async def embed(
        self,
        *,
        model_id: str,
        texts: Sequence[str],
        settings: EmbeddingSettings,
    ) -> list[list[float]]:
        if not texts:
            return []
        # Infinity v2 is OpenAI-schema aligned but requires its native root
        # endpoint.  Float vectors avoid a base64 decoding ambiguity in the
        # application-owned embedding index implementation.
        payload = {
            "model": model_id,
            "input": list(texts),
            "encoding_format": "float",
        }
        try:
            async with self._client() as client:
                response = await client.post(self._url("embeddings"), json=payload)
                if response.is_error:
                    raise _normalize_error(response)
                body = response.json()
        except ProviderError:
            raise
        except (httpx.HTTPError, ValueError) as error:
            if isinstance(error, httpx.HTTPError):
                raise _network_error(error) from error
            raise ProviderError(
                ProviderErrorCode.INVALID_PROVIDER_RESPONSE,
                "Infinity returned invalid embeddings",
            ) from error

        raw_vectors = body.get("data", []) if isinstance(body, dict) else []
        if not isinstance(raw_vectors, list):
            raise ProviderError(
                ProviderErrorCode.INVALID_PROVIDER_RESPONSE,
                "Infinity returned invalid embeddings",
            )
        vectors_by_index: dict[int, list[float]] = {}
        try:
            for item in raw_vectors:
                if not isinstance(item, dict):
                    raise TypeError
                index = item.get("index")
                if (
                    isinstance(index, bool)
                    or not isinstance(index, int)
                    or index in vectors_by_index
                ):
                    raise ValueError
                vectors_by_index[index] = list(map(float, item["embedding"]))
        except (KeyError, TypeError, ValueError) as error:
            raise ProviderError(
                ProviderErrorCode.INVALID_PROVIDER_RESPONSE,
                "Infinity returned invalid embeddings",
            ) from error

        expected_indices = set(range(len(texts)))
        if set(vectors_by_index) != expected_indices or any(
            not vector for vector in vectors_by_index.values()
        ):
            raise ProviderError(
                ProviderErrorCode.INVALID_PROVIDER_RESPONSE,
                "Infinity returned invalid embeddings",
            )
        vectors = [vectors_by_index[index] for index in range(len(texts))]
        dimensions = len(vectors[0])
        if any(len(vector) != dimensions for vector in vectors):
            raise ProviderError(
                ProviderErrorCode.EMBEDDING_DIMENSION_MISMATCH,
                "Infinity returned inconsistent embedding dimensions",
            )
        return vectors

    async def stream_chat(
        self,
        *,
        model_id: str,
        messages: Sequence[ChatMessage],
        settings: GenerationSettings,
    ) -> AsyncIterator[GenerationEvent]:
        del model_id, messages, settings
        if False:  # pragma: no cover - keeps the method an async generator
            yield GenerationEvent(GenerationEventType.COMPLETED)
        raise ProviderError(
            ProviderErrorCode.UNSUPPORTED_CAPABILITY,
            "Infinity embedding provider does not generate chat responses",
        )


class NativeHuggingFaceEmbeddingAdapter:
    """Lazy local Sentence Transformers adapter for trusted embedding models.

    The heavyweight model is never loaded by the API process at import time.
    Administrators can use this adapter in an image synchronized with the
    ``local-ml`` extra; deployments that prefer a dedicated process can choose
    the Infinity provider instead without changing index lifecycle behavior.
    """

    def __init__(
        self,
        *,
        default_model: str,
        default_max_input_tokens: int,
        device: str | None = None,
    ) -> None:
        self.default_model = default_model
        self.default_max_input_tokens = default_max_input_tokens
        self.device = device
        self._models: dict[str, Any] = {}
        self._lock = threading.Lock()

    async def discover_models(self) -> list[ProviderModel]:
        return [
            ProviderModel(
                model_id=self.default_model,
                display_name=self.default_model,
                capabilities=ModelCapabilities(
                    embeddings=True,
                    context_window=32_000,
                    embedding_dimensions=1_536,
                    capability_source=CapabilitySource.INTERNAL_CATALOG,
                ),
                description="Local Alibaba GTE Qwen2 embedding model",
            )
        ]

    async def validate_model(self, model_id: str) -> ModelCapabilities:
        vector = await self.embed(
            model_id=model_id,
            texts=["Embedding validation sample."],
            settings=EmbeddingSettings(
                batch_size=1,
                max_input_length=self.default_max_input_tokens,
                normalize=True,
                input_type="document",
            ),
        )
        return ModelCapabilities(
            embeddings=True,
            context_window=32_000 if model_id == self.default_model else None,
            embedding_dimensions=len(vector[0]),
            capability_source=CapabilitySource.RUNTIME_PROBE,
        )

    async def embed(
        self,
        *,
        model_id: str,
        texts: Sequence[str],
        settings: EmbeddingSettings,
    ) -> list[list[float]]:
        if not texts:
            return []
        return await asyncio.to_thread(self._embed_sync, model_id, list(texts), settings)

    def _embed_sync(
        self,
        model_id: str,
        texts: list[str],
        settings: EmbeddingSettings,
    ) -> list[list[float]]:
        try:
            sentence_transformers = import_module("sentence_transformers")
            sentence_transformer_class = sentence_transformers.SentenceTransformer
        except ImportError as error:
            raise ProviderError(
                ProviderErrorCode.UNSUPPORTED_CAPABILITY,
                "Native Hugging Face embeddings require the local-ml dependency extra",
            ) from error
        try:
            with self._lock:
                model = self._models.get(model_id)
                if model is None:
                    model = sentence_transformer_class(
                        model_id,
                        trust_remote_code=True,
                        device=self.device,
                    )
                    self._models[model_id] = model
                configured_limit = settings.max_input_length or self.default_max_input_tokens
                model.max_seq_length = min(max(configured_limit, 1), 32_768)
                kwargs: dict[str, Any] = {
                    "batch_size": max(1, settings.batch_size),
                    "convert_to_numpy": True,
                    "normalize_embeddings": True
                    if settings.normalize is None
                    else settings.normalize,
                    "show_progress_bar": False,
                }
                # The model card defines a query prompt; documents deliberately
                # stay unprompted.  A server-owned input type avoids guessing
                # from potentially user-controlled text.
                if settings.input_type == "query" and model_id == self.default_model:
                    kwargs["prompt_name"] = "query"
                embeddings = model.encode(texts, **kwargs)
        except ProviderError:
            raise
        except Exception as error:
            raise ProviderError(
                ProviderErrorCode.PROVIDER_UNAVAILABLE,
                "The local embedding model could not produce vectors",
            ) from error
        try:
            vectors = [list(map(float, vector)) for vector in embeddings]
        except (TypeError, ValueError) as error:
            raise ProviderError(
                ProviderErrorCode.INVALID_PROVIDER_RESPONSE,
                "The local embedding model returned invalid vectors",
            ) from error
        if len(vectors) != len(texts) or not vectors or any(not vector for vector in vectors):
            raise ProviderError(
                ProviderErrorCode.INVALID_PROVIDER_RESPONSE,
                "The local embedding model returned invalid vectors",
            )
        return vectors

    async def stream_chat(
        self,
        *,
        model_id: str,
        messages: Sequence[ChatMessage],
        settings: GenerationSettings,
    ) -> AsyncIterator[GenerationEvent]:
        del model_id, messages, settings
        if False:  # pragma: no cover - keeps the method an async generator
            yield GenerationEvent(GenerationEventType.COMPLETED)
        raise ProviderError(
            ProviderErrorCode.UNSUPPORTED_CAPABILITY,
            "The local Hugging Face embedding provider does not generate chat responses",
        )


class NativeHuggingFaceGenerationAdapter:
    """Lazy Transformers text-generation adapter for local Hugging Face models.

    Generation is deliberately optional: the backend image only imports
    ``transformers`` when an administrator validates or uses a local HF
    generation profile.  The normal local-ML extra supplies the dependency
    transitively through Sentence Transformers, while deployments that use a
    dedicated Infinity/vLLM service never load a causal language model here.
    """

    def __init__(self, *, default_model: str, device: str | None = None) -> None:
        self.default_model = default_model
        self.device = device
        self._models: dict[str, tuple[Any, Any]] = {}
        self._lock = threading.Lock()

    async def discover_models(self) -> list[ProviderModel]:
        return [
            ProviderModel(
                model_id=self.default_model,
                display_name=self.default_model,
                capabilities=ModelCapabilities(capability_source=CapabilitySource.INTERNAL_CATALOG),
                description="Local Hugging Face Transformers model",
            )
        ]

    async def validate_model(self, model_id: str) -> ModelCapabilities:
        try:
            await self._generate(
                model_id=model_id,
                messages=[ChatMessage(role=ChatMessageRole.USER, content="Reply with OK.")],
                settings=GenerationSettings(max_output_tokens=1),
            )
        except ProviderError:
            raise
        return ModelCapabilities(
            chat=True,
            streaming=True,
            capability_source=CapabilitySource.RUNTIME_PROBE,
        )

    def _load_model(self, model_id: str) -> tuple[Any, Any]:
        try:
            torch = import_module("torch")
            transformers = import_module("transformers")
            tokenizer_class = transformers.AutoTokenizer
            model_class = transformers.AutoModelForCausalLM
        except ImportError as error:
            raise ProviderError(
                ProviderErrorCode.UNSUPPORTED_CAPABILITY,
                "Local Hugging Face generation requires the local-ml dependency extra",
            ) from error
        try:
            with self._lock:
                cached = self._models.get(model_id)
                if cached is not None:
                    return cached
                tokenizer = tokenizer_class.from_pretrained(model_id, trust_remote_code=True)
                model = model_class.from_pretrained(
                    model_id,
                    trust_remote_code=True,
                    torch_dtype="auto",
                )
                target = self.device or ("cuda" if torch.cuda.is_available() else "cpu")
                model.to(target)
                model.eval()
                self._models[model_id] = (tokenizer, model)
                return tokenizer, model
        except ProviderError:
            raise
        except Exception as error:
            raise ProviderError(
                ProviderErrorCode.PROVIDER_UNAVAILABLE,
                "The local Hugging Face generation model could not be loaded",
            ) from error

    def _generate_sync(
        self,
        model_id: str,
        messages: Sequence[ChatMessage],
        settings: GenerationSettings,
    ) -> str:
        try:
            torch = import_module("torch")
            tokenizer, model = self._load_model(model_id)
            if hasattr(tokenizer, "apply_chat_template"):
                prompt = tokenizer.apply_chat_template(
                    [
                        {"role": message.role.value, "content": message.content}
                        for message in messages
                    ],
                    tokenize=False,
                    add_generation_prompt=True,
                )
            else:
                prompt = "\n".join(
                    f"{message.role.value}: {message.content}" for message in messages
                )
            encoded = tokenizer(prompt, return_tensors="pt")
            target = next(model.parameters()).device
            encoded = {key: value.to(target) for key, value in encoded.items()}
            max_new_tokens = max(settings.max_output_tokens or 256, 1)
            generation_kwargs: dict[str, Any] = {
                **encoded,
                "max_new_tokens": max_new_tokens,
                "do_sample": settings.temperature > 0,
                "pad_token_id": tokenizer.eos_token_id,
            }
            if settings.temperature > 0:
                generation_kwargs["temperature"] = settings.temperature
            with torch.no_grad():
                output = model.generate(**generation_kwargs)
            input_length = encoded["input_ids"].shape[-1]
            return str(tokenizer.decode(output[0][input_length:], skip_special_tokens=True)).strip()
        except ProviderError:
            raise
        except Exception as error:
            raise ProviderError(
                ProviderErrorCode.PROVIDER_UNAVAILABLE,
                "The local Hugging Face generation model could not produce a response",
            ) from error

    async def _generate(
        self,
        *,
        model_id: str,
        messages: Sequence[ChatMessage],
        settings: GenerationSettings,
    ) -> str:
        return await asyncio.to_thread(self._generate_sync, model_id, messages, settings)

    async def stream_chat(
        self,
        *,
        model_id: str,
        messages: Sequence[ChatMessage],
        settings: GenerationSettings,
    ) -> AsyncIterator[GenerationEvent]:
        text = await self._generate(model_id=model_id, messages=messages, settings=settings)
        if text:
            yield GenerationEvent(GenerationEventType.TOKEN_DELTA, delta=text)
        yield GenerationEvent(GenerationEventType.COMPLETED, actual_model=model_id)


class NativeHuggingFaceRerankerAdapter:
    """Lazy local Sentence Transformers cross-encoder for optional reranking."""

    def __init__(self, *, default_model: str, device: str | None = None) -> None:
        self.default_model = default_model
        self.device = device
        self._models: dict[str, Any] = {}
        self._lock = threading.Lock()

    async def validate_model(self, model_id: str) -> ModelCapabilities:
        results = await self.rerank(
            model_id=model_id,
            query="validation",
            documents=["validation"],
            top_k=1,
        )
        if not results:
            raise ProviderError(
                ProviderErrorCode.INVALID_PROVIDER_RESPONSE,
                "The local Hugging Face reranker returned no score",
            )
        return ModelCapabilities(
            reranking=True,
            capability_source=CapabilitySource.RUNTIME_PROBE,
        )

    async def rerank(
        self,
        *,
        model_id: str,
        query: str,
        documents: Sequence[str],
        top_k: int,
    ) -> list[RerankingResult]:
        if not documents or top_k < 1:
            return []
        return await asyncio.to_thread(
            self._rerank_sync,
            model_id,
            query,
            list(documents),
            min(top_k, len(documents)),
        )

    def _rerank_sync(
        self,
        model_id: str,
        query: str,
        documents: list[str],
        top_k: int,
    ) -> list[RerankingResult]:
        try:
            sentence_transformers = import_module("sentence_transformers")
            cross_encoder_class = sentence_transformers.CrossEncoder
            with self._lock:
                model = self._models.get(model_id)
                if model is None:
                    model = cross_encoder_class(
                        model_id,
                        max_length=512,
                        device=self.device,
                    )
                    self._models[model_id] = model
                scores = model.predict([(query, document) for document in documents])
            ranked = sorted(
                enumerate(float(score) for score in scores),
                key=lambda pair: pair[1],
                reverse=True,
            )[:top_k]
            return [RerankingResult(index=index, score=score) for index, score in ranked]
        except ProviderError:
            raise
        except ImportError as error:
            raise ProviderError(
                ProviderErrorCode.UNSUPPORTED_CAPABILITY,
                "Local Hugging Face reranking requires the local-ml dependency extra",
            ) from error
        except Exception as error:
            raise ProviderError(
                ProviderErrorCode.PROVIDER_UNAVAILABLE,
                "The local Hugging Face reranker could not score the candidates",
            ) from error


class NativeHuggingFaceRuntimeAdapter:
    """Composite local HF adapter supporting either embeddings or chat."""

    def __init__(
        self,
        *,
        default_model: str,
        default_max_input_tokens: int,
        device: str | None = None,
    ) -> None:
        self.embedding = NativeHuggingFaceEmbeddingAdapter(
            default_model=default_model,
            default_max_input_tokens=default_max_input_tokens,
            device=device,
        )
        self.generation = NativeHuggingFaceGenerationAdapter(
            default_model=default_model,
            device=device,
        )
        self.reranker = NativeHuggingFaceRerankerAdapter(
            default_model=default_model,
            device=device,
        )

    async def discover_models(self) -> list[ProviderModel]:
        return [
            ProviderModel(
                model_id=self.embedding.default_model,
                display_name=self.embedding.default_model,
                capabilities=ModelCapabilities(capability_source=CapabilitySource.INTERNAL_CATALOG),
                description="Local Hugging Face Transformers model; validate for its selected role",
            )
        ]

    async def validate_model(self, model_id: str) -> ModelCapabilities:
        embedding_capabilities: ModelCapabilities | None = None
        with suppress(ProviderError):
            embedding_capabilities = await self.embedding.validate_model(model_id)
        reranking_capabilities: ModelCapabilities | None = None
        with suppress(ProviderError):
            reranking_capabilities = await self.reranker.validate_model(model_id)
        try:
            generation_capabilities = await self.generation.validate_model(model_id)
        except ProviderError:
            if embedding_capabilities is not None and reranking_capabilities is not None:
                return ModelCapabilities(
                    embeddings=True,
                    reranking=True,
                    embedding_dimensions=embedding_capabilities.embedding_dimensions,
                    capability_source=CapabilitySource.RUNTIME_PROBE,
                )
            if embedding_capabilities is not None:
                return embedding_capabilities
            if reranking_capabilities is not None:
                return reranking_capabilities
            raise
        if embedding_capabilities is None:
            if reranking_capabilities is not None:
                return ModelCapabilities(
                    chat=True,
                    streaming=True,
                    reranking=True,
                    capability_source=CapabilitySource.RUNTIME_PROBE,
                )
            return generation_capabilities
        return ModelCapabilities(
            chat=True,
            streaming=True,
            embeddings=True,
            reranking=reranking_capabilities is not None,
            embedding_dimensions=embedding_capabilities.embedding_dimensions,
            capability_source=CapabilitySource.RUNTIME_PROBE,
        )

    async def embed(
        self,
        *,
        model_id: str,
        texts: Sequence[str],
        settings: EmbeddingSettings,
    ) -> list[list[float]]:
        return await self.embedding.embed(model_id=model_id, texts=texts, settings=settings)

    async def stream_chat(
        self,
        *,
        model_id: str,
        messages: Sequence[ChatMessage],
        settings: GenerationSettings,
    ) -> AsyncIterator[GenerationEvent]:
        async for event in self.generation.stream_chat(
            model_id=model_id,
            messages=messages,
            settings=settings,
        ):
            yield event

    async def rerank(
        self,
        *,
        model_id: str,
        query: str,
        documents: Sequence[str],
        top_k: int,
    ) -> list[RerankingResult]:
        return await self.reranker.rerank(
            model_id=model_id,
            query=query,
            documents=documents,
            top_k=top_k,
        )


class OllamaAdapter:
    """Ollama's local API adapter, intentionally not published outside Compose."""

    def __init__(
        self, *, base_url: str, api_key: str | None = None, timeout_seconds: float = 60.0
    ) -> None:
        policy = EndpointPolicy(
            allowed_https_ports=frozenset({443}),
            allowed_http_hosts=frozenset({"ollama"}),
            allowed_http_ports=frozenset({11434}),
            allowed_internal_hosts=frozenset({"ollama"}),
        )
        self.endpoint = validate_endpoint_url(base_url, policy=policy)
        self.api_key = api_key
        self.timeout_seconds = timeout_seconds

    def _url(self, suffix: str) -> str:
        return f"{self.endpoint.url.rstrip('/')}/{suffix.lstrip('/')}"

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}

    async def discover_models(self) -> list[ProviderModel]:
        try:
            async with httpx.AsyncClient(
                timeout=self.timeout_seconds, follow_redirects=False, headers=self._headers()
            ) as client:
                response = await client.get(self._url("api/tags"))
                if response.is_error:
                    raise _normalize_error(response)
                payload = response.json()
        except ProviderError:
            raise
        except (httpx.HTTPError, ValueError) as error:
            if isinstance(error, httpx.HTTPError):
                raise _network_error(error) from error
            raise ProviderError(
                ProviderErrorCode.INVALID_PROVIDER_RESPONSE, "Ollama returned invalid metadata"
            ) from error
        models = payload.get("models", []) if isinstance(payload, dict) else []
        return [
            ProviderModel(
                model_id=str(item["name"]),
                display_name=str(item["name"]),
                capabilities=ModelCapabilities(
                    capability_source=CapabilitySource.PROVIDER_METADATA
                ),
            )
            for item in models
            if isinstance(item, dict) and isinstance(item.get("name"), str)
        ]

    async def pull_model(self, model_id: str) -> None:
        """Download a model only after an authenticated admin requests it."""

        try:
            async with httpx.AsyncClient(
                timeout=max(self.timeout_seconds, 1_800.0),
                follow_redirects=False,
                headers=self._headers(),
            ) as client:
                response = await client.post(
                    self._url("api/pull"), json={"model": model_id, "stream": False}
                )
                if response.is_error:
                    raise _normalize_error(response)
                payload = response.json()
        except ProviderError:
            raise
        except (httpx.HTTPError, ValueError) as error:
            if isinstance(error, httpx.HTTPError):
                raise _network_error(error) from error
            raise ProviderError(
                ProviderErrorCode.INVALID_PROVIDER_RESPONSE,
                "Ollama returned an invalid model-pull response",
            ) from error
        if not isinstance(payload, dict) or payload.get("error"):
            raise ProviderError(
                ProviderErrorCode.PROVIDER_UNAVAILABLE,
                "Ollama could not pull the selected model",
                retryable=True,
            )

    async def validate_model(self, model_id: str) -> ModelCapabilities:
        models = await self.discover_models()
        if model_id not in {model.model_id for model in models}:
            raise ProviderError(
                ProviderErrorCode.MODEL_NOT_FOUND, "The selected model is not installed"
            )
        try:
            async with httpx.AsyncClient(
                timeout=self.timeout_seconds, follow_redirects=False, headers=self._headers()
            ) as client:
                response = await client.post(self._url("api/show"), json={"model": model_id})
                if response.is_error:
                    raise _normalize_error(response)
                payload = response.json()
        except ProviderError:
            raise
        except (httpx.HTTPError, ValueError) as error:
            if isinstance(error, httpx.HTTPError):
                raise _network_error(error) from error
            raise ProviderError(
                ProviderErrorCode.INVALID_PROVIDER_RESPONSE,
                "Ollama returned invalid model capability metadata",
            ) from error

        raw_capabilities = payload.get("capabilities", []) if isinstance(payload, dict) else []
        capabilities = {item.lower() for item in raw_capabilities if isinstance(item, str)}
        chat = bool(capabilities & {"completion", "chat", "generate"})
        embeddings = bool(capabilities & {"embedding", "embeddings"})
        if not chat and not embeddings:
            raise ProviderError(
                ProviderErrorCode.UNSUPPORTED_CAPABILITY,
                "Ollama did not report a supported chat or embedding capability for this model",
            )
        return ModelCapabilities(
            chat=chat,
            streaming=chat,
            embeddings=embeddings,
            capability_source=CapabilitySource.RUNTIME_PROBE,
        )

    async def stream_chat(
        self,
        *,
        model_id: str,
        messages: Sequence[ChatMessage],
        settings: GenerationSettings,
    ) -> AsyncIterator[GenerationEvent]:
        payload = {
            "model": model_id,
            "messages": [
                {"role": message.role.value, "content": message.content} for message in messages
            ],
            "stream": True,
            "options": {"temperature": settings.temperature},
        }
        try:
            async with (
                httpx.AsyncClient(
                    timeout=self.timeout_seconds, follow_redirects=False, headers=self._headers()
                ) as client,
                client.stream("POST", self._url("api/chat"), json=payload) as response,
            ):
                if response.is_error:
                    await response.aread()
                    raise _normalize_error(response)
                async for line in response.aiter_lines():
                    if not line:
                        continue
                    try:
                        event = json.loads(line)
                        content = _content_from_delta(event.get("message", {}).get("content"))
                    except (AttributeError, TypeError, json.JSONDecodeError) as error:
                        raise ProviderError(
                            ProviderErrorCode.INVALID_PROVIDER_RESPONSE,
                            "Ollama returned an invalid stream",
                        ) from error
                    if content:
                        yield GenerationEvent(GenerationEventType.TOKEN_DELTA, delta=content)
                    if event.get("done") is True:
                        yield GenerationEvent(GenerationEventType.COMPLETED, actual_model=model_id)
                        return
        except ProviderError:
            raise
        except httpx.HTTPError as error:
            raise _network_error(error) from error

    async def embed(
        self,
        *,
        model_id: str,
        texts: Sequence[str],
        settings: EmbeddingSettings,
    ) -> list[list[float]]:
        payload = {"model": model_id, "input": list(texts)}
        try:
            async with httpx.AsyncClient(
                timeout=self.timeout_seconds, follow_redirects=False, headers=self._headers()
            ) as client:
                response = await client.post(self._url("api/embed"), json=payload)
                if response.is_error:
                    raise _normalize_error(response)
                body = response.json()
        except ProviderError:
            raise
        except (httpx.HTTPError, ValueError) as error:
            if isinstance(error, httpx.HTTPError):
                raise _network_error(error) from error
            raise ProviderError(
                ProviderErrorCode.INVALID_PROVIDER_RESPONSE, "Ollama returned invalid embeddings"
            ) from error
        raw = body.get("embeddings", []) if isinstance(body, dict) else []
        try:
            vectors = [list(map(float, vector)) for vector in raw]
        except (TypeError, ValueError) as error:
            raise ProviderError(
                ProviderErrorCode.INVALID_PROVIDER_RESPONSE, "Ollama returned invalid embeddings"
            ) from error
        if len(vectors) != len(texts) or not vectors:
            raise ProviderError(
                ProviderErrorCode.INVALID_PROVIDER_RESPONSE, "Ollama returned invalid embeddings"
            )
        return vectors


class GeminiAdapter:
    """Gemini native REST adapter for chat, streaming, and embeddings."""

    def __init__(self, *, base_url: str, api_key: str, timeout_seconds: float = 30.0) -> None:
        if not api_key:
            raise ProviderError(
                ProviderErrorCode.INVALID_CREDENTIALS,
                "A Gemini API key is required",
            )
        self.endpoint = validate_endpoint_url(base_url)
        self.api_key = api_key
        self.timeout_seconds = timeout_seconds

    def _url(self, suffix: str) -> str:
        return f"{self.endpoint.url.rstrip('/')}/{suffix.lstrip('/')}"

    def _headers(self) -> dict[str, str]:
        return {"x-goog-api-key": self.api_key, "Accept": "application/json"}

    async def discover_models(self) -> list[ProviderModel]:
        try:
            async with httpx.AsyncClient(
                timeout=self.timeout_seconds, follow_redirects=False, headers=self._headers()
            ) as client:
                response = await client.get(self._url("models"))
                if response.is_error:
                    raise _normalize_error(response)
                payload = response.json()
        except ProviderError:
            raise
        except (httpx.HTTPError, ValueError) as error:
            if isinstance(error, httpx.HTTPError):
                raise _network_error(error) from error
            raise ProviderError(
                ProviderErrorCode.INVALID_PROVIDER_RESPONSE,
                "Gemini returned invalid model metadata",
            ) from error
        models = payload.get("models", []) if isinstance(payload, dict) else []
        result: list[ProviderModel] = []
        for model in models:
            if not isinstance(model, dict) or not isinstance(model.get("name"), str):
                continue
            model_id = model["name"].removeprefix("models/")
            result.append(
                ProviderModel(
                    model_id=model_id,
                    display_name=str(model.get("displayName") or model_id),
                    capabilities=ModelCapabilities(
                        capability_source=CapabilitySource.PROVIDER_METADATA
                    ),
                    description=str(model.get("description")) if model.get("description") else None,
                )
            )
        return result

    async def validate_model(self, model_id: str) -> ModelCapabilities:
        payload = {"contents": [{"role": "user", "parts": [{"text": "Reply with OK."}]}]}
        try:
            async with httpx.AsyncClient(
                timeout=self.timeout_seconds, follow_redirects=False, headers=self._headers()
            ) as client:
                response = await client.post(
                    self._url(f"models/{model_id}:generateContent"), json=payload
                )
                if response.is_error:
                    raise _normalize_error(response)
                if not isinstance(response.json(), dict):
                    raise ProviderError(
                        ProviderErrorCode.INVALID_PROVIDER_RESPONSE,
                        "Gemini returned an invalid validation response",
                    )
        except ProviderError:
            raise
        except (httpx.HTTPError, ValueError) as error:
            if isinstance(error, httpx.HTTPError):
                raise _network_error(error) from error
            raise ProviderError(
                ProviderErrorCode.INVALID_PROVIDER_RESPONSE,
                "Gemini returned an invalid validation response",
            ) from error
        return ModelCapabilities(
            chat=True,
            streaming=True,
            capability_source=CapabilitySource.RUNTIME_PROBE,
        )

    async def stream_chat(
        self,
        *,
        model_id: str,
        messages: Sequence[ChatMessage],
        settings: GenerationSettings,
    ) -> AsyncIterator[GenerationEvent]:
        system_parts = [message.content for message in messages if message.role.value == "system"]
        contents = [
            {
                "role": "model" if message.role.value == "assistant" else "user",
                "parts": [{"text": message.content}],
            }
            for message in messages
            if message.role.value != "system"
        ]
        payload: dict[str, object] = {
            "contents": contents,
            "generationConfig": {"temperature": settings.temperature},
        }
        if system_parts:
            payload["systemInstruction"] = {"parts": [{"text": "\n".join(system_parts)}]}
        if settings.max_output_tokens is not None:
            payload["generationConfig"] = {
                "temperature": settings.temperature,
                "maxOutputTokens": settings.max_output_tokens,
            }
        try:
            async with (
                httpx.AsyncClient(
                    timeout=self.timeout_seconds, follow_redirects=False, headers=self._headers()
                ) as client,
                client.stream(
                    "POST",
                    self._url(f"models/{model_id}:streamGenerateContent?alt=sse"),
                    json=payload,
                ) as response,
            ):
                if response.is_error:
                    await response.aread()
                    raise _normalize_error(response)
                async for line in response.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    try:
                        event = json.loads(line.removeprefix("data:").strip())
                        candidates = event.get("candidates", [])
                        parts = (
                            candidates[0].get("content", {}).get("parts", []) if candidates else []
                        )
                        content = "".join(
                            str(part.get("text", "")) for part in parts if isinstance(part, dict)
                        )
                    except (AttributeError, IndexError, TypeError, json.JSONDecodeError) as error:
                        raise ProviderError(
                            ProviderErrorCode.INVALID_PROVIDER_RESPONSE,
                            "Gemini returned an invalid stream",
                        ) from error
                    if content:
                        yield GenerationEvent(GenerationEventType.TOKEN_DELTA, delta=content)
        except ProviderError:
            raise
        except httpx.HTTPError as error:
            raise _network_error(error) from error
        yield GenerationEvent(GenerationEventType.COMPLETED, actual_model=model_id)

    async def embed(
        self,
        *,
        model_id: str,
        texts: Sequence[str],
        settings: EmbeddingSettings,
    ) -> list[list[float]]:
        vectors: list[list[float]] = []
        try:
            async with httpx.AsyncClient(
                timeout=self.timeout_seconds, follow_redirects=False, headers=self._headers()
            ) as client:
                for value in texts:
                    response = await client.post(
                        self._url(f"models/{model_id}:embedContent"),
                        json={
                            "content": {"parts": [{"text": f"{settings.document_prefix}{value}"}]},
                            "taskType": "RETRIEVAL_DOCUMENT",
                        },
                    )
                    if response.is_error:
                        raise _normalize_error(response)
                    payload = response.json()
                    vector_values = payload.get("embedding", {}).get("values", [])
                    vectors.append([float(item) for item in vector_values])
        except ProviderError:
            raise
        except (httpx.HTTPError, TypeError, ValueError) as error:
            if isinstance(error, httpx.HTTPError):
                raise _network_error(error) from error
            raise ProviderError(
                ProviderErrorCode.INVALID_PROVIDER_RESPONSE,
                "Gemini returned invalid embeddings",
            ) from error
        if len(vectors) != len(texts) or not vectors:
            raise ProviderError(
                ProviderErrorCode.INVALID_PROVIDER_RESPONSE,
                "Gemini returned invalid embeddings",
            )
        return vectors

"""Embedding provider ports and OpenAI-compatible adapter."""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
from collections.abc import Callable
from typing import Any, Protocol
from urllib.error import URLError
from urllib.request import Request, urlopen

from bi_contracts import BiAgentError, EmbeddingSpec

from bi_retrieval.text import TextAnalyzer

EmbeddingTransport = Callable[
    [str, dict[str, Any], dict[str, str], float], dict[str, Any]
]


class EmbeddingProvider(Protocol):
    """Versioned external or local embedding port."""

    @property
    def spec(self) -> EmbeddingSpec: ...

    async def embed_documents(
        self,
        texts: list[str],
        *,
        timeout_seconds: float = 8.0,
    ) -> list[list[float]]: ...

    async def embed_query(
        self,
        text: str,
        *,
        timeout_seconds: float = 8.0,
    ) -> list[float]: ...


class OpenAICompatibleEmbeddingProvider:
    """Call an OpenAI-compatible ``/embeddings`` service."""

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        dimension: int,
        revision: str = "unversioned",
        api_key: str | None = None,
        normalize: bool = True,
        transport: EmbeddingTransport | None = None,
        adapter_version: str = "openai-compatible-v1",
        provider: str = "openai-compatible",
        endpoint_ref: str | None = None,
        batch_size: int = 32,
        max_concurrency: int = 3,
    ) -> None:
        if batch_size < 1:
            raise ValueError("batch_size must be positive")
        if max_concurrency < 1:
            raise ValueError("max_concurrency must be positive")
        self._base_url = base_url.rstrip("/")
        self._embeddings_url = (
            self._base_url
            if self._base_url.endswith("/embeddings")
            else f"{self._base_url}/embeddings"
        )
        self._api_key = api_key
        self._transport = transport or self._urllib_transport
        self._batch_size = batch_size
        self._max_concurrency = max_concurrency
        self._spec = EmbeddingSpec(
            provider=provider,
            model=model,
            revision=revision,
            dimension=dimension,
            normalize=normalize,
            endpoint_ref=endpoint_ref,
            adapter_version=adapter_version,
        )

    @property
    def spec(self) -> EmbeddingSpec:
        return self._spec

    async def embed_documents(
        self,
        texts: list[str],
        *,
        timeout_seconds: float = 8.0,
    ) -> list[list[float]]:
        if not texts:
            return []
        batches = [
            texts[start : start + self._batch_size]
            for start in range(0, len(texts), self._batch_size)
        ]
        semaphore = asyncio.Semaphore(self._max_concurrency)

        async def embed_batch(batch: list[str]) -> list[list[float]]:
            async with semaphore:
                vectors = await self._vectors(
                    batch,
                    timeout_seconds=timeout_seconds,
                )
            if len(vectors) != len(batch):
                raise BiAgentError(
                    "embedding_response_invalid",
                    "Embedding service returned an unexpected number of vectors",
                    status_code=502,
                )
            return vectors

        batch_results = await asyncio.gather(*(embed_batch(batch) for batch in batches))
        return [vector for batch in batch_results for vector in batch]

    async def embed_query(
        self,
        text: str,
        *,
        timeout_seconds: float = 8.0,
    ) -> list[float]:
        vectors = await self._vectors([text], timeout_seconds=timeout_seconds)
        return vectors[0]

    async def _vectors(
        self, texts: list[str], *, timeout_seconds: float
    ) -> list[list[float]]:
        body = {"model": self._spec.model, "input": texts}
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        try:
            payload = await asyncio.to_thread(
                self._transport,
                self._embeddings_url,
                body,
                headers,
                timeout_seconds,
            )
        except (OSError, URLError, TimeoutError, ValueError) as exc:
            raise BiAgentError(
                "embedding_service_failed",
                "Embedding 服务暂不可用",
                status_code=503,
            ) from exc
        data = payload.get("data")
        if not isinstance(data, list):
            raise BiAgentError(
                "embedding_response_invalid",
                "Embedding 服务返回格式无效",
                status_code=502,
            )
        ordered = sorted(data, key=lambda item: int(item.get("index", 0)))
        vectors: list[list[float]] = []
        for item in ordered:
            raw = item.get("embedding")
            if not isinstance(raw, list):
                raise BiAgentError(
                    "embedding_response_invalid",
                    "Embedding 服务缺少向量",
                    status_code=502,
                )
            vector = [float(value) for value in raw]
            if len(vector) != self._spec.dimension:
                raise BiAgentError(
                    "embedding_dimension_mismatch",
                    f"Expected {self._spec.dimension} dimensions, got {len(vector)}",
                    status_code=502,
                )
            vectors.append(_normalize(vector) if self._spec.normalize else vector)
        return vectors

    @staticmethod
    def _urllib_transport(
        url: str,
        payload: dict[str, Any],
        headers: dict[str, str],
        timeout_seconds: float,
    ) -> dict[str, Any]:
        request = Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        with urlopen(request, timeout=timeout_seconds) as response:
            decoded = json.loads(response.read().decode("utf-8"))
        if not isinstance(decoded, dict):
            raise ValueError("embedding response must be a JSON object")
        return decoded


class HashingEmbeddingProvider:
    """Deterministic local provider intended for tests and development only."""

    def __init__(
        self,
        analyzer: TextAnalyzer,
        *,
        dimension: int = 64,
        revision: str = "hash-v1",
    ) -> None:
        self._analyzer = analyzer
        self._spec = EmbeddingSpec(
            provider="local-hash-test-only",
            model=f"token-hash-{dimension}",
            revision=revision,
            dimension=dimension,
            normalize=True,
            adapter_version="1",
        )

    @property
    def spec(self) -> EmbeddingSpec:
        return self._spec

    async def embed_documents(
        self,
        texts: list[str],
        *,
        timeout_seconds: float = 8.0,
    ) -> list[list[float]]:
        del timeout_seconds
        return [self._embed(text) for text in texts]

    async def embed_query(
        self,
        text: str,
        *,
        timeout_seconds: float = 8.0,
    ) -> list[float]:
        del timeout_seconds
        return self._embed(text)

    def _embed(self, text: str) -> list[float]:
        vector = [0.0] * self.spec.dimension
        for token in self._analyzer.analyze(text):
            digest = hashlib.sha256(token.encode("utf-8")).digest()
            bucket = int.from_bytes(digest[:4], "big") % self.spec.dimension
            sign = 1.0 if digest[4] % 2 == 0 else -1.0
            vector[bucket] += sign
        return _normalize(vector)


def cosine_similarity(left: list[float], right: list[float]) -> float:
    if len(left) != len(right):
        raise BiAgentError(
            "embedding_dimension_mismatch",
            "Cosine vectors must have equal dimensions",
            status_code=422,
        )
    numerator = sum(a * b for a, b in zip(left, right, strict=True))
    left_norm = math.sqrt(sum(value * value for value in left))
    right_norm = math.sqrt(sum(value * value for value in right))
    if left_norm == 0 or right_norm == 0:
        return 0.0
    return numerator / (left_norm * right_norm)


def _normalize(vector: list[float]) -> list[float]:
    norm = math.sqrt(sum(value * value for value in vector))
    if norm == 0:
        return vector
    return [value / norm for value in vector]

"""OpenRouter embedding adapter that reuses the active LLM credential."""

from __future__ import annotations

from bi_contracts import BiAgentError, EmbeddingSettings, EmbeddingSpec
from bi_platform import EmbeddingConnection, LlmConnection, PlatformSettingsService
from bi_retrieval import EmbeddingProvider, OpenAICompatibleEmbeddingProvider

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
DEFAULT_EMBEDDING_MODEL = "baai/bge-m3"
DEFAULT_EMBEDDING_DIMENSION = 1024
DEFAULT_EMBEDDING_REVISION = "openrouter-baai-bge-m3"


class ConfiguredEmbeddingProvider:
    """Resolve the OpenRouter key from encrypted LLM settings on each request."""

    def __init__(
        self,
        *,
        settings_service: PlatformSettingsService,
        tenant_id: str = "platform",
        bootstrap_connection: LlmConnection | None = None,
        fallback_api_key: str | None = None,
        base_url: str | None = None,
        model: str = DEFAULT_EMBEDDING_MODEL,
        revision: str = DEFAULT_EMBEDDING_REVISION,
        dimension: int = DEFAULT_EMBEDDING_DIMENSION,
        timeout_seconds: float = 8.0,
        batch_size: int = 32,
        max_concurrency: int = 3,
    ) -> None:
        self._settings = settings_service
        self._tenant_id = tenant_id
        self._bootstrap_connection = bootstrap_connection
        self._fallback_api_key = fallback_api_key
        self._base_url = (base_url or OPENROUTER_BASE_URL).rstrip("/")
        self._model = model or DEFAULT_EMBEDDING_MODEL
        self._revision = revision
        self._dimension = dimension
        self._timeout_seconds = timeout_seconds
        self._batch_size = batch_size
        self._max_concurrency = max_concurrency

    @property
    def spec(self) -> EmbeddingSpec:
        settings = self._effective_settings()
        return EmbeddingSpec(
            provider="openrouter",
            model=settings.model or self._model,
            revision=settings.revision or self._revision,
            dimension=settings.dimension,
            distance_metric="cosine",
            normalize=True,
            endpoint_ref=(settings.endpoint or self._base_url).rstrip("/"),
            adapter_version="openai-compatible-v1",
        )

    @property
    def timeout_seconds(self) -> float:
        return self._effective_settings().timeout_seconds

    @property
    def cache_key(self) -> tuple[object, ...]:
        settings = self._effective_settings()
        return (
            settings.enabled,
            settings.endpoint,
            settings.model,
            settings.revision,
            settings.dimension,
            settings.timeout_seconds,
            settings.batch_size,
            settings.max_concurrency,
            settings.updated_at.isoformat() if settings.updated_at else None,
        )

    async def embed_documents(
        self,
        texts: list[str],
        *,
        timeout_seconds: float = 8.0,
    ) -> list[list[float]]:
        provider = self._provider()
        return await provider.embed_documents(
            texts,
            timeout_seconds=timeout_seconds,
        )

    async def embed_query(
        self,
        text: str,
        *,
        timeout_seconds: float = 8.0,
    ) -> list[float]:
        provider = self._provider()
        return await provider.embed_query(
            text,
            timeout_seconds=timeout_seconds,
        )

    def _provider(self) -> EmbeddingProvider:
        connection = self._settings.get_embedding_connection(
            self._tenant_id,
            fallback=self._fallback_connection(),
        )
        if connection is None:
            raise BiAgentError(
                "embedding_not_configured",
                "Embedding 配置已停用或缺少必填项。",
                status_code=503,
            )
        return OpenAICompatibleEmbeddingProvider(
            base_url=connection.endpoint,
            model=connection.model,
            revision=connection.revision,
            dimension=connection.dimension,
            api_key=self._resolve_api_key(),
            provider="openrouter",
            endpoint_ref=connection.endpoint,
            batch_size=connection.batch_size,
            max_concurrency=connection.max_concurrency,
        )

    def _effective_settings(self) -> EmbeddingSettings:
        return self._settings.get_embedding(
            self._tenant_id,
            fallback=self._fallback_settings(),
        )

    def _fallback_settings(self) -> EmbeddingSettings:
        return EmbeddingSettings(
            tenant_id=self._tenant_id,
            endpoint=self._base_url,
            model=self._model,
            revision=self._revision,
            dimension=self._dimension,
            timeout_seconds=self._timeout_seconds,
            batch_size=self._batch_size,
            max_concurrency=self._max_concurrency,
            enabled=True,
        )

    def _fallback_connection(self) -> EmbeddingConnection:
        return EmbeddingConnection(
            endpoint=self._base_url,
            model=self._model,
            revision=self._revision,
            dimension=self._dimension,
            timeout_seconds=self._timeout_seconds,
            batch_size=self._batch_size,
            max_concurrency=self._max_concurrency,
        )

    def _resolve_api_key(self) -> str:
        configured = self._settings.get_llm(self._tenant_id)
        if configured.updated_at is not None:
            if not configured.enabled:
                raise BiAgentError(
                    "llm_not_configured",
                    "Embedding 服务需要启用已配置的 LLM 凭据。",
                    status_code=503,
                )
            try:
                connection = self._settings.get_llm_connection(self._tenant_id)
            except ValueError as exc:
                raise BiAgentError(
                    "llm_credential_invalid",
                    "平台已存 LLM 凭据无法解密，请在平台设置中重新保存 API key。",
                    status_code=503,
                ) from exc
            if connection is None or not connection.api_key:
                raise BiAgentError(
                    "llm_api_key_not_configured",
                    "Embedding 服务复用 LLM API key，请先在平台设置中配置 key。",
                    status_code=503,
                )
            return connection.api_key
        if (
            self._bootstrap_connection is not None
            and self._bootstrap_connection.api_key
        ):
            return self._bootstrap_connection.api_key
        if self._fallback_api_key:
            return self._fallback_api_key
        raise BiAgentError(
            "llm_api_key_not_configured",
            "Embedding 服务复用 LLM API key，请先配置 BI_LLM_API_KEY。",
            status_code=503,
        )

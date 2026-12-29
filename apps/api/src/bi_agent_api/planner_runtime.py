"""Planner adapter that reads encrypted LLM settings at request time."""

import asyncio
import logging
from collections.abc import Awaitable, Sequence
from concurrent.futures import ThreadPoolExecutor
from typing import TypeVar

from bi_agent import (
    OpenAICompatibleCandidateJudge,
    OpenAICompatibleChatModeRouter,
    RetrievalPlanner,
)
from bi_contracts import (
    AccessCapability,
    AccessRequirement,
    BiAgentError,
    ChatAvailability,
    ChatMode,
    ComparisonRequest,
    ConversationContext,
    PolicyResourceType,
    Principal,
    QuerySpec,
    RetrievalCandidate,
    RetrievalDocument,
    RetrieverEntityType,
)
from bi_governance import GovernanceService
from bi_platform import LlmConnection, PlatformSettingsService
from bi_retrieval import (
    AliasExactRetriever,
    BM25Retriever,
    DimensionValueRetriever,
    EmbeddingProvider,
    InMemoryRetrievalIndex,
    InMemoryVectorIndex,
    JiebaTextAnalyzer,
    RetrievalPipeline,
    RetrievalRuntime,
    Retriever,
    SQLiteRetrievalIndex,
    VectorRecord,
    VectorRetriever,
)
from bi_semantic import SemanticBinder, SemanticCatalog, SemanticEntityProjector
from sqlalchemy.engine import Engine

_T = TypeVar("_T")
logger = logging.getLogger(__name__)


class ConfiguredQuestionPlanner:
    """Use only the currently configured and enabled LLM connection."""

    def __init__(
        self,
        *,
        semantic_catalog: SemanticCatalog,
        settings_service: PlatformSettingsService,
        bootstrap_connection: LlmConnection | None,
        tenant_id: str = "default",
        embedding_provider: EmbeddingProvider | None = None,
        observation_user_dict: list[str] | None = None,
        retrieval_engine: Engine | None = None,
        governance_service: GovernanceService | None = None,
        retrieval_tenant_id: str = "default",
    ) -> None:
        self._catalog = semantic_catalog
        self._settings = settings_service
        self._bootstrap_connection = bootstrap_connection
        self._tenant_id = tenant_id
        self._embedding_provider = embedding_provider
        self._observation_user_dict = observation_user_dict or []
        self._retrieval_engine = retrieval_engine
        self._governance = governance_service
        self._retrieval_tenant_id = retrieval_tenant_id
        self._connection: LlmConnection | None = None
        self._planner: RetrievalPlanner | None = None
        self._catalog_signature: tuple[object, ...] | None = None

    def availability(self) -> ChatAvailability:
        if self._current_connection() is None:
            return ChatAvailability(
                available=False,
                message=(
                    "未配置可用的 LLM。请联系管理员在「模型与平台设置」中"
                    "填写 Endpoint 和默认模型，并启用模型连接。"
                ),
            )
        return ChatAvailability(
            available=True,
            message="LLM 已配置，可以使用智能分析工作台。",
        )

    def plan(
        self,
        question: str,
        *,
        principal: Principal | None = None,
        conversation_context: ConversationContext | None = None,
    ) -> QuerySpec:
        return self._resolve().plan(
            question,
            principal=principal,
            conversation_context=conversation_context,
        )

    def revise(
        self,
        question: str,
        base: QuerySpec,
        *,
        principal: Principal | None = None,
        conversation_context: ConversationContext | None = None,
    ) -> QuerySpec:
        return self._resolve().revise(
            question,
            base,
            principal=principal,
            conversation_context=conversation_context,
        )

    def plan_turn(
        self,
        question: str,
        *,
        principal: Principal | None = None,
        conversation_context: ConversationContext | None = None,
    ) -> QuerySpec:
        return self._resolve().plan_turn(
            question,
            principal=principal,
            conversation_context=conversation_context,
        )

    def resolve_mode(
        self,
        question: str,
        *,
        conversation_context: ConversationContext | None = None,
    ) -> ChatMode | None:
        return self._resolve().resolve_mode(
            question,
            conversation_context=conversation_context,
        )

    def plan_comparison(
        self,
        question: str,
        *,
        principal: Principal | None = None,
        conversation_context: ConversationContext | None = None,
    ) -> ComparisonRequest:
        return self._resolve().plan_comparison(
            question,
            principal=principal,
            conversation_context=conversation_context,
        )

    def _resolve(self) -> RetrievalPlanner:
        connection = self._current_connection()
        if connection is None:
            raise BiAgentError(
                "llm_not_configured",
                "分析工作台需要先配置并启用 LLM。",
                status_code=503,
            )
        if connection == self._connection and self._planner is not None:
            if self._catalog_signature == self._current_catalog_signature():
                return self._planner
        self._connection = connection
        self._planner = self._planner_for(connection)
        self._catalog_signature = self._current_catalog_signature()
        return self._planner

    def _current_connection(self) -> LlmConnection | None:
        return self._settings.get_llm_connection(
            self._tenant_id,
            fallback=self._bootstrap_connection,
        )

    def _planner_for(self, connection: LlmConnection) -> RetrievalPlanner:
        documents = SemanticEntityProjector(
            self._catalog,
            tenant_id=self._retrieval_tenant_id,
        ).project()
        user_dict = [
            *self._observation_user_dict,
            *self._document_business_words(documents),
        ]
        analyzer = JiebaTextAnalyzer(user_dict=user_dict)
        if self._retrieval_engine is None:
            retrieval_index: object = InMemoryRetrievalIndex(analyzer)
            retrieval_index.replace_documents(documents)  # type: ignore[attr-defined]
        else:
            sqlite_index = SQLiteRetrievalIndex(self._retrieval_engine, analyzer)
            sqlite_index.create_build(
                documents,
                tenant_id=self._retrieval_tenant_id,
                corpus_type="semantic",
                activate=True,
            )
            retrieval_index = sqlite_index
        retrievers: list[Retriever] = [
            AliasExactRetriever(retrieval_index, analyzer),
            BM25Retriever(retrieval_index, analyzer),
            DimensionValueRetriever(retrieval_index, analyzer),
        ]
        vector_retriever = self._build_vector_retriever(documents)
        if vector_retriever is not None:
            retrievers.append(vector_retriever)
        embedding_timeout = self._embedding_timeout_seconds()
        pipeline = RetrievalPipeline(
            retrievers,
            runtime=RetrievalRuntime(
                timeout_seconds=4.0,
                embedding_timeout_seconds=embedding_timeout,
                retriever_timeouts={"vector": embedding_timeout},
            ),
        )
        judge = OpenAICompatibleCandidateJudge(
            base_url=connection.endpoint,
            model=connection.model,
            api_key=connection.api_key,
            timeout_seconds=connection.timeout_seconds,
        )
        mode_router = OpenAICompatibleChatModeRouter(
            base_url=connection.endpoint,
            model=connection.model,
            api_key=connection.api_key,
            timeout_seconds=connection.timeout_seconds,
        )
        return RetrievalPlanner(
            semantic_catalog=self._catalog,
            retrieval_pipeline=pipeline,
            candidate_judge=judge,
            mode_router=mode_router,
            semantic_binder=SemanticBinder(
                self._catalog,
                access_checker=self._check_resource_access,
            ),
            tenant_id=self._retrieval_tenant_id,
            visibility_filter=self._can_discover_candidate,
        )

    def _can_discover_candidate(
        self,
        candidate: RetrievalCandidate,
        principal: Principal | None,
    ) -> bool:
        requirement = self._candidate_requirement(
            candidate,
            capability=AccessCapability.DISCOVER,
        )
        if requirement is None:
            return True
        return self._allowed(principal, requirement)

    def _check_resource_access(
        self,
        resource_type: str,
        resource_id: str,
        principal: Principal | None,
    ) -> bool:
        policy_type = {
            "metric": PolicyResourceType.METRIC,
            "dimension": PolicyResourceType.DIMENSION,
            "semantic_model": PolicyResourceType.SEMANTIC_MODEL,
        }.get(resource_type)
        if policy_type is None:
            return True
        parent_model_id = self._parent_model_id(policy_type, resource_id)
        return self._allowed(
            principal,
            AccessRequirement(
                resource_type=policy_type,
                resource_id=resource_id,
                parent_model_id=parent_model_id,
                capability=AccessCapability.USE,
            ),
        )

    def _allowed(
        self,
        principal: Principal | None,
        requirement: AccessRequirement,
    ) -> bool:
        if principal is None or self._governance is None:
            return True
        decision = self._governance.check_access(principal, [requirement])[0]
        return decision.allowed

    def _candidate_requirement(
        self,
        candidate: RetrievalCandidate,
        *,
        capability: AccessCapability,
    ) -> AccessRequirement | None:
        metadata = candidate.metadata
        model_id = metadata.get("model_id") or metadata.get("semantic_model")
        if not isinstance(model_id, str):
            model_id = None
        if candidate.entity_type is RetrieverEntityType.METRIC:
            return AccessRequirement(
                resource_type=PolicyResourceType.METRIC,
                resource_id=candidate.entity_id,
                parent_model_id=model_id,
                capability=capability,
            )
        if candidate.entity_type is RetrieverEntityType.DIMENSION:
            dimension_id = metadata.get("dimension_id") or metadata.get(
                "dimension_name"
            )
            if not isinstance(dimension_id, str) and ":" in candidate.entity_id:
                dimension_id = candidate.entity_id.split(":", 1)[1]
            if isinstance(dimension_id, str):
                return AccessRequirement(
                    resource_type=PolicyResourceType.DIMENSION,
                    resource_id=dimension_id,
                    parent_model_id=model_id,
                    capability=capability,
                )
        if candidate.entity_type is RetrieverEntityType.DIMENSION_VALUE:
            dimension_id = metadata.get("dimension_id") or metadata.get(
                "dimension_name"
            )
            if isinstance(dimension_id, str):
                return AccessRequirement(
                    resource_type=PolicyResourceType.DIMENSION,
                    resource_id=dimension_id,
                    parent_model_id=model_id,
                    capability=capability,
                )
        if candidate.entity_type is RetrieverEntityType.SEMANTIC_MODEL:
            return AccessRequirement(
                resource_type=PolicyResourceType.SEMANTIC_MODEL,
                resource_id=candidate.entity_id,
                capability=capability,
            )
        return None

    def _parent_model_id(
        self,
        resource_type: PolicyResourceType,
        resource_id: str,
    ) -> str | None:
        if resource_type is PolicyResourceType.SEMANTIC_MODEL:
            return None
        if resource_type is PolicyResourceType.METRIC:
            try:
                return self._catalog.get_metric(resource_id).definition.model_id
            except BiAgentError:
                return None
        for model in self._catalog.list_models():
            if any(
                dimension.resource_id == resource_id or dimension.name == resource_id
                for dimension in model.definition.dimensions
            ):
                return model.definition.model_id
        return None

    def _build_vector_retriever(
        self,
        documents: list[RetrievalDocument],
    ) -> VectorRetriever | None:
        if self._embedding_provider is None:
            return None
        vector_documents = [
            document
            for document in documents
            if document.entity_type is not RetrieverEntityType.DIMENSION_VALUE
        ]
        try:
            texts = [document.embedding_text() for document in vector_documents]
            vectors = _run_async(
                self._embedding_provider.embed_documents(
                    texts,
                    timeout_seconds=self._embedding_timeout_seconds(),
                )
            )
        except (BiAgentError, ValueError, KeyError, TypeError):
            logger.warning(
                "Embedding retrieval channel disabled after index build failure",
                exc_info=True,
            )
            return None
        vector_index = InMemoryVectorIndex(
            self._embedding_provider.spec,
            build_id=f"semantic:{self._current_catalog_signature()}",
        )
        vector_index.upsert(
            [
                VectorRecord(document=document, vector=tuple(vector))
                for document, vector in zip(
                    vector_documents,
                    vectors,
                    strict=True,
                )
            ]
        )
        return VectorRetriever(vector_index, self._embedding_provider)

    def _current_catalog_signature(self) -> tuple[object, ...]:
        models = tuple(
            (model.definition.model_id, model.version)
            for model in self._catalog.list_models()
        )
        metrics = tuple(
            (metric.metric_id, metric.version)
            for metric in self._catalog.list_metrics()
        )
        embedding_signature: object = None
        if self._embedding_provider is not None:
            embedding_signature = getattr(
                self._embedding_provider,
                "cache_key",
                self._embedding_provider.spec.fingerprint,
            )
        return (models, metrics, embedding_signature)

    def _embedding_timeout_seconds(self) -> float:
        if self._embedding_provider is None:
            return 8.0
        return float(getattr(self._embedding_provider, "timeout_seconds", 8.0))

    @staticmethod
    def _document_business_words(
        documents: Sequence[RetrievalDocument],
    ) -> list[str]:
        words: list[str] = []
        for document in documents:
            for value in (
                getattr(document, "display_name", None),
                getattr(document, "canonical_name", None),
                getattr(document, "english_name", None),
                *getattr(document, "aliases", ()),
            ):
                if isinstance(value, str) and value.strip():
                    words.append(value)
        return list(dict.fromkeys(words))


def _run_async(awaitable: Awaitable[_T]) -> _T:
    async def run() -> _T:
        return await awaitable

    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(run())
    with ThreadPoolExecutor(max_workers=1) as executor:
        return executor.submit(asyncio.run, run()).result()

"""Planner adapter that reads encrypted LLM settings at request time."""

from bi_agent import OpenAICompatiblePlanner, QuestionPlanner
from bi_contracts import (
    BiAgentError,
    ChatAvailability,
    ComparisonRequest,
    QuerySpec,
)
from bi_platform import LlmConnection, PlatformSettingsService
from bi_semantic import SemanticCatalog


class ConfiguredQuestionPlanner:
    """Use only the currently configured and enabled LLM connection."""

    def __init__(
        self,
        *,
        semantic_catalog: SemanticCatalog,
        settings_service: PlatformSettingsService,
        bootstrap_connection: LlmConnection | None,
        tenant_id: str = "default",
    ) -> None:
        self._catalog = semantic_catalog
        self._settings = settings_service
        self._bootstrap_connection = bootstrap_connection
        self._tenant_id = tenant_id
        self._connection: LlmConnection | None = None
        self._planner: QuestionPlanner | None = None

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

    def plan(self, question: str) -> QuerySpec:
        return self._resolve().plan(question)

    def revise(self, question: str, base: QuerySpec) -> QuerySpec:
        return self._resolve().revise(question, base)

    def plan_comparison(self, question: str) -> ComparisonRequest:
        return self._resolve().plan_comparison(question)

    def _resolve(self) -> QuestionPlanner:
        connection = self._current_connection()
        if connection is None:
            raise BiAgentError(
                "llm_not_configured",
                "分析工作台需要先配置并启用 LLM。",
                status_code=503,
            )
        if connection == self._connection and self._planner is not None:
            return self._planner
        self._connection = connection
        self._planner = self._planner_for(connection)
        return self._planner

    def _current_connection(self) -> LlmConnection | None:
        return self._settings.get_llm_connection(
            self._tenant_id,
            fallback=self._bootstrap_connection,
        )

    def _planner_for(self, connection: LlmConnection) -> QuestionPlanner:
        return OpenAICompatiblePlanner(
            semantic_catalog=self._catalog,
            base_url=connection.endpoint,
            model=connection.model,
            api_key=connection.api_key,
            timeout_seconds=connection.timeout_seconds,
        )

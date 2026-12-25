"""Planner adapter that reads encrypted LLM settings at request time."""

from bi_agent import (
    DeterministicQuestionPlanner,
    OpenAICompatiblePlanner,
    QuestionPlanner,
)
from bi_contracts import ComparisonRequest, QuerySpec
from bi_platform import LlmConnection, PlatformSettingsService
from bi_semantic import SemanticCatalog


class ConfiguredQuestionPlanner:
    """Use the saved endpoint and model, falling back to deterministic planning."""

    def __init__(
        self,
        *,
        semantic_catalog: SemanticCatalog,
        settings_service: PlatformSettingsService,
        fallback: DeterministicQuestionPlanner,
        bootstrap_connection: LlmConnection | None,
        tenant_id: str = "default",
    ) -> None:
        self._catalog = semantic_catalog
        self._settings = settings_service
        self._fallback = fallback
        self._bootstrap_connection = bootstrap_connection
        self._tenant_id = tenant_id
        self._connection: LlmConnection | None = bootstrap_connection
        self._planner: QuestionPlanner = self._planner_for(bootstrap_connection)

    def plan(self, question: str) -> QuerySpec:
        return self._resolve().plan(question)

    def revise(self, question: str, base: QuerySpec) -> QuerySpec:
        return self._resolve().revise(question, base)

    def plan_comparison(self, question: str) -> ComparisonRequest:
        return self._resolve().plan_comparison(question)

    def _resolve(self) -> QuestionPlanner:
        connection = self._settings.get_llm_connection(
            self._tenant_id,
            fallback=self._bootstrap_connection,
        )
        if connection == self._connection:
            return self._planner
        self._connection = connection
        self._planner = self._planner_for(connection)
        return self._planner

    def _planner_for(self, connection: LlmConnection | None) -> QuestionPlanner:
        if connection is None:
            return self._fallback
        return OpenAICompatiblePlanner(
            semantic_catalog=self._catalog,
            base_url=connection.endpoint,
            model=connection.model,
            api_key=connection.api_key,
            timeout_seconds=connection.timeout_seconds,
            fallback=self._fallback,
        )

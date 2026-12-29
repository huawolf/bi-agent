"""OpenAI-compatible structured planner."""

import json
from collections.abc import Callable
from datetime import datetime
from typing import Any
from urllib.error import URLError
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

from bi_contracts import (
    BiAgentError,
    ComparisonRequest,
    ConversationContext,
    Principal,
    QuerySpec,
)
from bi_semantic import SemanticCatalog
from pydantic import ValidationError

CompletionTransport = Callable[[str, dict[str, Any], dict[str, str]], dict[str, Any]]


def _conversation_extra(
    context: ConversationContext | None,
) -> dict[str, object]:
    if context is None:
        return {}
    snapshot = context.model_dump(mode="json")
    snapshot["current_datetime"] = datetime.now(ZoneInfo("Asia/Shanghai")).isoformat()
    return {"conversation_context": snapshot}


class OpenAICompatiblePlanner:
    """Ask an LLM for validated structured planning contracts."""

    def __init__(
        self,
        *,
        semantic_catalog: SemanticCatalog,
        base_url: str,
        model: str,
        api_key: str | None = None,
        timeout_seconds: float = 30.0,
        transport: CompletionTransport | None = None,
    ) -> None:
        self._catalog = semantic_catalog
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._api_key = api_key
        self._timeout_seconds = timeout_seconds
        self._transport = transport or self._urllib_transport
        self._chat_completions_url = (
            self._base_url
            if self._base_url.endswith("/chat/completions")
            else f"{self._base_url}/chat/completions"
        )

    def plan(
        self,
        question: str,
        *,
        principal: Principal | None = None,
        conversation_context: ConversationContext | None = None,
    ) -> QuerySpec:
        del principal
        try:
            payload = self._request_contract(
                task="Create a QuerySpec that answers the user's BI question.",
                question=question,
                schema=QuerySpec.model_json_schema(),
                extra=_conversation_extra(conversation_context),
            )
            spec = QuerySpec.model_validate(payload)
            self._validate_query_spec(spec)
            return spec
        except (
            OSError,
            URLError,
            TimeoutError,
            ValueError,
            ValidationError,
            BiAgentError,
        ) as exc:
            raise BiAgentError(
                "llm_planning_failed",
                "模型规划失败，请检查 LLM 配置后重试。",
                status_code=502,
            ) from exc

    def revise(
        self,
        question: str,
        base: QuerySpec,
        *,
        principal: Principal | None = None,
        conversation_context: ConversationContext | None = None,
    ) -> QuerySpec:
        del principal
        try:
            payload = self._request_contract(
                task=(
                    "Revise the existing QuerySpec according to the follow-up. "
                    "Preserve unrelated fields."
                ),
                question=question,
                schema=QuerySpec.model_json_schema(),
                extra={
                    "current_query_spec": base.model_dump(mode="json"),
                    **_conversation_extra(conversation_context),
                },
            )
            spec = QuerySpec.model_validate(payload)
            self._validate_query_spec(spec)
            return spec
        except (
            OSError,
            URLError,
            TimeoutError,
            ValueError,
            ValidationError,
            BiAgentError,
        ) as exc:
            raise BiAgentError(
                "llm_planning_failed",
                "模型规划失败，请检查 LLM 配置后重试。",
                status_code=502,
            ) from exc

    def plan_turn(
        self,
        question: str,
        *,
        principal: Principal | None = None,
        conversation_context: ConversationContext | None = None,
    ) -> QuerySpec:
        del principal
        try:
            payload = self._request_contract(
                task=(
                    "Interpret the complete conversation history and return the final "
                    "QuerySpec for the current question. Decide whether to create a "
                    "new query or modify the active query from the user's meaning. "
                    "Preserve prior constraints that the current message does not "
                    "replace, remove constraints only when explicitly requested, and "
                    "resolve relative dates against current_datetime."
                ),
                question=question,
                schema=QuerySpec.model_json_schema(),
                extra=_conversation_extra(conversation_context),
            )
            spec = QuerySpec.model_validate(payload)
            self._validate_query_spec(spec)
            return spec
        except (
            OSError,
            URLError,
            TimeoutError,
            ValueError,
            ValidationError,
            BiAgentError,
        ) as exc:
            raise BiAgentError(
                "llm_planning_failed",
                "模型规划失败，请稍后重试。",
                status_code=502,
            ) from exc

    def plan_comparison(
        self,
        question: str,
        *,
        principal: Principal | None = None,
        conversation_context: ConversationContext | None = None,
    ) -> ComparisonRequest:
        del principal
        try:
            payload = self._request_contract(
                task=(
                    "Create a ComparisonRequest. Resolve relative dates into explicit "
                    "timezone-aware current_time_range and baseline_time_range values."
                ),
                question=question,
                schema=ComparisonRequest.model_json_schema(),
                extra={
                    "current_datetime": datetime.now(
                        ZoneInfo("Asia/Shanghai")
                    ).isoformat(),
                    "timezone": "Asia/Shanghai",
                    **_conversation_extra(conversation_context),
                },
            )
            request = ComparisonRequest.model_validate(payload)
            self._validate_comparison_request(request)
            return request
        except (
            OSError,
            URLError,
            TimeoutError,
            ValueError,
            ValidationError,
            BiAgentError,
        ) as exc:
            raise BiAgentError(
                "llm_planning_failed",
                "模型规划失败，请检查 LLM 配置后重试。",
                status_code=502,
            ) from exc

    def _request_contract(
        self,
        *,
        task: str,
        question: str,
        schema: dict[str, Any],
        extra: dict[str, object],
    ) -> dict[str, Any]:
        system = (
            "You are a BI semantic planner. Return JSON only. Use only published "
            "metric ids, dimension names, semantic model ids, and allowed filter "
            "operators from the supplied schema. Use "
            "conversation_context.recent_turns, active_query_spec, and "
            "current_datetime as the full conversational context. Interpret the "
            "current question from its meaning instead of a keyword table. Never "
            "generate SQL."
        )
        context = {
            "task": task,
            "question": question,
            "output_schema": schema,
            "semantic_models": [
                model.model_dump(mode="json") for model in self._catalog.list_models()
            ],
            "published_metrics": [
                metric.model_dump(mode="json")
                for metric in self._catalog.list_metrics()
            ],
            **extra,
        }
        body = {
            "model": self._model,
            "temperature": 0,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": json.dumps(context, ensure_ascii=False)},
            ],
        }
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        response = self._transport(
            self._chat_completions_url,
            body,
            headers,
        )
        content = response["choices"][0]["message"]["content"]
        if not isinstance(content, str):
            raise ValueError("Model response content must be a JSON string")
        return _json_object(content)

    def _urllib_transport(
        self,
        url: str,
        payload: dict[str, Any],
        headers: dict[str, str],
    ) -> dict[str, Any]:
        request = Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        with urlopen(request, timeout=self._timeout_seconds) as response:
            decoded = json.loads(response.read().decode("utf-8"))
        if not isinstance(decoded, dict):
            raise ValueError("Model response must be a JSON object")
        return decoded

    def _validate_query_spec(self, spec: QuerySpec) -> None:
        if len(spec.model_ids) != 1:
            raise ValueError("LLM QuerySpec must reference exactly one model")
        model_ref = spec.model_ids[0]
        model = self._catalog.get_model(model_ref.model_id, model_ref.version)
        dimensions = {item.name for item in model.definition.dimensions}
        for metric_ref in spec.metrics:
            metric = self._catalog.get_metric(
                metric_ref.metric_id,
                metric_ref.version,
            )
            if metric.definition.model_id != model_ref.model_id:
                raise ValueError("LLM QuerySpec references a metric from another model")
        if any(item.name not in dimensions for item in spec.dimensions):
            raise ValueError("LLM QuerySpec references an unknown dimension")
        if any(item.field not in dimensions for item in spec.filters):
            raise ValueError("LLM QuerySpec filters on an unknown dimension")
        if (
            spec.time_range is not None
            and spec.time_range.field is not None
            and spec.time_range.field not in dimensions
        ):
            raise ValueError("LLM QuerySpec uses an unknown time dimension")

    def _validate_comparison_request(self, request: ComparisonRequest) -> None:
        model = self._catalog.get_model(request.model_id)
        dimensions = {item.name for item in model.definition.dimensions}
        metric = self._catalog.get_metric(
            request.metric_id,
            request.metric_version,
        )
        if metric.definition.model_id != request.model_id:
            raise ValueError("LLM comparison metric does not belong to its model")
        if request.dimension.name not in dimensions:
            raise ValueError("LLM comparison uses an unknown dimension")
        if any(item.field not in dimensions for item in request.filters):
            raise ValueError("LLM comparison filters on an unknown dimension")


def _json_object(content: str) -> dict[str, Any]:
    normalized = content.strip()
    if normalized.startswith("```"):
        normalized = normalized.strip("`")
        if normalized.startswith("json"):
            normalized = normalized[4:].lstrip()
    decoded = json.loads(normalized)
    if not isinstance(decoded, dict):
        raise ValueError("Model content must decode to a JSON object")
    return decoded

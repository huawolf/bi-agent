"""Deterministic semantic correction and validation before SQL compilation."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import TypeVar

from bi_contracts import (
    BiAgentError,
    CorrectionRecord,
    DataType,
    DimensionDefinition,
    FilterExpr,
    FilterOperator,
    MetricFilterExpr,
    MetricType,
    MetricVersion,
    QueryMode,
    QuerySpec,
    SemanticModelVersion,
    UnsupportedCapabilityError,
)

from bi_semantic.catalog import SemanticCatalog


@dataclass(frozen=True)
class SemanticCorrectionResult:
    """A normalized query spec plus the deterministic changes applied to it."""

    spec: QuerySpec
    corrections: list[CorrectionRecord]


class SemanticCorrector:
    """Apply only semantics-preserving corrections to a typed ``QuerySpec``."""

    rule_version = "1"

    def correct(self, spec: QuerySpec) -> SemanticCorrectionResult:
        corrections: list[CorrectionRecord] = []
        metric_ids = {item.metric_id for item in spec.metrics}
        filters: list[FilterExpr] = []
        moved_filters: list[FilterExpr] = []
        metric_filters = list(spec.metric_filters)
        for item in spec.filters:
            metric_filter = _as_metric_filter(item, metric_ids)
            if metric_filter is None:
                filters.append(item)
                continue
            moved_filters.append(item)
            metric_filters.append(metric_filter)

        if moved_filters:
            corrections.append(
                CorrectionRecord(
                    rule_id="move_metric_threshold_to_post_aggregation",
                    rule_version=self.rule_version,
                    before=[item.model_dump(mode="json") for item in moved_filters],
                    after=[
                        item.model_dump(mode="json")
                        for item in metric_filters[-len(moved_filters) :]
                    ],
                    reason="指标阈值属于聚合后的 metric_filters",
                )
            )

        deduped_filters = _dedupe_filters(filters)
        if len(deduped_filters) != len(filters):
            corrections.append(
                CorrectionRecord(
                    rule_id="dedupe_pre_aggregation_filters",
                    rule_version=self.rule_version,
                    before=[item.model_dump(mode="json") for item in filters],
                    after=[item.model_dump(mode="json") for item in deduped_filters],
                    reason="移除完全重复的聚合前过滤条件",
                )
            )

        deduped_metric_filters = _dedupe_metric_filters(metric_filters)
        if len(deduped_metric_filters) != len(metric_filters):
            corrections.append(
                CorrectionRecord(
                    rule_id="dedupe_post_aggregation_metric_filters",
                    rule_version=self.rule_version,
                    before=[item.model_dump(mode="json") for item in metric_filters],
                    after=[
                        item.model_dump(mode="json") for item in deduped_metric_filters
                    ],
                    reason="移除完全重复的聚合后指标过滤条件",
                )
            )

        corrected = spec.model_copy(
            update={
                "filters": deduped_filters,
                "metric_filters": deduped_metric_filters,
            }
        )
        return SemanticCorrectionResult(
            spec=corrected,
            corrections=corrections,
        )


class SemanticValidator:
    """Validate a query against authoritative published semantic definitions."""

    def __init__(self, catalog: SemanticCatalog) -> None:
        self._catalog = catalog

    def validate(self, spec: QuerySpec) -> None:
        model = self._validate_model(spec)
        dimensions = _dimensions_by_name(model)
        selected_dimension_names = self._validate_dimensions(
            spec,
            model,
            dimensions,
        )
        metrics = self._validate_metrics(spec, model, selected_dimension_names)
        self._validate_filters(spec, dimensions)
        self._validate_metric_compatibility(
            spec,
            metrics,
            dimensions,
        )
        self._validate_time_range(spec, model, dimensions)
        self._validate_outputs(spec)
        self._validate_query_mode(spec, dimensions)

    def _validate_model(self, spec: QuerySpec) -> SemanticModelVersion:
        if len(spec.model_ids) != 1:
            raise UnsupportedCapabilityError(
                "Current compiler accepts exactly one semantic model per query"
            )
        model_ref = spec.model_ids[0]
        return self._catalog.get_model(model_ref.model_id, model_ref.version)

    @staticmethod
    def _validate_dimensions(
        spec: QuerySpec,
        model: SemanticModelVersion,
        dimensions: dict[str, DimensionDefinition],
    ) -> set[str]:
        selected: set[str] = set()
        for selection in spec.dimensions:
            dimension = dimensions.get(selection.name)
            if dimension is None:
                raise BiAgentError(
                    "dimension_not_found",
                    f"Dimension {selection.name} does not exist in "
                    f"{model.definition.model_id}",
                )
            if selection.grain is not None and dimension.data_type not in {
                DataType.DATE,
                DataType.DATETIME,
            }:
                raise BiAgentError(
                    "time_grain_not_applicable",
                    f"Dimension {selection.name} is not a date or datetime",
                )
            selected.add(dimension.name)
        return selected

    def _validate_metrics(
        self,
        spec: QuerySpec,
        model: SemanticModelVersion,
        selected_dimension_names: set[str],
    ) -> list[MetricVersion]:
        metrics: list[MetricVersion] = []
        for metric_ref in spec.metrics:
            metric = self._catalog.get_metric(
                metric_ref.metric_id,
                metric_ref.version,
            )
            if metric.definition.model_id != model.definition.model_id:
                raise BiAgentError(
                    "metric_model_mismatch",
                    f"Metric {metric.metric_id} does not belong to semantic model "
                    f"{model.definition.model_id}",
                )
            _validate_composite_shape(
                metric,
                selected_dimension_names,
                model,
            )
            metrics.append(metric)
        return metrics

    @staticmethod
    def _validate_filters(
        spec: QuerySpec,
        dimensions: dict[str, DimensionDefinition],
    ) -> None:
        metric_ids = {item.metric_id for item in spec.metrics}
        for item in spec.filters:
            if item.field in metric_ids:
                raise BiAgentError(
                    "metric_filter_position_required",
                    f"Metric threshold {item.field} must use post-aggregation "
                    "metric_filters",
                    details={"slot": "metric_filters"},
                )
            if item.field not in dimensions:
                raise BiAgentError(
                    "filter_dimension_not_found",
                    f"Filter dimension {item.field} does not exist",
                )

    @staticmethod
    def _validate_metric_compatibility(
        spec: QuerySpec,
        metrics: list[MetricVersion],
        dimensions: dict[str, DimensionDefinition],
    ) -> None:
        for metric in metrics:
            definition = metric.definition
            selected_names = [dimensions[item.name].name for item in spec.dimensions]
            filter_names = [dimensions[item.field].name for item in spec.filters]
            for dimension_name in (*selected_names, *filter_names):
                if (
                    definition.supported_dimensions
                    and dimension_name not in definition.supported_dimensions
                ) or dimension_name in definition.excluded_dimensions:
                    action = (
                        "grouped by"
                        if dimension_name in selected_names
                        else "filtered by"
                    )
                    raise BiAgentError(
                        "metric_dimension_incompatible",
                        f"Metric {metric.metric_id} cannot be {action} "
                        f"dimension {dimension_name}",
                    )

    @staticmethod
    def _validate_time_range(
        spec: QuerySpec,
        model: SemanticModelVersion,
        dimensions: dict[str, DimensionDefinition],
    ) -> None:
        time_range = spec.time_range
        if time_range is None:
            return
        field_name = time_range.field or model.definition.default_time_dimension
        dimension = dimensions.get(field_name)
        if dimension is None:
            raise BiAgentError(
                "time_dimension_not_found",
                f"Time dimension {field_name} does not exist in "
                f"{model.definition.model_id}",
            )
        if dimension.data_type not in {DataType.DATE, DataType.DATETIME}:
            raise BiAgentError(
                "time_dimension_not_temporal",
                f"Dimension {field_name} is not a date or datetime",
            )

    @staticmethod
    def _validate_outputs(spec: QuerySpec) -> None:
        output_names = [item.output_name for item in spec.dimensions]
        output_names.extend(item.metric_id for item in spec.metrics)
        if len(output_names) != len(set(output_names)):
            raise BiAgentError(
                "query_output_names_duplicate",
                "query output names must be unique",
            )
        unknown_order_fields = [
            order.field for order in spec.order_by if order.field not in output_names
        ]
        if unknown_order_fields:
            raise BiAgentError(
                "order_field_not_found",
                "Order fields must reference selected outputs: "
                + ", ".join(unknown_order_fields),
            )
        selected_metric_ids = {item.metric_id for item in spec.metrics}
        unknown_metric_filters = [
            item.metric_id
            for item in spec.metric_filters
            if item.metric_id not in selected_metric_ids
        ]
        if unknown_metric_filters:
            raise BiAgentError(
                "metric_filter_unknown_metric",
                "Metric filters must reference selected metrics: "
                + ", ".join(unknown_metric_filters),
            )

    @staticmethod
    def _validate_query_mode(
        spec: QuerySpec,
        dimensions: dict[str, DimensionDefinition],
    ) -> None:
        selected_dimensions = [dimensions[item.name] for item in spec.dimensions]
        if spec.query_mode is QueryMode.TREND and not any(
            item.data_type in {DataType.DATE, DataType.DATETIME}
            for item in selected_dimensions
        ):
            raise BiAgentError(
                "trend_time_dimension_required",
                "趋势查询必须选择时间维度",
                status_code=422,
                details={"slot": "time_dimension"},
            )
        if spec.query_mode is QueryMode.RANKING and not spec.dimensions:
            raise BiAgentError(
                "ranking_dimension_required",
                "排名查询必须选择用于排名的维度",
                status_code=422,
                details={"slot": "dimension"},
            )
        if spec.query_mode is QueryMode.RANKING and not spec.order_by:
            raise BiAgentError(
                "ranking_order_required",
                "排名查询必须明确排序字段和方向",
                status_code=422,
                details={"slot": "order_by"},
            )
        if spec.query_mode is QueryMode.DISTRIBUTION and not spec.dimensions:
            raise BiAgentError(
                "distribution_dimension_required",
                "占比查询必须选择用于分配的维度",
                status_code=422,
                details={"slot": "dimension"},
            )


def _dimensions_by_name(
    model: SemanticModelVersion,
) -> dict[str, DimensionDefinition]:
    dimensions: dict[str, DimensionDefinition] = {}
    for item in model.definition.dimensions:
        dimensions[item.name] = item
        dimensions[item.resource_id] = item
    return dimensions


def _validate_composite_shape(
    metric: MetricVersion,
    selected_dimensions: set[str],
    model: SemanticModelVersion,
) -> None:
    definition = metric.definition
    if definition.metric_type is not MetricType.CUMULATIVE:
        return
    time_dimension = (
        definition.cumulative_time_dimension
        or definition.time_dimension
        or model.definition.default_time_dimension
    )
    required = {time_dimension, *definition.cumulative_partition_dimensions}
    missing = required - selected_dimensions
    if missing:
        raise BiAgentError(
            "cumulative_dimension_required",
            "Cumulative metric query must select dimensions: "
            + ", ".join(sorted(missing)),
        )


def _dedupe_filters(items: list[FilterExpr]) -> list[FilterExpr]:
    return _dedupe(items, lambda item: _json_key(item.model_dump(mode="json")))


def _as_metric_filter(
    item: FilterExpr,
    metric_ids: set[str],
) -> MetricFilterExpr | None:
    if item.field not in metric_ids:
        return None
    if item.operator not in {
        FilterOperator.EQ,
        FilterOperator.NE,
        FilterOperator.GT,
        FilterOperator.GTE,
        FilterOperator.LT,
        FilterOperator.LTE,
    }:
        return None
    if isinstance(item.value, bool) or not isinstance(item.value, (int, float)):
        return None
    return MetricFilterExpr(
        metric_id=item.field,
        operator=item.operator,
        value=float(item.value),
    )


def _dedupe_metric_filters(
    items: list[MetricFilterExpr],
) -> list[MetricFilterExpr]:
    return _dedupe(items, lambda item: _json_key(item.model_dump(mode="json")))


_T = TypeVar("_T")


def _dedupe(items: list[_T], key_fn: Callable[[_T], str]) -> list[_T]:
    result: list[_T] = []
    seen: set[str] = set()
    for item in items:
        key = key_fn(item)
        if key in seen:
            continue
        seen.add(key)
        result.append(item)
    return result


def _json_key(value: dict[str, object]) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


__all__ = [
    "SemanticCorrectionResult",
    "SemanticCorrector",
    "SemanticValidator",
]

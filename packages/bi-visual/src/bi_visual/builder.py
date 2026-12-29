"""Choose a controlled chart specification from a query and its result."""

from collections.abc import Sequence

from bi_contracts import (
    ChartEncoding,
    ChartSpec,
    ChartType,
    DimensionSelection,
    QueryMode,
    QuerySpec,
    ResultSet,
)


class ChartBuilder:
    """Build deterministic chart specifications without model-generated options."""

    def build(
        self,
        query_spec: QuerySpec,
        result: ResultSet,
        *,
        metric_labels: dict[str, str] | None = None,
        title: str | None = None,
    ) -> ChartSpec:
        labels = metric_labels or {}
        metric_names = [metrics.metric_id for metrics in query_spec.metrics]
        dimensions = query_spec.dimensions
        if (
            query_spec.query_mode is QueryMode.DETAIL
            or len(dimensions) > 2
            or (len(dimensions) > 1 and len(metric_names) > 1)
        ):
            return ChartSpec(
                chart_type=ChartType.TABLE,
                title=title or _chart_title(metric_names, dimensions, labels),
                encoding=ChartEncoding(x=None, y=metric_names),
                labels=labels,
            )
        if not dimensions and len(metric_names) == 1:
            return ChartSpec(
                chart_type=ChartType.METRIC_CARD,
                title=title or labels.get(metric_names[0], metric_names[0]),
                encoding=ChartEncoding(x=None, y=metric_names),
                labels=labels,
            )

        time_dimension = next(
            (item for item in dimensions if item.grain is not None),
            None,
        )
        trend_chart = query_spec.query_mode is QueryMode.TREND or (
            len(dimensions) == 1 and time_dimension is not None
        )
        x_field: str | None
        color: str | None
        if trend_chart and time_dimension is not None:
            x_field = time_dimension.output_name
            color = next(
                (
                    item.output_name
                    for item in dimensions
                    if item.output_name != x_field
                ),
                None,
            )
        else:
            x_field = dimensions[0].output_name if dimensions else None
            color = dimensions[1].output_name if len(dimensions) > 1 else None
        if (
            query_spec.query_mode is QueryMode.DISTRIBUTION
            and len(metric_names) == 1
            and len(dimensions) == 1
        ):
            chart_type = ChartType.PIE
        elif trend_chart:
            chart_type = ChartType.LINE
        else:
            chart_type = ChartType.BAR
        return ChartSpec(
            chart_type=chart_type,
            title=title or _chart_title(metric_names, dimensions, labels),
            encoding=ChartEncoding(x=x_field, y=metric_names, color=color),
            labels=labels,
        )


def _chart_title(
    metric_names: list[str],
    dimensions: Sequence[DimensionSelection],
    labels: dict[str, str],
) -> str:
    default_title = " / ".join(labels.get(name, name) for name in metric_names)
    if not dimensions:
        return default_title
    dimension_labels = "、".join(
        labels.get(item.output_name, item.output_name) for item in dimensions
    )
    return f"{default_title}（按{dimension_labels}）"

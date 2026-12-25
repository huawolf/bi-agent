"""Choose a controlled chart specification from a query and its result."""

from bi_contracts import ChartEncoding, ChartSpec, ChartType, QuerySpec, ResultSet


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
        if not dimensions and len(metric_names) == 1:
            return ChartSpec(
                chart_type=ChartType.METRIC_CARD,
                title=title or labels.get(metric_names[0], metric_names[0]),
                encoding=ChartEncoding(x=None, y=metric_names),
                labels=labels,
            )

        x_field = dimensions[0].output_name if dimensions else None
        color = dimensions[1].output_name if len(dimensions) > 1 else None
        chart_type = (
            ChartType.LINE
            if dimensions and dimensions[0].grain is not None
            else ChartType.BAR
        )
        default_title = " / ".join([*(labels.get(name, name) for name in metric_names)])
        if x_field is not None:
            default_title = f"{default_title}（按{labels.get(x_field, x_field)}）"
        return ChartSpec(
            chart_type=chart_type,
            title=title or default_title,
            encoding=ChartEncoding(x=x_field, y=metric_names, color=color),
            labels=labels,
        )

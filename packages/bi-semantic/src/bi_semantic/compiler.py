"""Compile structured semantic queries into dialect-specific SQL."""

from datetime import datetime
from typing import cast

from bi_contracts import (
    BiAgentError,
    CompiledQuery,
    DataType,
    DimensionDefinition,
    DimensionSelection,
    FilterExpr,
    FilterOperator,
    MetricAggregation,
    MetricDefinition,
    MetricFilterExpr,
    MetricType,
    MetricVersion,
    MetricVersionCitation,
    OrderDirection,
    QuerySpec,
    SemanticModelVersion,
    TimeGrain,
    UnsupportedCapabilityError,
)
from sqlglot import exp, parse_one
from sqlglot.errors import ParseError

from bi_semantic.catalog import SemanticCatalog


class SemanticCompiler:
    """Resolve versions, validate identifiers, and generate safe SQL ASTs."""

    def __init__(self, catalog: SemanticCatalog, dialect: str = "duckdb") -> None:
        self._catalog = catalog
        self._dialect = dialect

    def compile(self, spec: QuerySpec) -> CompiledQuery:
        if len(spec.model_ids) != 1:
            raise UnsupportedCapabilityError(
                "Current compiler accepts exactly one semantic model per query"
            )
        model_ref = spec.model_ids[0]
        model = self._catalog.get_model(model_ref.model_id, model_ref.version)
        dimensions: dict[str, DimensionDefinition] = {}
        for item in model.definition.dimensions:
            dimensions[item.name] = item
            dimensions[item.resource_id] = item

        selected_dimensions: list[tuple[DimensionSelection, exp.Expression]] = []
        for selection in spec.dimensions:
            dimension = dimensions.get(selection.name)
            if dimension is None:
                raise BiAgentError(
                    "dimension_not_found",
                    f"Dimension {selection.name} does not exist in "
                    f"{model.definition.model_id}",
                )
            expression = self._parse_trusted_expression(dimension.expression)
            if selection.grain is not None:
                if dimension.data_type not in {DataType.DATE, DataType.DATETIME}:
                    raise BiAgentError(
                        "time_grain_not_applicable",
                        f"Dimension {selection.name} is not a date or datetime",
                    )
                expression = self._date_trunc(expression, selection.grain)
            selected_dimensions.append((selection, expression))
        selected_dimension_expressions = {
            dimensions[selection.name].name: expression
            for selection, expression in selected_dimensions
        }

        metric_versions: list[MetricVersion] = []
        metric_expressions: list[exp.Expression] = []
        for metric_ref in spec.metrics:
            metric = self._catalog.get_metric(metric_ref.metric_id, metric_ref.version)
            if metric.definition.model_id != model.definition.model_id:
                raise BiAgentError(
                    "metric_model_mismatch",
                    f"Metric {metric.metric_id} does not belong to semantic model "
                    f"{model.definition.model_id}",
                )
            metric_versions.append(metric)
            selected_dimension_names = {
                dimensions[selection.name].name for selection in spec.dimensions
            }
            self._validate_composite_shapes(
                metric,
                selected_dimension_names,
                model,
            )
            metric_expressions.append(
                self._compile_metric(
                    metric,
                    dimensions=dimensions,
                    stack=set(),
                    default_time_dimension=model.definition.default_time_dimension,
                    selected_dimension_expressions=selected_dimension_expressions,
                )
            )

        for metric in metric_versions:
            for selection in spec.dimensions:
                selected_dimension = dimensions[selection.name]
                dimension_name = selected_dimension.name
                if (
                    metric.definition.supported_dimensions
                    and dimension_name not in metric.definition.supported_dimensions
                ) or dimension_name in metric.definition.excluded_dimensions:
                    raise BiAgentError(
                        "metric_dimension_incompatible",
                        f"Metric {metric.metric_id} cannot be grouped by "
                        f"dimension {dimension_name}",
                    )
            for filter_item in spec.filters:
                filter_dimension = dimensions[filter_item.field]
                filter_name = filter_dimension.name
                if (
                    metric.definition.supported_dimensions
                    and filter_name not in metric.definition.supported_dimensions
                ) or filter_name in metric.definition.excluded_dimensions:
                    raise BiAgentError(
                        "metric_dimension_incompatible",
                        f"Metric {metric.metric_id} cannot be filtered by "
                        f"dimension {filter_name}",
                    )

        select_expressions: list[exp.Expression] = []
        group_expressions: list[exp.Expression] = []
        output_names: set[str] = set()
        for selection, expression in selected_dimensions:
            select_expressions.append(
                expression.copy().as_(selection.output_name, quoted=False)
            )
            group_expressions.append(expression.copy())
            output_names.add(selection.output_name)
        for metric, expression in zip(
            metric_versions,
            metric_expressions,
            strict=True,
        ):
            select_expressions.append(
                expression.copy().as_(metric.metric_id, quoted=False)
            )
            output_names.add(metric.metric_id)

        table = exp.Table(
            this=exp.to_identifier(model.definition.table_name),
            alias=exp.TableAlias(this=exp.to_identifier("src")),
        )
        query = exp.select(*select_expressions).from_(table)

        predicates = [self._compile_filter(item, dimensions) for item in spec.filters]
        if spec.time_range is not None:
            predicates.append(
                self._compile_time_range(
                    spec.time_range,
                    model,
                    dimensions,
                )
            )
        if predicates:
            query = query.where(exp.and_(*predicates, copy=False))
        if group_expressions:
            query = query.group_by(*group_expressions)
        if spec.metric_filters:
            metric_by_id = {
                metric.metric_id: expression
                for metric, expression in zip(
                    metric_versions,
                    metric_expressions,
                    strict=True,
                )
            }
            having_predicates = [
                self._compile_metric_filter(item, metric_by_id)
                for item in spec.metric_filters
            ]
            query = query.having(exp.and_(*having_predicates, copy=False))
        if spec.order_by:
            for order in spec.order_by:
                if order.field not in output_names:
                    raise BiAgentError(
                        "order_field_not_found",
                        f"Order field {order.field} is not selected",
                    )
                query = query.order_by(
                    exp.Ordered(
                        this=exp.column(order.field),
                        desc=order.direction is OrderDirection.DESC,
                    )
                )
        # Fetch one extra row so the query service can report truncation.
        query = query.limit(spec.limit + 1)
        sql = query.sql(dialect=self._dialect)

        return CompiledQuery(
            dialect=self._dialect,
            sql=sql,
            applied_metric_versions=[
                MetricVersionCitation(
                    metric_id=metric.metric_id,
                    version=metric.version,
                    citation=metric.citation,
                )
                for metric in metric_versions
            ],
            warnings=[],
        )

    def _compile_metric(
        self,
        metric: MetricVersion,
        *,
        dimensions: dict[str, DimensionDefinition],
        stack: set[str],
        default_time_dimension: str,
        selected_dimension_expressions: dict[str, exp.Expression],
    ) -> exp.Expression:
        marker = f"{metric.metric_id}@{metric.version}"
        if marker in stack:
            raise BiAgentError(
                "metric_cycle_detected",
                f"Metric dependency cycle includes {marker}",
            )
        definition = metric.definition
        if definition.metric_type is MetricType.DERIVED:
            return self._compile_derived_metric(
                metric,
                dimensions=dimensions,
                stack=stack | {marker},
                default_time_dimension=default_time_dimension,
                selected_dimension_expressions=selected_dimension_expressions,
            )
        if definition.metric_type is MetricType.RATIO:
            return self._compile_ratio_metric(
                metric,
                dimensions=dimensions,
                stack=stack | {marker},
                default_time_dimension=default_time_dimension,
                selected_dimension_expressions=selected_dimension_expressions,
            )
        if definition.metric_type is MetricType.CUMULATIVE:
            return self._compile_cumulative_metric(
                metric,
                dimensions=dimensions,
                stack=stack | {marker},
                default_time_dimension=default_time_dimension,
                selected_dimension_expressions=selected_dimension_expressions,
            )
        if definition.metric_type is MetricType.CONVERSION:
            raise UnsupportedCapabilityError(
                "Conversion metrics require an event model with entity and event "
                "ordering support"
            )
        return self._compile_atomic_metric(definition, dimensions)

    def _compile_derived_metric(
        self,
        metric: MetricVersion,
        *,
        dimensions: dict[str, DimensionDefinition],
        stack: set[str],
        default_time_dimension: str,
        selected_dimension_expressions: dict[str, exp.Expression],
    ) -> exp.Expression:
        try:
            formula = metric.definition.expression
            if formula is None:
                raise BiAgentError(
                    "invalid_metric_formula",
                    f"Derived metric {metric.metric_id} has no formula",
                )
            expression = parse_one(
                formula,
                read=self._dialect,
            )
        except ParseError as exc:
            raise BiAgentError(
                "invalid_metric_formula",
                f"Metric {metric.metric_id} has an invalid formula",
            ) from exc
        if isinstance(expression, exp.Query):
            raise BiAgentError(
                "invalid_metric_formula",
                "Derived metric formulas must be scalar expressions",
            )
        if expression.find(exp.Query) is not None:
            raise BiAgentError(
                "invalid_metric_formula",
                "Derived metric formulas cannot contain subqueries",
            )

        base_expressions: dict[str, exp.Expression] = {}
        for reference in metric.definition.base_metrics:
            base = self._catalog.get_metric(reference.metric_id, reference.version)
            if base.definition.model_id != metric.definition.model_id:
                raise BiAgentError(
                    "metric_model_mismatch",
                    "Derived metric base metrics must use the same semantic model",
                )
            base_expressions[base.metric_id] = self._compile_metric(
                base,
                dimensions=dimensions,
                stack=stack,
                default_time_dimension=default_time_dimension,
                selected_dimension_expressions=selected_dimension_expressions,
            )

        unknown_references = {
            node.sql()
            for node in expression.find_all(exp.Column)
            if node.table or node.name not in base_expressions
        }
        if unknown_references:
            raise BiAgentError(
                "unknown_metric_reference",
                "Derived metric formulas may only reference declared base metrics: "
                + ", ".join(sorted(unknown_references)),
            )

        used: set[str] = set()

        def replace_reference(node: exp.Expression) -> exp.Expression:
            if isinstance(node, exp.Column) and not node.table:
                name = node.name
                if name in base_expressions:
                    used.add(name)
                    return exp.Paren(this=base_expressions[name].copy())
            return node

        compiled = cast(
            exp.Expression,
            expression.transform(replace_reference, copy=True),
        )
        if used != set(base_expressions):
            missing = sorted(set(base_expressions) - used)
            raise BiAgentError(
                "unused_base_metric",
                "Derived metric formula does not use declared base metrics: "
                + ", ".join(missing),
            )
        return compiled

    def _compile_ratio_metric(
        self,
        metric: MetricVersion,
        *,
        dimensions: dict[str, DimensionDefinition],
        stack: set[str],
        default_time_dimension: str,
        selected_dimension_expressions: dict[str, exp.Expression],
    ) -> exp.Expression:
        definition = metric.definition
        if definition.numerator is None or definition.denominator is None:
            raise BiAgentError(
                "invalid_ratio_metric",
                f"Ratio metric {metric.metric_id} is incomplete",
            )
        numerator = self._compile_metric_reference(
            definition.numerator.metric_id,
            definition.numerator.version,
            expected_model=metric.definition.model_id,
            dimensions=dimensions,
            stack=stack,
            default_time_dimension=default_time_dimension,
            selected_dimension_expressions=selected_dimension_expressions,
        )
        denominator = self._compile_metric_reference(
            definition.denominator.metric_id,
            definition.denominator.version,
            expected_model=metric.definition.model_id,
            dimensions=dimensions,
            stack=stack,
            default_time_dimension=default_time_dimension,
            selected_dimension_expressions=selected_dimension_expressions,
        )
        if definition.zero_denominator == "null":
            denominator = exp.Nullif(
                this=denominator,
                expression=exp.Literal.number(0),
            )
        return exp.Div(
            this=exp.Paren(this=numerator),
            expression=exp.Paren(this=denominator),
        )

    def _compile_cumulative_metric(
        self,
        metric: MetricVersion,
        *,
        dimensions: dict[str, DimensionDefinition],
        stack: set[str],
        default_time_dimension: str,
        selected_dimension_expressions: dict[str, exp.Expression],
    ) -> exp.Expression:
        definition = metric.definition
        if definition.base_metric is None:
            raise BiAgentError(
                "invalid_cumulative_metric",
                f"Cumulative metric {metric.metric_id} is incomplete",
            )
        base = self._compile_metric_reference(
            definition.base_metric.metric_id,
            definition.base_metric.version,
            expected_model=metric.definition.model_id,
            dimensions=dimensions,
            stack=stack,
            default_time_dimension=default_time_dimension,
            selected_dimension_expressions=selected_dimension_expressions,
        )
        time_dimension_name = (
            definition.cumulative_time_dimension
            or definition.time_dimension
            or default_time_dimension
        )
        time_dimension = dimensions.get(time_dimension_name)
        if time_dimension is None:
            raise BiAgentError(
                "cumulative_time_dimension_not_found",
                f"Unknown cumulative time dimension {time_dimension_name}",
            )
        order = exp.Order(
            expressions=[
                exp.Ordered(
                    this=selected_dimension_expressions.get(
                        time_dimension.name,
                        self._parse_trusted_expression(time_dimension.expression),
                    ).copy(),
                    desc=False,
                )
            ]
        )
        partitions = []
        for dimension_name in definition.cumulative_partition_dimensions:
            dimension = dimensions.get(dimension_name)
            if dimension is None:
                raise BiAgentError(
                    "cumulative_partition_dimension_not_found",
                    f"Unknown cumulative partition dimension {dimension_name}",
                )
            partitions.append(
                selected_dimension_expressions.get(
                    dimension.name,
                    self._parse_trusted_expression(dimension.expression),
                ).copy()
            )
        start = (
            "UNBOUNDED PRECEDING"
            if definition.cumulative_window is None
            else f"{definition.cumulative_window - 1} PRECEDING"
        )
        return exp.Window(
            this=base,
            partition_by=partitions,
            order=order,
            spec=exp.WindowSpec(
                kind="ROWS",
                start=start,
                end="CURRENT ROW",
            ),
        )

    def _compile_metric_reference(
        self,
        metric_id: str,
        version: int | None,
        *,
        expected_model: str,
        dimensions: dict[str, DimensionDefinition],
        stack: set[str],
        default_time_dimension: str,
        selected_dimension_expressions: dict[str, exp.Expression],
    ) -> exp.Expression:
        dependency = self._catalog.get_metric(metric_id, version)
        if dependency.definition.model_id != expected_model:
            raise BiAgentError(
                "metric_model_mismatch",
                f"Metric {metric_id} does not belong to semantic model "
                f"{expected_model}",
            )
        return self._compile_metric(
            dependency,
            dimensions=dimensions,
            stack=stack,
            default_time_dimension=default_time_dimension,
            selected_dimension_expressions=selected_dimension_expressions,
        )

    @staticmethod
    def _validate_composite_shapes(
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

    def _compile_atomic_metric(
        self,
        definition: MetricDefinition,
        dimensions: dict[str, DimensionDefinition],
    ) -> exp.Expression:
        if definition.aggregation is None:
            raise BiAgentError(
                "metric_aggregation_required",
                "Atomic metric is missing an aggregation",
            )
        if definition.expression is None:
            raise BiAgentError(
                "metric_expression_required",
                "Atomic metric is missing an expression",
            )
        raw = definition.expression.strip()
        if raw == "*" and definition.aggregation is MetricAggregation.COUNT:
            value: exp.Expression = exp.Literal.number(1)
        else:
            value = self._parse_trusted_expression(raw)
            if isinstance(value, exp.Query):
                raise BiAgentError(
                    "invalid_metric_expression",
                    "Metric expressions must be scalar SQL expressions",
                )
            if value.find(exp.Query) is not None:
                raise BiAgentError(
                    "invalid_metric_expression",
                    "Metric expressions cannot contain subqueries",
                )

        if definition.filters:
            local_filter = exp.and_(
                *(
                    self._compile_filter(item, dimensions)
                    for item in definition.filters
                ),
                copy=False,
            )
            value = exp.Case(
                ifs=[exp.If(this=local_filter, true=value)],
                default=exp.Null(),
            )

        aggregation = definition.aggregation
        if aggregation is MetricAggregation.SUM:
            return exp.Sum(this=value)
        if aggregation is MetricAggregation.AVG:
            return exp.Avg(this=value)
        if aggregation is MetricAggregation.MIN:
            return exp.Min(this=value)
        if aggregation is MetricAggregation.MAX:
            return exp.Max(this=value)
        if aggregation is MetricAggregation.COUNT:
            return exp.Count(this=value)
        if aggregation is MetricAggregation.COUNT_DISTINCT:
            return exp.Count(this=exp.Distinct(expressions=[value]))
        raise UnsupportedCapabilityError(
            f"Metric aggregation {aggregation.value} is not supported"
        )

    def _compile_time_range(
        self,
        time_range: object,
        model: SemanticModelVersion,
        dimensions: dict[str, DimensionDefinition],
    ) -> exp.Expression:
        # The call site passes a validated TimeRange; the local import avoids a
        # longer contract import list at module scope.
        from bi_contracts import TimeRange

        if not isinstance(time_range, TimeRange):
            raise BiAgentError("invalid_time_range", "Invalid time range")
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
        field = self._parse_trusted_expression(dimension.expression)
        return exp.and_(
            exp.GTE(
                this=field.copy(),
                expression=self._temporal_literal(
                    time_range.start, dimension.data_type
                ),
            ),
            exp.LT(
                this=field.copy(),
                expression=self._temporal_literal(time_range.end, dimension.data_type),
            ),
            copy=False,
        )

    def _compile_filter(
        self,
        item: FilterExpr,
        dimensions: dict[str, DimensionDefinition],
    ) -> exp.Expression:
        dimension = dimensions.get(item.field)
        if dimension is None:
            raise BiAgentError(
                "filter_dimension_not_found",
                f"Filter dimension {item.field} does not exist",
            )
        field = self._parse_trusted_expression(dimension.expression)
        operator = item.operator
        value = item.value

        if operator is FilterOperator.IS_NULL:
            return exp.Is(this=field, expression=exp.Null())
        if operator is FilterOperator.NOT_NULL:
            return exp.Not(this=exp.Is(this=field, expression=exp.Null()))
        if operator in {FilterOperator.IN, FilterOperator.NOT_IN}:
            if not isinstance(value, list) or not value:
                raise BiAgentError(
                    "invalid_filter_value",
                    f"Operator {operator.value} requires a non-empty list",
                )
            expression: exp.Expression = exp.In(
                this=field,
                expressions=[self._literal(element) for element in value],
            )
            if operator is FilterOperator.NOT_IN:
                expression = exp.Not(this=expression)
            return expression

        if operator is FilterOperator.CONTAINS:
            return exp.Like(
                this=field,
                expression=exp.Literal.string(f"%{self._string_value(value)}%"),
            )
        if operator is FilterOperator.STARTS_WITH:
            return exp.Like(
                this=field,
                expression=exp.Literal.string(f"{self._string_value(value)}%"),
            )
        if operator is FilterOperator.ENDS_WITH:
            return exp.Like(
                this=field,
                expression=exp.Literal.string(f"%{self._string_value(value)}"),
            )
        if operator is FilterOperator.EQ:
            return (
                exp.Is(this=field, expression=exp.Null())
                if value is None
                else exp.EQ(
                    this=field,
                    expression=self._literal(value),
                )
            )
        if operator is FilterOperator.NE:
            return (
                exp.Not(this=exp.Is(this=field, expression=exp.Null()))
                if value is None
                else exp.NEQ(
                    this=field,
                    expression=self._literal(value),
                )
            )
        comparison = {
            FilterOperator.GT: exp.GT,
            FilterOperator.GTE: exp.GTE,
            FilterOperator.LT: exp.LT,
            FilterOperator.LTE: exp.LTE,
        }.get(operator)
        if comparison is None:
            raise UnsupportedCapabilityError(
                f"Filter operator {operator.value} is not supported"
            )
        return comparison(this=field, expression=self._literal(value))

    @staticmethod
    def _compile_metric_filter(
        item: MetricFilterExpr,
        metrics: dict[str, exp.Expression],
    ) -> exp.Expression:
        expression = metrics.get(item.metric_id)
        if expression is None:
            raise BiAgentError(
                "metric_filter_unknown_metric",
                f"Metric filter references unselected metric {item.metric_id}",
            )
        value = exp.Literal.number(item.value)
        constructors = {
            FilterOperator.EQ: exp.EQ,
            FilterOperator.NE: exp.NEQ,
            FilterOperator.GT: exp.GT,
            FilterOperator.GTE: exp.GTE,
            FilterOperator.LT: exp.LT,
            FilterOperator.LTE: exp.LTE,
        }
        constructor = constructors.get(item.operator)
        if constructor is None:
            raise BiAgentError(
                "metric_filter_operator_unsupported",
                f"Operator {item.operator.value} is not valid for metric thresholds",
            )
        return constructor(this=expression.copy(), expression=value)

    def _parse_trusted_expression(self, expression: str) -> exp.Expression:
        try:
            parsed = parse_one(expression, read=self._dialect)
        except ParseError as exc:
            raise BiAgentError(
                "invalid_semantic_expression",
                f"Could not parse semantic expression: {expression}",
            ) from exc
        return parsed

    def _date_trunc(
        self,
        expression: exp.Expression,
        grain: TimeGrain,
    ) -> exp.Expression:
        return exp.DateTrunc(  # type: ignore[no-untyped-call]
            this=expression,
            unit=exp.Literal.string(grain.value),
        )

    def _temporal_literal(
        self,
        value: datetime,
        data_type: DataType,
    ) -> exp.Expression:
        sql_type = "DATE" if data_type is DataType.DATE else "TIMESTAMPTZ"
        return exp.Cast(
            this=exp.Literal.string(value.isoformat()),
            to=exp.DataType.build(sql_type),
        )

    def _literal(self, value: object) -> exp.Expression:
        if value is None:
            return exp.Null()
        if isinstance(value, bool):
            return exp.Boolean(this=value)
        if isinstance(value, (int, float)):
            return exp.Literal.number(value)
        if isinstance(value, str):
            return exp.Literal.string(value)
        raise BiAgentError(
            "invalid_filter_value",
            f"Unsupported filter value type: {type(value).__name__}",
        )

    def _string_value(self, value: object) -> str:
        if not isinstance(value, str):
            raise BiAgentError(
                "invalid_filter_value",
                "String filter operators require a string value",
            )
        return value

from pathlib import Path

from bi_contracts import (
    ChartEncoding,
    ChartSpec,
    ChartType,
    DimensionSelection,
    MetricRef,
    ModelRef,
    QuerySpec,
    ResultColumn,
    ResultSet,
    SaveViewRequest,
    TimeGrain,
)
from bi_visual import ChartBuilder, SavedViewService
from sqlalchemy import create_engine


def _query(*, grain: TimeGrain | None = None) -> QuerySpec:
    return QuerySpec(
        model_ids=[ModelRef(model_id="commerce")],
        metrics=[MetricRef(metric_id="net_revenue")],
        dimensions=[DimensionSelection(name="order_date", grain=grain)],
    )


def _result() -> ResultSet:
    return ResultSet(
        query_run_id="run-1",
        columns=[
            ResultColumn(name="order_date", data_type="DATE"),
            ResultColumn(name="net_revenue", data_type="DOUBLE"),
        ],
        rows=[{"order_date": "2026-12-14", "net_revenue": 345.0}],
        total_rows=1,
        execution_time_ms=2,
    )


def test_chart_builder_chooses_bar_and_line_from_query_shape() -> None:
    builder = ChartBuilder()
    bar = builder.build(
        _query(),
        _result(),
        metric_labels={"net_revenue": "净收入", "order_date": "日期"},
    )
    line = builder.build(
        _query(grain=TimeGrain.DAY),
        _result(),
        metric_labels={"net_revenue": "净收入", "order_date": "日期"},
    )

    assert bar.chart_type is ChartType.BAR
    assert bar.title == "净收入（按日期）"
    assert line.chart_type is ChartType.LINE
    assert line.encoding.x == "order_date"


def test_saved_view_persists_query_and_chart(tmp_path: Path) -> None:
    service = SavedViewService(create_engine(f"sqlite:///{tmp_path / 'control.db'}"))
    saved = service.save(
        SaveViewRequest(
            name="渠道净收入",
            query_spec=_query(),
            chart_spec=ChartSpec(
                chart_type=ChartType.BAR,
                title="渠道净收入",
                encoding=ChartEncoding(x="order_date", y=["net_revenue"]),
            ),
            query_run_id="run-1",
        ),
        owner="analyst",
    )

    loaded = service.get(saved.view_id)
    assert loaded.name == "渠道净收入"
    assert loaded.owner == "analyst"
    assert loaded.query_spec.metrics[0].metric_id == "net_revenue"
    assert service.list(owner="analyst")[0].view_id == saved.view_id

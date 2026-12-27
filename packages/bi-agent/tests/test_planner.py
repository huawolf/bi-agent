from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest
from bi_agent import DeterministicQuestionPlanner
from bi_contracts import BiAgentError, FilterOperator, OrderDirection, TimeGrain


def _planner() -> DeterministicQuestionPlanner:
    return DeterministicQuestionPlanner(clock=lambda: date(2026, 12, 25))


def test_planner_resolves_last_week_dimension_and_filter() -> None:
    spec = _planner().plan("只看线上，按渠道查看上周净收入")
    timezone = ZoneInfo("Asia/Shanghai")

    assert spec.metrics[0].metric_id == "net_revenue"
    assert spec.dimensions[0].name == "channel"
    assert spec.filters[0].operator is FilterOperator.EQ
    assert spec.filters[0].value == "线上"
    assert spec.time_range is not None
    assert spec.time_range.start == datetime(2026, 12, 14, tzinfo=timezone)
    assert spec.time_range.end == datetime(2026, 12, 21, tzinfo=timezone)
    assert spec.order_by[0].direction is OrderDirection.DESC


def test_planner_builds_daily_trend_query() -> None:
    spec = _planner().plan("最近7天每天净收入趋势")

    assert spec.dimensions[0].name == "order_date"
    assert spec.dimensions[0].grain is TimeGrain.DAY
    assert spec.order_by[0].direction is OrderDirection.ASC


def test_planner_supports_category_and_customer_segment_dimensions() -> None:
    category = _planner().plan("按品类查看上周净收入")
    segment = _planner().plan("只看金卡，按客户分层查看上周净收入")

    assert category.dimensions[0].name == "product_category"
    assert segment.dimensions[0].name == "customer_segment"
    assert segment.filters[0].field == "customer_segment"
    assert segment.filters[0].value == "金卡"


def test_planner_supports_o2o_metrics_and_fulfillment_dimensions() -> None:
    margin = _planner().plan("按城市查看上周毛利率")
    on_time = _planner().plan("只看暴雨天气，按履约状态查看准时率")

    assert margin.metrics[0].metric_id == "gross_margin_rate"
    assert margin.dimensions[0].name == "city"
    assert on_time.metrics[0].metric_id == "on_time_rate"
    assert on_time.dimensions[0].name == "fulfillment_status"
    assert on_time.filters == [
        spec
        for spec in on_time.filters
        if spec.field == "weather" and spec.value == "暴雨"
    ]


def test_planner_routes_metrics_to_marketing_logistics_and_supply_models() -> None:
    marketing = _planner().plan("按活动类型查看上周总GMV")
    logistics = _planner().plan("按城市查看上周骑手数")
    supply = _planner().plan("按品类查看上周库存周转天数")

    assert marketing.model_ids[0].model_id == "marketing"
    assert marketing.metrics[0].metric_id == "marketing_gmv"
    assert marketing.dimensions[0].name == "campaign_type"
    assert logistics.model_ids[0].model_id == "logistics"
    assert logistics.metrics[0].metric_id == "active_rider_count"
    assert logistics.dimensions[0].name == "city"
    assert supply.model_ids[0].model_id == "supply_chain"
    assert supply.metrics[0].metric_id == "inventory_turnover_days"
    assert supply.dimensions[0].name == "product_category"


def test_planner_does_not_treat_metric_names_as_dimensions() -> None:
    city_riders = _planner().plan("按城市查看上周骑手数")
    warehouse_count = _planner().plan("按城市查看上周前置仓数")
    category_count = _planner().plan("按商品品类查看上周库存周转天数")

    assert [item.name for item in city_riders.dimensions] == ["city"]
    assert [item.name for item in warehouse_count.dimensions] == ["city"]
    assert [item.name for item in category_count.dimensions] == ["product_category"]


def test_planner_rejects_unsupported_metric_question() -> None:
    with pytest.raises(BiAgentError) as error:
        _planner().plan("预测下季度利润")
    assert error.value.code == "question_not_understood"

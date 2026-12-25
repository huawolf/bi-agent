"""Deterministic question planner for the fixed commerce dataset."""

from collections.abc import Callable
from datetime import date, datetime, time, timedelta
from typing import Protocol
from zoneinfo import ZoneInfo

from bi_contracts import (
    BiAgentError,
    ComparisonRequest,
    DimensionSelection,
    FilterExpr,
    FilterOperator,
    MetricRef,
    ModelRef,
    OrderDirection,
    OrderTerm,
    QuerySpec,
    TimeGrain,
    TimeRange,
)

_METRIC_KEYWORDS = {
    "gross_margin_rate": ("毛利率", "gross margin rate"),
    "gross_profit": ("毛利额", "毛利", "gross profit"),
    "contribution_margin_rate": ("贡献毛利率",),
    "contribution_profit": ("贡献毛利",),
    "on_time_rate": ("准时履约率", "准时率", "准时送达率"),
    "late_rate": ("延迟履约率", "延迟率"),
    "cancellation_rate": ("订单取消率", "取消率"),
    "refund_rate": ("订单退款率", "退款率"),
    "discount_rate": ("综合优惠率", "优惠率"),
    "repeat_purchase_rate": ("复购订单率", "复购率"),
    "quality_complaint_rate": ("客诉率", "投诉率"),
    "average_delivery_minutes": ("平均履约时长", "配送时长"),
    "average_order_value": ("客单价", "平均客单"),
    "average_basket_items": ("笔均件数", "每单件数"),
    "orders_per_customer": ("人均订单数",),
    "paid_order_count": ("有效订单数", "成交订单"),
    "cancelled_order_count": ("取消订单数",),
    "on_time_order_count": ("准时订单数",),
    "repeat_order_count": ("复购订单数",),
    "new_customer_order_count": ("新客首单数",),
    "quality_complaint_count": ("客诉订单数",),
    "net_revenue": ("净收入", "净销售额", "net revenue"),
    "paid_revenue": ("实收金额", "实收", "paid revenue"),
    "refund_amount": ("退款金额", "退款", "refund"),
    "gmv": ("GMV", "下单金额", "成交总额"),
    "order_count": ("下单订单数", "订单数", "订单量", "order count"),
    "item_quantity": ("销售件数", "件数"),
    "promotion_amount": ("活动优惠金额", "活动优惠"),
    "coupon_amount": ("优惠券金额", "券金额"),
    "cost_amount": ("商品成本",),
    "average_rating": ("平均评分", "订单评分"),
}

_DIMENSION_KEYWORDS = {
    "channel": ("渠道", "线上", "门店"),
    "region": ("大区", "区域", "地区"),
    "city": ("城市",),
    "warehouse": ("仓库", "前置仓", "门店仓", "中心仓"),
    "fulfillment_type": ("履约仓", "履约类型"),
    "product_category": ("品类", "类目", "商品分类"),
    "subcategory": ("二级品类", "子类"),
    "sku_name": ("按商品", "SKU", "商品维度"),
    "customer_segment": ("客户分层", "客户类型", "会员等级", "用户分层"),
    "household_type": ("家庭结构", "家庭画像"),
    "acquisition_channel": ("获客渠道", "拉新渠道"),
    "campaign_type": ("活动类型", "营销活动"),
    "coupon_type": ("优惠券类型", "券类型"),
    "payment_method": ("支付方式", "付款方式"),
    "delivery_slot": ("配送时段", "时效产品"),
    "weather": ("按天气", "天气维度"),
    "fulfillment_status": ("履约状态", "配送状态"),
    "device_platform": ("设备平台", "终端"),
}

_REGION_VALUES = ("华东", "华北", "华南", "华中", "西南", "西北", "东北")
_CITY_VALUES = (
    "上海",
    "杭州",
    "苏州",
    "北京",
    "天津",
    "深圳",
    "广州",
    "武汉",
    "长沙",
    "成都",
    "重庆",
    "西安",
    "沈阳",
)
_CHANNEL_VALUES = ("线上", "门店", "分销", "第三方外卖")
_CATEGORY_VALUES = (
    "新鲜水果",
    "时令蔬菜",
    "肉禽蛋品",
    "海鲜水产",
    "乳品烘焙",
    "酒水饮料",
    "粮油调味",
    "日用百货",
)
_CUSTOMER_SEGMENT_VALUES = ("新客", "普通会员", "银卡", "金卡", "黑金")
_FULFILLMENT_STATUS_VALUES = ("准时", "延迟", "缺货", "取消")
_TIME_PHRASES = (
    "上周",
    "本周",
    "最近7天",
    "last week",
    "this week",
    "last 7 days",
)


class QuestionPlanner(Protocol):
    def plan(self, question: str) -> QuerySpec: ...

    def revise(self, question: str, base: QuerySpec) -> QuerySpec: ...

    def plan_comparison(self, question: str) -> ComparisonRequest: ...


class DeterministicQuestionPlanner:
    """Map supported Chinese and English business questions to structured specs."""

    def __init__(
        self,
        clock: Callable[[], date] | None = None,
        timezone: str = "Asia/Shanghai",
    ) -> None:
        self._clock = clock or self._today
        self._timezone = timezone

    def plan(self, question: str) -> QuerySpec:
        normalized = question.strip().lower()
        metric_id = self._find_metric(normalized)
        dimensions = self._find_dimensions(normalized)
        filters = self._find_filters(normalized)
        time_range = self._find_time_range(normalized)
        return QuerySpec(
            model_ids=[ModelRef(model_id="commerce")],
            metrics=[MetricRef(metric_id=metric_id)],
            dimensions=dimensions,
            filters=filters,
            time_range=time_range,
            order_by=[self._order_for(dimensions, metric_id)],
            limit=100,
        )

    def revise(self, question: str, base: QuerySpec) -> QuerySpec:
        """Apply a follow-up fragment to the active structured query."""
        normalized = question.strip().lower()
        metric_id = self._try_find_metric(normalized)
        dimensions = self._find_dimensions(normalized)
        filters = self._find_filters(normalized)
        time_range = self._find_time_range(normalized)

        metric_refs = (
            [MetricRef(metric_id=metric_id)] if metric_id is not None else base.metrics
        )
        new_dimensions = dimensions or base.dimensions
        new_filters = base.filters
        if filters:
            changed_fields = {item.field for item in filters}
            new_filters = [
                item for item in base.filters if item.field not in changed_fields
            ] + filters
        return base.model_copy(
            update={
                "metrics": metric_refs,
                "dimensions": new_dimensions,
                "filters": new_filters,
                "time_range": time_range or base.time_range,
                "order_by": [self._order_for(new_dimensions, metric_refs[0].metric_id)],
            }
        )

    def plan_comparison(self, question: str) -> ComparisonRequest:
        """Resolve a comparison or report question into current and baseline windows."""
        normalized = question.strip().lower()
        metric_id = self._find_metric(normalized)
        dimensions = self._find_dimensions(normalized)
        dimension = next(
            (item for item in dimensions if item.grain is None), None
        ) or DimensionSelection(name="channel")
        current_start, current_end = self._time_bounds(normalized)
        duration = current_end - current_start
        baseline_start = current_start - duration
        return ComparisonRequest(
            model_id="commerce",
            metric_id=metric_id,
            dimension=dimension,
            current_time_range=self._range(current_start, current_end),
            baseline_time_range=self._range(baseline_start, current_start),
            filters=self._find_filters(normalized),
        )

    @staticmethod
    def _today() -> date:
        return datetime.now(ZoneInfo("Asia/Shanghai")).date()

    def _find_metric(self, normalized: str) -> str:
        metric_id = self._try_find_metric(normalized)
        if metric_id is not None:
            return metric_id
        raise BiAgentError(
            "question_not_understood",
            "当前示例支持收入、毛利、订单、优惠、履约、复购和客诉等指标问题",
            status_code=422,
        )

    @staticmethod
    def _try_find_metric(normalized: str) -> str | None:
        for metric_id, keywords in _METRIC_KEYWORDS.items():
            if metric_id in normalized or any(
                keyword in normalized for keyword in keywords
            ):
                return metric_id
        return None

    def _find_dimensions(self, normalized: str) -> list[DimensionSelection]:
        dimensions: list[DimensionSelection] = []
        for field, keywords in _DIMENSION_KEYWORDS.items():
            if any(keyword in normalized for keyword in keywords):
                dimensions.append(DimensionSelection(name=field))
        if any(word in normalized for word in ("趋势", "每天", "按日期", "daily")):
            dimensions.append(
                DimensionSelection(name="order_date", grain=TimeGrain.DAY)
            )
        return dimensions

    @staticmethod
    def _find_filters(normalized: str) -> list[FilterExpr]:
        filters: list[FilterExpr] = []
        for value in _CHANNEL_VALUES:
            if value in normalized:
                filters.append(
                    FilterExpr(
                        field="channel",
                        operator=FilterOperator.EQ,
                        value=value,
                    )
                )
        for value in _REGION_VALUES:
            if value in normalized:
                filters.append(
                    FilterExpr(
                        field="region",
                        operator=FilterOperator.EQ,
                        value=value,
                    )
                )
        for city in _CITY_VALUES:
            if ("只看" in normalized or "城市" in normalized) and city in normalized:
                filters.append(
                    FilterExpr(
                        field="city",
                        operator=FilterOperator.EQ,
                        value=city,
                    )
                )
        for value in _CATEGORY_VALUES:
            if value in normalized:
                filters.append(
                    FilterExpr(
                        field="product_category",
                        operator=FilterOperator.EQ,
                        value=value,
                    )
                )
        for value in _CUSTOMER_SEGMENT_VALUES:
            if value in normalized:
                filters.append(
                    FilterExpr(
                        field="customer_segment",
                        operator=FilterOperator.EQ,
                        value=value,
                    )
                )
        for phrase, value in (
            ("只看准时", "on_time"),
            ("只看延迟", "late"),
            ("缺货订单", "shortage"),
            ("取消订单", "cancelled"),
        ):
            if phrase in normalized:
                filters.append(
                    FilterExpr(
                        field="fulfillment_status",
                        operator=FilterOperator.EQ,
                        value=value,
                    )
                )
        for value in ("暴雨", "寒潮", "高温", "小雨", "多云", "晴"):
            if value in normalized:
                filters.append(
                    FilterExpr(
                        field="weather",
                        operator=FilterOperator.EQ,
                        value=value,
                    )
                )
        for value in ("微信支付", "支付宝", "银联卡", "余额支付", "先用后付"):
            if value in normalized:
                filters.append(
                    FilterExpr(
                        field="payment_method",
                        operator=FilterOperator.EQ,
                        value=value,
                    )
                )
        for value in ("30分钟达", "60分钟达", "预约配送", "次日达", "到店自提"):
            if value in normalized:
                filters.append(
                    FilterExpr(
                        field="delivery_slot",
                        operator=FilterOperator.EQ,
                        value=value,
                    )
                )
        return filters

    def _find_time_range(self, normalized: str) -> TimeRange | None:
        if not any(phrase in normalized for phrase in _TIME_PHRASES):
            return None
        start_date, end_date = self._time_bounds(normalized)
        return self._range(start_date, end_date)

    def _time_bounds(self, normalized: str) -> tuple[date, date]:
        today = self._clock()
        if "上周" in normalized or "last week" in normalized:
            start_date = today - timedelta(days=today.weekday() + 7)
            end_date = start_date + timedelta(days=7)
        elif "本周" in normalized or "this week" in normalized:
            start_date = today - timedelta(days=today.weekday())
            end_date = start_date + timedelta(days=7)
        elif "最近7天" in normalized or "last 7 days" in normalized:
            start_date = today - timedelta(days=6)
            end_date = today + timedelta(days=1)
        else:
            start_date = today - timedelta(days=today.weekday() + 7)
            end_date = start_date + timedelta(days=7)
        return start_date, end_date

    def _range(self, start_date: date, end_date: date) -> TimeRange:
        timezone = ZoneInfo(self._timezone)
        return TimeRange(
            start=datetime.combine(start_date, time.min, tzinfo=timezone),
            end=datetime.combine(end_date, time.min, tzinfo=timezone),
            timezone=self._timezone,
        )

    @staticmethod
    def _order_for(
        dimensions: list[DimensionSelection],
        metric_id: str,
    ) -> OrderTerm:
        if dimensions and dimensions[0].grain is not None:
            return OrderTerm(
                field=dimensions[0].output_name,
                direction=OrderDirection.ASC,
            )
        return OrderTerm(field=metric_id, direction=OrderDirection.DESC)

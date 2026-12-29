"""Deterministic question planner for the fixed commerce dataset."""

from collections.abc import Callable
from datetime import date, datetime, time, timedelta
from typing import Protocol
from zoneinfo import ZoneInfo

from bi_contracts import (
    BiAgentError,
    ComparisonRequest,
    ConversationContext,
    DimensionSelection,
    FilterExpr,
    FilterOperator,
    MetricRef,
    ModelRef,
    OrderDirection,
    OrderTerm,
    Principal,
    QuerySpec,
    TimeGrain,
    TimeRange,
)

_METRIC_KEYWORDS = {
    "marketing_average_order_value": ("营销订单均价", "订单均价", "投放客单价"),
    "marketing_order_count": ("营销订单数",),
    "marketing_gmv": ("营销gmv", "营销 gmv", "投放gmv", "总gmv", "总 gmv"),
    "marketing_conversion_rate": ("访问转化率", "营销转化率"),
    "marketing_roi": ("营销roi", "投放roi", "营销投放roi"),
    "customer_acquisition_cost": ("获客成本", "拉新成本"),
    "cost_per_click": ("单次点击成本",),
    "click_through_rate": ("页面点击率", "点击率"),
    "pages_per_session": ("人均浏览页数",),
    "new_visitor_rate": ("新用户占比",),
    "visitor_count": ("用户数", "访客数", "访问用户数"),
    "new_visitor_count": ("新用户数", "新访客数"),
    "session_count": ("访问次数", "会话数"),
    "page_view_count": ("浏览数", "浏览量", "pv"),
    "click_count": ("点击数",),
    "registration_count": ("注册数", "注册用户数"),
    "ad_spend": ("投放费用", "广告费用"),
    "marketing_coupon_amount": ("营销优惠金额",),
    "logistics_on_time_rate": ("履约准时率", "配送准时率"),
    "logistics_late_rate": ("履约延迟率", "配送延迟率"),
    "active_warehouse_count": ("前置仓数", "履约仓数", "活跃仓数"),
    "active_rider_count": ("骑手数", "活跃骑手数"),
    "delivery_count": ("配送单量", "履约单量"),
    "delivered_count": ("完成配送单量",),
    "on_time_delivery_count": ("准时配送单量",),
    "late_delivery_count": ("延迟配送单量",),
    "failed_delivery_count": ("履约异常单量",),
    "average_fulfillment_minutes": ("平均履约时间", "履约时间", "履约时长"),
    "average_pick_minutes": ("平均拣货时间",),
    "average_dispatch_wait_minutes": ("平均待配送时间",),
    "average_travel_minutes": ("平均配送时间",),
    "delivery_cost_per_order": ("单均履约成本",),
    "delivery_cost": ("配送履约成本", "履约成本"),
    "deliveries_per_rider": ("骑手人均单量",),
    "average_delivery_distance": ("平均配送距离",),
    "average_package_weight": ("平均包裹重量",),
    "gross_markup_rate": ("商品加价率", "加价率", "进销差率"),
    "average_purchase_price": ("平均进价", "进价"),
    "average_sale_price": ("平均售价", "售价"),
    "active_sku_count": ("在架商品数", "商品数", "sku数"),
    "active_supplier_count": ("供应商数",),
    "received_quantity": ("采购到货件数", "到货件数"),
    "sold_quantity": ("供应链出库件数",),
    "inventory_quantity": ("库存件数",),
    "inventory_value": ("库存金额",),
    "purchase_amount": ("采购金额",),
    "waste_rate": ("库存损耗率", "损耗率"),
    "waste_quantity": ("损耗件数",),
    "stockout_rate": ("缺货快照率", "缺货率"),
    "stockout_minutes": ("缺货分钟数",),
    "average_lead_time_days": ("平均补货周期", "补货周期"),
    "temperature_breach_count": ("温控异常次数",),
    "inventory_turnover_days": ("库存周转天数", "周转天数"),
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
    "gmv": ("gmv", "下单金额", "成交总额"),
    "order_count": ("下单订单数", "订单数", "订单量", "order count"),
    "item_quantity": ("销售件数", "件数"),
    "promotion_amount": ("活动优惠金额", "活动优惠"),
    "coupon_amount": ("优惠券金额", "券金额"),
    "cost_amount": ("商品成本",),
    "average_rating": ("平均评分", "订单评分"),
}

_MARKETING_METRICS = {
    "visitor_count",
    "new_visitor_count",
    "new_visitor_rate",
    "session_count",
    "page_view_count",
    "pages_per_session",
    "click_count",
    "click_through_rate",
    "registration_count",
    "marketing_order_count",
    "marketing_gmv",
    "marketing_average_order_value",
    "marketing_conversion_rate",
    "ad_spend",
    "cost_per_click",
    "customer_acquisition_cost",
    "marketing_roi",
    "marketing_coupon_amount",
}
_LOGISTICS_METRICS = {
    "active_warehouse_count",
    "active_rider_count",
    "delivery_count",
    "delivered_count",
    "on_time_delivery_count",
    "late_delivery_count",
    "failed_delivery_count",
    "logistics_on_time_rate",
    "logistics_late_rate",
    "average_fulfillment_minutes",
    "average_pick_minutes",
    "average_dispatch_wait_minutes",
    "average_travel_minutes",
    "delivery_cost",
    "delivery_cost_per_order",
    "deliveries_per_rider",
    "average_delivery_distance",
    "average_package_weight",
}
_SUPPLY_CHAIN_METRICS = {
    "active_sku_count",
    "active_supplier_count",
    "received_quantity",
    "sold_quantity",
    "inventory_quantity",
    "inventory_value",
    "purchase_amount",
    "average_purchase_price",
    "average_sale_price",
    "gross_markup_rate",
    "waste_quantity",
    "waste_rate",
    "stockout_minutes",
    "supply_snapshot_count",
    "stockout_snapshot_count",
    "stockout_rate",
    "average_lead_time_days",
    "temperature_breach_count",
    "inventory_turnover_days",
}

_DIMENSION_KEYWORDS = {
    "channel": ("渠道", "线上", "门店"),
    "region": ("大区", "区域", "地区"),
    "city": ("城市",),
    "warehouse": ("仓库", "前置仓", "门店仓", "中心仓"),
    "rider": ("骑手", "配送员"),
    "rider_type": ("骑手类型", "用工类型"),
    "vehicle_type": ("交通工具", "配送工具"),
    "shift_name": ("班次",),
    "is_peak_hour": ("高峰时段",),
    "fulfillment_type": ("履约仓", "履约类型"),
    "placement": ("资源位",),
    "audience_type": ("投放人群", "人群包"),
    "product_category": ("商品品类", "商品分类", "品类", "类目"),
    "subcategory": ("二级品类", "子类"),
    "sku_name": ("按商品", "sku", "商品维度"),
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
    "supplier_name": ("供应商",),
    "supplier_id": ("供应商编码",),
    "sourcing_type": ("采购模式", "采购方式"),
}

_REGION_VALUES = ("华东", "华北", "华南", "华中", "西南", "西北", "东北")
_CITY_VALUES = (
    "上海",
    "杭州",
    "苏州",
    "南京",
    "无锡",
    "北京",
    "天津",
    "石家庄",
    "深圳",
    "广州",
    "佛山",
    "武汉",
    "长沙",
    "郑州",
    "成都",
    "重庆",
    "昆明",
    "西安",
    "兰州",
    "沈阳",
    "大连",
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
    "熟食凉菜",
    "日用百货",
    "母婴宠物",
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
    def plan(
        self,
        question: str,
        *,
        principal: Principal | None = None,
        conversation_context: ConversationContext | None = None,
    ) -> QuerySpec: ...

    def plan_turn(
        self,
        question: str,
        *,
        principal: Principal | None = None,
        conversation_context: ConversationContext | None = None,
    ) -> QuerySpec: ...

    def revise(
        self,
        question: str,
        base: QuerySpec,
        *,
        principal: Principal | None = None,
        conversation_context: ConversationContext | None = None,
    ) -> QuerySpec: ...

    def plan_comparison(
        self,
        question: str,
        *,
        principal: Principal | None = None,
        conversation_context: ConversationContext | None = None,
    ) -> ComparisonRequest: ...


class DeterministicQuestionPlanner:
    """Map supported Chinese and English business questions to structured specs."""

    def __init__(
        self,
        clock: Callable[[], date] | None = None,
        timezone: str = "Asia/Shanghai",
    ) -> None:
        self._clock = clock or self._today
        self._timezone = timezone

    def plan(
        self,
        question: str,
        *,
        principal: Principal | None = None,
        conversation_context: ConversationContext | None = None,
    ) -> QuerySpec:
        del principal, conversation_context
        normalized = question.strip().lower()
        metric_id = self._find_metric(normalized)
        model_id = self._model_for_metric(metric_id)
        dimensions = self._find_dimensions(normalized, model_id)
        filters = self._find_filters(normalized)
        time_range = self._find_time_range(normalized)
        return QuerySpec(
            model_ids=[ModelRef(model_id=model_id)],
            metrics=[MetricRef(metric_id=metric_id)],
            dimensions=dimensions,
            filters=filters,
            time_range=time_range,
            order_by=[self._order_for(dimensions, metric_id)],
            limit=100,
        )

    def plan_turn(
        self,
        question: str,
        *,
        principal: Principal | None = None,
        conversation_context: ConversationContext | None = None,
    ) -> QuerySpec:
        """Plan a deterministic turn without depending on chat-layer heuristics."""
        if (
            conversation_context is not None
            and conversation_context.active_query_spec is not None
            and self._try_find_metric(question.strip().lower()) is None
        ):
            return self.revise(
                question,
                conversation_context.active_query_spec,
                principal=principal,
                conversation_context=conversation_context,
            )
        return self.plan(
            question,
            principal=principal,
            conversation_context=conversation_context,
        )

    def revise(
        self,
        question: str,
        base: QuerySpec,
        *,
        principal: Principal | None = None,
        conversation_context: ConversationContext | None = None,
    ) -> QuerySpec:
        """Apply a follow-up fragment to the active structured query."""
        del principal, conversation_context
        normalized = question.strip().lower()
        metric_id = self._try_find_metric(normalized)
        metric_refs = (
            [MetricRef(metric_id=metric_id)] if metric_id is not None else base.metrics
        )
        model_id = self._model_for_metric(metric_refs[0].metric_id)
        dimensions = self._find_dimensions(normalized, model_id)
        filters = self._find_filters(normalized)
        time_range = self._find_time_range(normalized)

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
                "model_ids": [ModelRef(model_id=model_id)],
                "dimensions": new_dimensions,
                "filters": new_filters,
                "time_range": time_range or base.time_range,
                "order_by": [self._order_for(new_dimensions, metric_refs[0].metric_id)],
            }
        )

    def plan_comparison(
        self,
        question: str,
        *,
        principal: Principal | None = None,
        conversation_context: ConversationContext | None = None,
    ) -> ComparisonRequest:
        """Resolve a comparison or report question into current and baseline windows."""
        del principal, conversation_context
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
    def _model_for_metric(metric_id: str) -> str:
        if metric_id in _MARKETING_METRICS:
            return "marketing"
        if metric_id in _LOGISTICS_METRICS:
            return "logistics"
        if metric_id in _SUPPLY_CHAIN_METRICS:
            return "supply_chain"
        return "commerce"

    @staticmethod
    def _try_find_metric(normalized: str) -> str | None:
        for metric_id, keywords in _METRIC_KEYWORDS.items():
            if metric_id in normalized or any(
                keyword in normalized for keyword in keywords
            ):
                return metric_id
        return None

    def _find_dimensions(
        self,
        normalized: str,
        model_id: str = "commerce",
    ) -> list[DimensionSelection]:
        dimension_text = normalized
        for keywords in _METRIC_KEYWORDS.values():
            for keyword in keywords:
                dimension_text = dimension_text.replace(keyword, " ")

        candidates: list[tuple[int, int, int, str]] = []
        for field, keywords in _DIMENSION_KEYWORDS.items():
            for keyword in keywords:
                start = dimension_text.find(keyword)
                while start >= 0:
                    candidates.append(
                        (start, start + len(keyword), len(keyword), field)
                    )
                    start = dimension_text.find(keyword, start + 1)

        selected: set[str] = set()
        occupied: set[int] = set()
        for start, end, _length, field in sorted(
            candidates,
            key=lambda item: (-item[2], item[0]),
        ):
            if field in selected or any(
                index in occupied for index in range(start, end)
            ):
                continue
            selected.add(field)
            occupied.update(range(start, end))

        dimensions: list[DimensionSelection] = []
        for field in _DIMENSION_KEYWORDS:
            if field in selected:
                dimensions.append(
                    DimensionSelection(name=self._model_dimension(model_id, field))
                )
        if any(word in normalized for word in ("趋势", "每天", "按日期", "daily")):
            dimensions.append(
                DimensionSelection(
                    name=self._model_dimension(model_id, "order_date"),
                    grain=TimeGrain.DAY,
                )
            )
        return dimensions

    @staticmethod
    def _model_dimension(model_id: str, dimension: str) -> str:
        if dimension != "order_date":
            return dimension
        if model_id == "marketing":
            return "stat_date"
        if model_id == "supply_chain":
            return "snapshot_date"
        return "order_date"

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

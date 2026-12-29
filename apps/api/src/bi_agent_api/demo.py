"""Synthetic O2O fresh-retail dataset for realistic BI validation."""

import csv
import tempfile
from collections.abc import Sequence
from datetime import date, datetime, time, timedelta
from functools import lru_cache
from pathlib import Path
from random import Random
from typing import Any, TypedDict, cast
from zoneinfo import ZoneInfo

import duckdb
from bi_contracts import (
    DataType,
    DimensionDefinition,
    DimensionValueDefinition,
    FilterExpr,
    FilterOperator,
    MetricAggregation,
    MetricCreateRequest,
    MetricDefinition,
    MetricDraftUpdate,
    MetricPublishRequest,
    MetricRef,
    MetricType,
    NotFoundError,
    SemanticModelDefinition,
)
from bi_semantic import SemanticCatalog

DEMO_COLUMN_NAMES = (
    "order_id",
    "order_item_id",
    "order_date",
    "promised_date",
    "delivery_date",
    "region",
    "city",
    "warehouse_id",
    "warehouse_name",
    "fulfillment_type",
    "channel",
    "device_platform",
    "customer_id",
    "customer_segment",
    "household_type",
    "acquisition_channel",
    "order_status",
    "payment_status",
    "fulfillment_status",
    "delivery_slot",
    "promised_minutes",
    "delivery_minutes",
    "weather",
    "is_weekend",
    "is_holiday",
    "campaign_type",
    "coupon_type",
    "payment_method",
    "product_category",
    "subcategory",
    "sku_id",
    "sku_name",
    "quantity",
    "gross_item_amount_cents",
    "promotion_amount_cents",
    "coupon_amount_cents",
    "delivery_fee_cents",
    "packaging_cost_cents",
    "paid_amount_cents",
    "refund_amount_cents",
    "cost_amount_cents",
    "fulfillment_cost_cents",
    "gross_weight_kg",
    "customer_order_sequence",
    "quality_complaint_flag",
    "rating",
)

_COLUMN_TYPES = {
    "order_id": "VARCHAR",
    "order_item_id": "VARCHAR",
    "order_date": "TIMESTAMPTZ",
    "promised_date": "TIMESTAMPTZ",
    "delivery_date": "TIMESTAMPTZ",
    "region": "VARCHAR",
    "city": "VARCHAR",
    "warehouse_id": "VARCHAR",
    "warehouse_name": "VARCHAR",
    "fulfillment_type": "VARCHAR",
    "channel": "VARCHAR",
    "device_platform": "VARCHAR",
    "customer_id": "VARCHAR",
    "customer_segment": "VARCHAR",
    "household_type": "VARCHAR",
    "acquisition_channel": "VARCHAR",
    "order_status": "VARCHAR",
    "payment_status": "VARCHAR",
    "fulfillment_status": "VARCHAR",
    "delivery_slot": "VARCHAR",
    "promised_minutes": "INTEGER",
    "delivery_minutes": "INTEGER",
    "weather": "VARCHAR",
    "is_weekend": "BOOLEAN",
    "is_holiday": "BOOLEAN",
    "campaign_type": "VARCHAR",
    "coupon_type": "VARCHAR",
    "payment_method": "VARCHAR",
    "product_category": "VARCHAR",
    "subcategory": "VARCHAR",
    "sku_id": "VARCHAR",
    "sku_name": "VARCHAR",
    "quantity": "INTEGER",
    "gross_item_amount_cents": "DOUBLE",
    "promotion_amount_cents": "DOUBLE",
    "coupon_amount_cents": "DOUBLE",
    "delivery_fee_cents": "DOUBLE",
    "packaging_cost_cents": "DOUBLE",
    "paid_amount_cents": "DOUBLE",
    "refund_amount_cents": "DOUBLE",
    "cost_amount_cents": "DOUBLE",
    "fulfillment_cost_cents": "DOUBLE",
    "gross_weight_kg": "DOUBLE",
    "customer_order_sequence": "INTEGER",
    "quality_complaint_flag": "INTEGER",
    "rating": "DOUBLE",
}

MARKETING_COLUMN_NAMES = (
    "marketing_record_id",
    "stat_date",
    "region",
    "city",
    "channel",
    "campaign_type",
    "device_platform",
    "placement",
    "audience_type",
    "weather",
    "is_weekend",
    "is_holiday",
    "visitor_count",
    "new_visitor_count",
    "session_count",
    "page_view_count",
    "click_count",
    "registration_count",
    "order_count",
    "gmv_amount_cents",
    "ad_spend_cents",
    "coupon_amount_cents",
)
_MARKETING_COLUMN_TYPES = {
    "marketing_record_id": "VARCHAR",
    "stat_date": "DATE",
    "region": "VARCHAR",
    "city": "VARCHAR",
    "channel": "VARCHAR",
    "campaign_type": "VARCHAR",
    "device_platform": "VARCHAR",
    "placement": "VARCHAR",
    "audience_type": "VARCHAR",
    "weather": "VARCHAR",
    "is_weekend": "BOOLEAN",
    "is_holiday": "BOOLEAN",
    "visitor_count": "INTEGER",
    "new_visitor_count": "INTEGER",
    "session_count": "INTEGER",
    "page_view_count": "INTEGER",
    "click_count": "INTEGER",
    "registration_count": "INTEGER",
    "order_count": "INTEGER",
    "gmv_amount_cents": "DOUBLE",
    "ad_spend_cents": "DOUBLE",
    "coupon_amount_cents": "DOUBLE",
}

DELIVERY_COLUMN_NAMES = (
    "delivery_id",
    "order_id",
    "order_date",
    "promised_date",
    "delivery_date",
    "region",
    "city",
    "warehouse_id",
    "warehouse_name",
    "fulfillment_type",
    "channel",
    "rider_id",
    "rider_type",
    "vehicle_type",
    "shift_name",
    "weather",
    "is_peak_hour",
    "is_weekend",
    "is_holiday",
    "promised_minutes",
    "pick_minutes",
    "pack_minutes",
    "dispatch_wait_minutes",
    "travel_minutes",
    "total_minutes",
    "delay_minutes",
    "distance_km",
    "order_value_cents",
    "item_count",
    "package_weight_kg",
    "delivery_cost_cents",
    "delivery_status",
    "on_time_flag",
    "late_flag",
    "failed_flag",
)
_DELIVERY_COLUMN_TYPES = {
    "delivery_id": "VARCHAR",
    "order_id": "VARCHAR",
    "order_date": "TIMESTAMPTZ",
    "promised_date": "TIMESTAMPTZ",
    "delivery_date": "TIMESTAMPTZ",
    "region": "VARCHAR",
    "city": "VARCHAR",
    "warehouse_id": "VARCHAR",
    "warehouse_name": "VARCHAR",
    "fulfillment_type": "VARCHAR",
    "channel": "VARCHAR",
    "rider_id": "VARCHAR",
    "rider_type": "VARCHAR",
    "vehicle_type": "VARCHAR",
    "shift_name": "VARCHAR",
    "weather": "VARCHAR",
    "is_peak_hour": "BOOLEAN",
    "is_weekend": "BOOLEAN",
    "is_holiday": "BOOLEAN",
    "promised_minutes": "INTEGER",
    "pick_minutes": "INTEGER",
    "pack_minutes": "INTEGER",
    "dispatch_wait_minutes": "INTEGER",
    "travel_minutes": "INTEGER",
    "total_minutes": "INTEGER",
    "delay_minutes": "INTEGER",
    "distance_km": "DOUBLE",
    "order_value_cents": "DOUBLE",
    "item_count": "INTEGER",
    "package_weight_kg": "DOUBLE",
    "delivery_cost_cents": "DOUBLE",
    "delivery_status": "VARCHAR",
    "on_time_flag": "INTEGER",
    "late_flag": "INTEGER",
    "failed_flag": "INTEGER",
}

SUPPLY_COLUMN_NAMES = (
    "supply_snapshot_id",
    "snapshot_date",
    "period_start",
    "period_end",
    "warehouse_id",
    "warehouse_name",
    "region",
    "city",
    "sku_id",
    "sku_name",
    "product_category",
    "subcategory",
    "supplier_id",
    "supplier_name",
    "sourcing_type",
    "purchase_price_cents",
    "sale_price_cents",
    "received_quantity",
    "sold_quantity",
    "on_hand_quantity",
    "waste_quantity",
    "inventory_value_cents",
    "purchase_amount_cents",
    "stockout_minutes",
    "shelf_life_days",
    "temperature_breach_count",
    "lead_time_days",
    "unit_weight_kg",
)
_SUPPLY_COLUMN_TYPES = {
    "supply_snapshot_id": "VARCHAR",
    "snapshot_date": "DATE",
    "period_start": "DATE",
    "period_end": "DATE",
    "warehouse_id": "VARCHAR",
    "warehouse_name": "VARCHAR",
    "region": "VARCHAR",
    "city": "VARCHAR",
    "sku_id": "VARCHAR",
    "sku_name": "VARCHAR",
    "product_category": "VARCHAR",
    "subcategory": "VARCHAR",
    "supplier_id": "VARCHAR",
    "supplier_name": "VARCHAR",
    "sourcing_type": "VARCHAR",
    "purchase_price_cents": "INTEGER",
    "sale_price_cents": "INTEGER",
    "received_quantity": "INTEGER",
    "sold_quantity": "INTEGER",
    "on_hand_quantity": "INTEGER",
    "waste_quantity": "INTEGER",
    "inventory_value_cents": "DOUBLE",
    "purchase_amount_cents": "DOUBLE",
    "stockout_minutes": "INTEGER",
    "shelf_life_days": "INTEGER",
    "temperature_breach_count": "INTEGER",
    "lead_time_days": "INTEGER",
    "unit_weight_kg": "DOUBLE",
}

_START_DATE = date(2026, 1, 1)
_END_DATE = date(2026, 12, 27)
_SUPPLY_SNAPSHOT_END_DATE = date(2026, 12, 20)
_TIMEZONE = ZoneInfo("Asia/Shanghai")
_HOLIDAYS = {
    date(2026, 1, 1),
    date(2026, 1, 2),
    date(2026, 1, 3),
    date(2026, 2, 14),
    date(2026, 2, 15),
    date(2026, 2, 16),
    date(2026, 2, 17),
    date(2026, 5, 1),
    date(2026, 5, 2),
    date(2026, 5, 3),
    date(2026, 6, 18),
    date(2026, 10, 1),
    date(2026, 10, 2),
    date(2026, 10, 3),
    date(2026, 11, 11),
    date(2026, 12, 12),
    date(2026, 12, 24),
}
_CHANNEL_WEIGHTS = (("线上", 46), ("门店", 20), ("分销", 18), ("第三方外卖", 16))
_CITY_SPECS = (
    ("华东", "上海", ("上海青浦前置仓", "上海浦东前置仓", "上海徐汇门店仓")),
    ("华东", "杭州", ("杭州滨江前置仓", "杭州西湖门店仓", "杭州钱塘中心仓")),
    ("华东", "苏州", ("苏州工业园前置仓", "苏州姑苏门店仓", "苏州园区中心仓")),
    ("华东", "南京", ("南京建邺前置仓", "南京鼓楼门店仓", "南京江宁中心仓")),
    ("华东", "无锡", ("无锡滨湖前置仓", "无锡梁溪门店仓", "无锡新吴中心仓")),
    ("华北", "北京", ("北京通州前置仓", "北京朝阳前置仓", "北京海淀门店仓")),
    ("华北", "天津", ("天津南开前置仓", "天津和平门店仓", "天津滨海中心仓")),
    ("华北", "石家庄", ("石家庄裕华前置仓", "石家庄桥西门店仓", "石家庄正定中心仓")),
    ("华南", "深圳", ("深圳南山前置仓", "深圳福田门店仓", "深圳龙华中心仓")),
    ("华南", "广州", ("广州天河前置仓", "广州越秀门店仓", "广州番禺中心仓")),
    ("华南", "佛山", ("佛山禅城前置仓", "佛山南海门店仓", "佛山顺德中心仓")),
    ("华中", "武汉", ("武汉光谷前置仓", "武汉汉口门店仓", "武汉武昌中心仓")),
    ("华中", "长沙", ("长沙岳麓前置仓", "长沙开福门店仓", "长沙雨花中心仓")),
    ("华中", "郑州", ("郑州金水前置仓", "郑州二七门店仓", "郑州航空港中心仓")),
    ("西南", "成都", ("成都高新前置仓", "成都锦江门店仓", "成都武侯中心仓")),
    ("西南", "重庆", ("重庆渝北前置仓", "重庆江北门店仓", "重庆九龙坡中心仓")),
    ("西南", "昆明", ("昆明五华前置仓", "昆明盘龙门店仓", "昆明呈贡中心仓")),
    ("西北", "西安", ("西安雁塔前置仓", "西安未央门店仓", "西安高新区中心仓")),
    ("西北", "兰州", ("兰州城关前置仓", "兰州七里河门店仓", "兰州新区中心仓")),
    ("东北", "沈阳", ("沈阳和平前置仓", "沈阳铁西门店仓", "沈阳浑南中心仓")),
    ("东北", "大连", ("大连中山前置仓", "大连沙河口门店仓", "大连甘井子中心仓")),
)
_WAREHOUSES = tuple(
    (
        region,
        city,
        f"WH-{city_index * 10 + warehouse_index:03d}",
        warehouse_name,
    )
    for city_index, (region, city, warehouses) in enumerate(_CITY_SPECS, start=1)
    for warehouse_index, warehouse_name in enumerate(warehouses, start=1)
)
_WAREHOUSES_BY_CITY: dict[str, tuple[tuple[Any, ...], ...]] = {}
for warehouse in _WAREHOUSES:
    _WAREHOUSES_BY_CITY.setdefault(str(warehouse[1]), ())
    _WAREHOUSES_BY_CITY[str(warehouse[1])] = (
        *_WAREHOUSES_BY_CITY[str(warehouse[1])],
        warehouse,
    )

_DEVICE_PLATFORMS = (("iOS", 34), ("Android", 38), ("微信小程序", 22), ("H5", 6))
_SEGMENTS = ("新客", "普通会员", "银卡", "金卡", "黑金")
_HOUSEHOLDS = ("单身独居", "二人家庭", "三口之家", "多代家庭")
_ACQUISITIONS = (
    "广告投放",
    "自然搜索",
    "老客推荐",
    "私域社群",
    "地推活动",
    "第三方平台",
)
_WEATHER = ("晴", "多云", "小雨", "暴雨", "高温", "寒潮")
_CAMPAIGNS = ("无活动", "满减活动", "限时秒杀", "会员日", "周末特惠", "节日礼盒")
_COUPONS = ("无券", "满减券", "品类券", "免运券", "会员折扣")
_PAYMENTS = ("微信支付", "支付宝", "银联卡", "余额支付", "先用后付")
_SLOTS = (
    ("30分钟达", 30),
    ("60分钟达", 60),
    ("预约配送", 120),
    ("次日达", 1440),
    ("到店自提", 120),
)
_PLACEMENTS = ("首页焦点图", "频道推荐位", "搜索广告", "信息流", "私域推送", "短信召回")
_AUDIENCES = ("泛人群", "新客人群", "生鲜偏好", "高价值会员", "沉睡客户", "家庭采购")
_RIDER_TYPES = ("自有骑手", "众包骑手")
_VEHICLES = ("电动车", "摩托车", "小型汽车", "步行配送")
_SHIFTS = ("早班", "午高峰", "晚高峰", "夜班")
_SOURCING_TYPES = ("产地直采", "区域供应商", "中心仓调拨", "品牌直供")

_CATEGORY_SPECS = (
    ("新鲜水果", ("国产水果", "进口水果", "果切果盘", "冷冻水果"), 2400, 0.66, 0.8),
    ("时令蔬菜", ("叶菜豆类", "根茎菌菇", "净菜预制", "有机蔬菜"), 1100, 0.62, 0.5),
    ("肉禽蛋品", ("猪肉牛肉", "禽类蛋品", "火锅肉卷", "预制肉品"), 3900, 0.74, 0.7),
    ("海鲜水产", ("鲜活鱼虾", "冷冻海产", "刺身即食", "水产半成品"), 6200, 0.76, 0.6),
    ("乳品烘焙", ("低温乳品", "常温乳品", "面包烘焙", "早餐轻食"), 2300, 0.70, 0.9),
    ("酒水饮料", ("饮用水", "果汁茶饮", "啤酒低度酒", "功能饮料"), 1800, 0.68, 1.2),
    ("粮油调味", ("米面粮油", "厨房调味", "方便速食", "南北干货"), 2700, 0.72, 1.0),
    ("熟食凉菜", ("卤味熟食", "轻食沙拉", "凉菜小食", "即热餐食"), 3200, 0.71, 0.6),
    ("日用百货", ("清洁用品", "纸品湿巾", "厨房用品", "收纳用品"), 2100, 0.65, 0.6),
    ("母婴宠物", ("婴儿食品", "纸尿裤", "宠物主粮", "宠物零食"), 3500, 0.72, 0.8),
)
_VARIANTS = (("尝鲜装", 0.72), ("家庭装", 1.0), ("囤货装", 1.38))


def _sku_catalog() -> tuple[tuple[str, str, str, str, int, float, float], ...]:
    catalog: list[tuple[str, str, str, str, int, float, float]] = []
    for category_index, (
        category,
        subcategories,
        base_price_cents,
        cost_ratio,
        weight_kg,
    ) in enumerate(_CATEGORY_SPECS, start=1):
        for subcategory_index, subcategory in enumerate(subcategories, start=1):
            for variant_index, (variant, price_factor) in enumerate(
                _VARIANTS,
                start=1,
            ):
                sku_number = (
                    category_index * 100 + subcategory_index * 10 + variant_index
                )
                catalog.append(
                    (
                        category,
                        subcategory,
                        f"SKU-{sku_number:04d}",
                        f"{subcategory}{variant}",
                        round(base_price_cents * price_factor),
                        cost_ratio,
                        weight_kg * (0.8 + variant_index * 0.25),
                    )
                )
    return tuple(catalog)


_SKU_CATALOG = _sku_catalog()


def _customer_profiles() -> tuple[dict[str, Any], ...]:
    profiles: list[dict[str, Any]] = []
    for index in range(3000):
        city = _CITIES[index % len(_CITIES)]
        warehouses = _WAREHOUSES_BY_CITY[city]
        profiles.append(
            {
                "customer_id": f"CUST-{index + 1:05d}",
                "customer_segment": _SEGMENTS[
                    (index * 7 + index // 11) % len(_SEGMENTS)
                ],
                "household_type": _HOUSEHOLDS[
                    (index * 3 + index // 17) % len(_HOUSEHOLDS)
                ],
                "acquisition_channel": _ACQUISITIONS[
                    (index * 5 + index // 13) % len(_ACQUISITIONS)
                ],
                "warehouse": warehouses[
                    (index * 11 + index // len(_CITIES)) % len(warehouses)
                ],
            }
        )
    return tuple(profiles)


_CITIES = tuple(city for _region, city, _warehouses in _CITY_SPECS)
_CUSTOMER_PROFILES = _customer_profiles()


def _allocate_cents(total: int, weights: Sequence[int | float]) -> list[int]:
    weight_sum = sum(weights)
    if total == 0 or weight_sum == 0:
        return [0 for _ in weights]
    allocated = [int(total * weight / weight_sum) for weight in weights]
    allocated[-1] += total - sum(allocated)
    return allocated


def _weather_for_day(current: date) -> str:
    month = current.month
    if month in {7, 8} and current.day % 9 == 0:
        return "高温"
    if month in {12, 1, 2} and current.day % 11 == 0:
        return "寒潮"
    if current.day % 17 == 0:
        return "暴雨"
    if current.day % 5 == 0:
        return "小雨"
    return "晴" if current.day % 3 else "多云"


def _campaign_for_day(current: date, rng: Random) -> str:
    if current == date(2026, 6, 18) or current == date(2026, 11, 11):
        return "限时秒杀"
    if current == date(2026, 12, 12):
        return "节日礼盒"
    if current in _HOLIDAYS:
        return "节日礼盒"
    if current.weekday() >= 5:
        return "周末特惠" if rng.random() < 0.72 else "无活动"
    if current.day in {8, 18, 28}:
        return "会员日"
    return rng.choices(
        ("无活动", "满减活动", "限时秒杀"),
        weights=(42, 45, 13),
    )[0]


@lru_cache(maxsize=1)
def _build_demo_sales_rows() -> tuple[tuple[object, ...], ...]:
    rng = Random(20261225)
    customer_sequences: dict[str, int] = {}
    rows: list[tuple[object, ...]] = []
    serial = 0
    current = _START_DATE
    while current <= _END_DATE:
        is_weekend = current.weekday() >= 5
        is_holiday = current in _HOLIDAYS
        daily_orders = 42 if is_holiday else 29 if is_weekend else 21
        weather = _weather_for_day(current)
        campaign = _campaign_for_day(current, rng)
        for _ in range(daily_orders):
            serial += 1
            profile = rng.choice(_CUSTOMER_PROFILES)
            customer_id = str(profile["customer_id"])
            sequence = customer_sequences.get(customer_id, 0) + 1
            customer_sequences[customer_id] = sequence
            warehouse = profile["warehouse"]
            region, city, warehouse_id, warehouse_name = warehouse
            channel = rng.choices(
                [item[0] for item in _CHANNEL_WEIGHTS],
                weights=[item[1] for item in _CHANNEL_WEIGHTS],
            )[0]
            device_platform = rng.choices(
                [item[0] for item in _DEVICE_PLATFORMS],
                weights=[item[1] for item in _DEVICE_PLATFORMS],
            )[0]
            if channel == "门店":
                fulfillment_type = "门店仓"
                delivery_slot, promised_minutes = _SLOTS[-1]
            elif rng.random() < 0.14:
                fulfillment_type = "中心仓直发"
                delivery_slot, promised_minutes = _SLOTS[-2]
            else:
                fulfillment_type = "前置仓"
                delivery_slot, promised_minutes = rng.choices(
                    _SLOTS[:3],
                    weights=(62, 31, 7),
                )[0]
            hour = rng.choices(
                (8, 10, 11, 12, 17, 18, 19, 20, 21),
                weights=(5, 7, 13, 10, 9, 15, 16, 15, 10),
            )[0]
            order_datetime = datetime.combine(
                current,
                time(hour, rng.randrange(60)),
                tzinfo=_TIMEZONE,
            )
            promised_datetime = order_datetime + timedelta(minutes=promised_minutes)

            severe_weather = weather in {"暴雨", "高温", "寒潮"}
            status_roll = rng.random()
            if status_roll < (0.065 if severe_weather else 0.035):
                order_status = "cancelled"
            elif status_roll < (0.18 if severe_weather else 0.11):
                order_status = "refunded"
            else:
                order_status = "completed"
            payment_status = (
                "unpaid"
                if order_status == "cancelled" and rng.random() < 0.68
                else "paid"
            )

            if order_status == "cancelled":
                fulfillment_status = "cancelled"
                delivery_minutes: int | None = None
                delivery_datetime: datetime | None = None
                refund_ratio = 0.0
                rating: float | None = None
            else:
                late_probability = 0.24 if severe_weather else 0.085
                if rng.random() < late_probability:
                    fulfillment_status = "late"
                    delivery_minutes = promised_minutes + rng.randint(12, 85)
                elif rng.random() < 0.035:
                    fulfillment_status = "shortage"
                    delivery_minutes = promised_minutes + rng.randint(-5, 25)
                else:
                    fulfillment_status = "on_time"
                    delivery_minutes = max(
                        8,
                        int(promised_minutes * rng.uniform(0.55, 1.03)),
                    )
                delivery_datetime = order_datetime + timedelta(minutes=delivery_minutes)
                refund_ratio = (
                    rng.choice((0.25, 0.5, 0.75, 1.0))
                    if order_status == "refunded"
                    else 0.0
                )
                rating = float(
                    rng.choices(
                        (1, 2, 3, 4, 5),
                        weights=(
                            (16, 18, 24, 25, 17)
                            if fulfillment_status == "late"
                            else (2, 4, 12, 32, 50)
                        ),
                    )[0]
                )

            coupon_type = rng.choices(
                _COUPONS,
                weights=(30, 24, 18, 16, 12),
            )[0]
            payment_method = rng.choices(
                _PAYMENTS,
                weights=(42, 28, 8, 12, 10),
            )[0]
            item_count = rng.choices(
                (1, 2, 3, 4, 5, 6), weights=(18, 31, 26, 15, 7, 3)
            )[0]
            selected_skus = rng.sample(_SKU_CATALOG, k=item_count)
            quantities = [
                rng.choices((1, 2, 3, 4), weights=(52, 29, 14, 5))[0]
                for _ in selected_skus
            ]
            gross_amounts = [
                int(sku[4] * quantity)
                for sku, quantity in zip(selected_skus, quantities, strict=True)
            ]
            gross_total = sum(gross_amounts)
            promotion_rate = {
                "无活动": 0.0,
                "满减活动": 0.08,
                "限时秒杀": 0.17,
                "会员日": 0.11,
                "周末特惠": 0.09,
                "节日礼盒": 0.12,
            }[campaign]
            promotion_total = int(gross_total * promotion_rate)
            delivery_base = (
                0 if promised_minutes >= 1440 else rng.choice((0, 300, 500, 700))
            )
            if coupon_type == "满减券":
                coupon_total = min(3000, max(0, gross_total - 2500))
                delivery_fee_total = delivery_base
            elif coupon_type == "品类券":
                coupon_total = min(1800, max(0, int(gross_total * 0.18)))
                delivery_fee_total = delivery_base
            elif coupon_type == "免运券":
                coupon_total = delivery_base
                delivery_fee_total = 0
            elif coupon_type == "会员折扣":
                coupon_total = int(gross_total * 0.08)
                delivery_fee_total = delivery_base
            else:
                coupon_total = 0
                delivery_fee_total = delivery_base
            merchandise_coupon_total = 0 if coupon_type == "免运券" else coupon_total
            promotion_parts = _allocate_cents(promotion_total, gross_amounts)
            coupon_parts = _allocate_cents(coupon_total, gross_amounts)
            merchandise_coupon_parts = _allocate_cents(
                merchandise_coupon_total,
                gross_amounts,
            )
            delivery_parts = _allocate_cents(delivery_fee_total, gross_amounts)
            packaging_total = sum(
                80 if quantity <= 2 else 140 for quantity in quantities
            )
            packaging_parts = _allocate_cents(packaging_total, gross_amounts)
            fulfillment_base = {
                "到店自提": 180,
                "次日达": 900,
                "30分钟达": 720,
                "60分钟达": 560,
                "预约配送": 430,
            }[delivery_slot]
            fulfillment_total = fulfillment_base + rng.randint(0, 360)
            if fulfillment_status in {"late", "shortage"}:
                fulfillment_total += rng.randint(250, 700)
            fulfillment_parts = _allocate_cents(
                fulfillment_total if order_status != "cancelled" else 0,
                gross_amounts,
            )
            quality_complaint_flag = int(
                order_status != "cancelled"
                and (
                    order_status == "refunded"
                    or fulfillment_status in {"late", "shortage"}
                    and rng.random() < 0.42
                )
            )

            order_id = f"O2O-{current:%Y%m%d}-{serial:06d}"
            for item_index, (
                sku,
                quantity,
                gross_amount,
                promotion_part,
                coupon_part,
                merchandise_coupon_part,
                delivery_part,
                packaging_part,
                fulfillment_part,
            ) in enumerate(
                zip(
                    selected_skus,
                    quantities,
                    gross_amounts,
                    promotion_parts,
                    coupon_parts,
                    merchandise_coupon_parts,
                    delivery_parts,
                    packaging_parts,
                    fulfillment_parts,
                    strict=True,
                ),
                start=1,
            ):
                (
                    product_category,
                    subcategory,
                    sku_id,
                    sku_name,
                    unit_price_cents,
                    cost_ratio,
                    unit_weight_kg,
                ) = sku
                merchandise_net = max(
                    0,
                    gross_amount - promotion_part - merchandise_coupon_part,
                )
                paid_amount = (
                    0
                    if order_status == "cancelled" and payment_status == "unpaid"
                    else merchandise_net + delivery_part + packaging_part
                )
                refund_amount = (
                    round(merchandise_net * refund_ratio)
                    if order_status == "refunded"
                    else 0
                )
                cost_amount = (
                    0
                    if order_status == "cancelled"
                    else round(
                        unit_price_cents
                        * cost_ratio
                        * quantity
                        * (1 - refund_ratio * 0.75)
                    )
                )
                rows.append(
                    (
                        order_id,
                        f"{order_id}-{item_index:02d}",
                        order_datetime,
                        promised_datetime,
                        delivery_datetime,
                        region,
                        city,
                        warehouse_id,
                        warehouse_name,
                        fulfillment_type,
                        channel,
                        device_platform,
                        customer_id,
                        profile["customer_segment"],
                        profile["household_type"],
                        profile["acquisition_channel"],
                        order_status,
                        payment_status,
                        fulfillment_status,
                        delivery_slot,
                        promised_minutes,
                        delivery_minutes,
                        weather,
                        is_weekend,
                        is_holiday,
                        campaign,
                        coupon_type,
                        payment_method,
                        product_category,
                        subcategory,
                        sku_id,
                        sku_name,
                        quantity,
                        float(gross_amount),
                        float(promotion_part),
                        float(coupon_part),
                        float(delivery_part),
                        float(packaging_part),
                        float(paid_amount),
                        float(refund_amount),
                        float(cost_amount),
                        float(fulfillment_part),
                        round(unit_weight_kg * quantity, 3),
                        sequence,
                        quality_complaint_flag,
                        rating,
                    )
                )
        current += timedelta(days=1)
    return tuple(rows)


@lru_cache(maxsize=1)
def _build_marketing_rows() -> tuple[tuple[object, ...], ...]:
    rng = Random(2026122601)
    rows: list[tuple[object, ...]] = []
    serial = 0
    current = _START_DATE
    while current <= _END_DATE:
        is_weekend = current.weekday() >= 5
        is_holiday = current in _HOLIDAYS
        weather = _weather_for_day(current)
        campaign = _campaign_for_day(current, rng)
        rows_per_day = 48 if is_holiday else 42 if is_weekend else 34
        for _ in range(rows_per_day):
            serial += 1
            region, city, _warehouses = rng.choice(_CITY_SPECS)
            channel = rng.choices(
                ("线上", "门店", "分销", "第三方外卖"),
                weights=(45, 15, 17, 23),
            )[0]
            device = rng.choices(
                ("iOS", "Android", "微信小程序", "H5"),
                weights=(31, 37, 25, 7),
            )[0]
            placement = rng.choice(_PLACEMENTS)
            audience = rng.choice(_AUDIENCES)
            visitor_count = rng.randint(120, 760)
            if is_holiday:
                visitor_count = int(visitor_count * 1.28)
            elif is_weekend:
                visitor_count = int(visitor_count * 1.14)
            new_visitor_count = int(
                visitor_count
                * (0.34 if audience == "新客人群" else rng.uniform(0.08, 0.24))
            )
            session_count = int(visitor_count * rng.uniform(1.08, 1.48))
            page_view_count = int(session_count * rng.uniform(3.1, 6.2))
            click_count = int(page_view_count * rng.uniform(0.22, 0.42))
            registration_count = int(click_count * rng.uniform(0.07, 0.2))
            conversion_rate = rng.uniform(0.018, 0.068)
            if campaign == "限时秒杀":
                conversion_rate *= 1.35
            order_count = min(session_count, int(session_count * conversion_rate))
            average_order_value_cents = rng.randint(7800, 15800)
            gmv_cents = order_count * average_order_value_cents
            cost_per_click_cents = rng.randint(24, 115)
            ad_spend_cents = click_count * cost_per_click_cents + rng.randint(
                5000,
                45000,
            )
            coupon_amount_cents = int(
                gmv_cents
                * rng.uniform(0.02, 0.12)
                * (1.35 if campaign in {"会员日", "节日礼盒"} else 1)
            )
            rows.append(
                (
                    f"MKT-{serial:07d}",
                    current,
                    region,
                    city,
                    channel,
                    campaign,
                    device,
                    placement,
                    audience,
                    weather,
                    is_weekend,
                    is_holiday,
                    visitor_count,
                    new_visitor_count,
                    session_count,
                    page_view_count,
                    click_count,
                    registration_count,
                    order_count,
                    float(gmv_cents),
                    float(ad_spend_cents),
                    float(coupon_amount_cents),
                )
            )
        current += timedelta(days=1)
    return tuple(rows)


@lru_cache(maxsize=1)
def _build_delivery_rows() -> tuple[tuple[object, ...], ...]:
    sales_rows = _build_demo_sales_rows()
    columns = {name: index for index, name in enumerate(DEMO_COLUMN_NAMES)}
    orders: dict[str, dict[str, Any]] = {}
    for row in sales_rows:
        order_id = str(row[columns["order_id"]])
        order = orders.get(order_id)
        if order is None:
            order = {
                "row": row,
                "item_count": 0,
                "quantity": 0,
                "weight_kg": 0.0,
                "order_value_cents": 0.0,
                "delivery_cost_cents": 0.0,
            }
            orders[order_id] = order
        order["item_count"] += 1
        order["quantity"] += cast(int, row[columns["quantity"]])
        order["weight_kg"] += cast(float, row[columns["gross_weight_kg"]])
        order["order_value_cents"] += cast(float, row[columns["paid_amount_cents"]])
        order["delivery_cost_cents"] += cast(
            float, row[columns["fulfillment_cost_cents"]]
        )

    rng = Random(2026122602)
    rows: list[tuple[object, ...]] = []
    for index, (order_id, order) in enumerate(orders.items(), start=1):
        row = order["row"]
        order_datetime = row[columns["order_date"]]
        delivery_minutes = row[columns["delivery_minutes"]]
        delivery_status = str(row[columns["fulfillment_status"]])
        promised_minutes = int(row[columns["promised_minutes"]])
        city_character_sum = sum(
            ord(character) for character in str(row[columns["city"]])
        )
        rider_index = (index * 37 + city_character_sum % 17) % 720
        rider_id = f"RIDER-{rider_index + 1:04d}"
        rider_type = _RIDER_TYPES[rider_index % len(_RIDER_TYPES)]
        vehicle_type = _VEHICLES[(rider_index * 5) % len(_VEHICLES)]
        hour = order_datetime.hour
        shift_name = (
            "早班"
            if hour < 10
            else "午高峰"
            if hour < 15
            else "晚高峰"
            if hour < 22
            else "夜班"
        )
        if delivery_minutes is None:
            pick_minutes = 0
            pack_minutes = 0
            dispatch_wait_minutes = 0
            travel_minutes = 0
            total_minutes: int | None = None
            delay_minutes = 0
        else:
            total_minutes = int(delivery_minutes)
            pack_minutes = max(1, int(total_minutes * 0.16))
            pick_minutes = max(1, int(total_minutes * 0.14))
            dispatch_wait_minutes = min(
                10,
                max(0, int(total_minutes * 0.08) + rng.choice((0, 1, 2, 4))),
            )
            travel_minutes = max(
                1,
                total_minutes - pack_minutes - pick_minutes - dispatch_wait_minutes,
            )
            delay_minutes = max(0, total_minutes - promised_minutes)
        distance_km = round(0.7 + ((index * 19 + rider_index) % 86) / 10, 2)
        rows.append(
            (
                f"DEL-{order_id}",
                order_id,
                order_datetime,
                row[columns["promised_date"]],
                row[columns["delivery_date"]],
                row[columns["region"]],
                row[columns["city"]],
                row[columns["warehouse_id"]],
                row[columns["warehouse_name"]],
                row[columns["fulfillment_type"]],
                row[columns["channel"]],
                rider_id,
                rider_type,
                vehicle_type,
                shift_name,
                row[columns["weather"]],
                hour in {11, 12, 17, 18, 19, 20},
                row[columns["is_weekend"]],
                row[columns["is_holiday"]],
                promised_minutes,
                pick_minutes,
                pack_minutes,
                dispatch_wait_minutes,
                travel_minutes,
                total_minutes,
                delay_minutes,
                distance_km,
                order["order_value_cents"],
                order["item_count"],
                round(order["weight_kg"], 3),
                order["delivery_cost_cents"],
                delivery_status,
                int(delivery_status == "on_time"),
                int(delivery_status == "late"),
                int(delivery_status == "shortage"),
            )
        )
    return tuple(rows)


@lru_cache(maxsize=1)
def _build_supply_rows() -> tuple[tuple[object, ...], ...]:
    rng = Random(2026122603)
    rows: list[tuple[object, ...]] = []
    inventory_state: dict[tuple[str, str], int] = {}
    skus_by_category: dict[
        str,
        list[tuple[str, str, str, str, int, float, float]],
    ] = {}
    for sku in _SKU_CATALOG:
        skus_by_category.setdefault(sku[0], []).append(sku)
    category_names = tuple(skus_by_category)
    shelf_life_by_category = {
        "新鲜水果": 6,
        "时令蔬菜": 4,
        "肉禽蛋品": 7,
        "海鲜水产": 5,
        "乳品烘焙": 14,
        "酒水饮料": 240,
        "粮油调味": 300,
        "熟食凉菜": 3,
        "日用百货": 540,
        "母婴宠物": 365,
    }
    period_start = date(2026, 1, 5)
    period_index = 0
    while period_start <= _SUPPLY_SNAPSHOT_END_DATE:
        period_end = min(
            period_start + timedelta(days=27),
            _SUPPLY_SNAPSHOT_END_DATE,
        )
        period_index += 1
        for warehouse_index, warehouse in enumerate(_WAREHOUSES):
            region, city, warehouse_id, warehouse_name = warehouse
            selected_categories = [
                category_names[(warehouse_index + offset * 3) % len(category_names)]
                for offset in range(3)
            ]
            for category in selected_categories:
                category_index = category_names.index(category)
                for sku in skus_by_category[category]:
                    (
                        _category,
                        subcategory,
                        sku_id,
                        sku_name,
                        list_price_cents,
                        cost_ratio,
                        unit_weight_kg,
                    ) = sku
                    price_factor = rng.uniform(0.94, 1.08)
                    sale_price_cents = max(100, round(list_price_cents * price_factor))
                    purchase_price_cents = max(
                        50,
                        round(sale_price_cents * cost_ratio * rng.uniform(0.96, 1.04)),
                    )
                    received_quantity = rng.randint(18, 260)
                    state_key = (str(warehouse_id), str(sku_id))
                    previous_on_hand = inventory_state.get(
                        state_key,
                        rng.randint(10, 120),
                    )
                    available = previous_on_hand + received_quantity
                    target_sold = int(received_quantity * rng.uniform(0.55, 0.94))
                    sold_quantity = min(available, target_sold)
                    waste_rate = rng.uniform(0.002, 0.035)
                    if category in {"新鲜水果", "时令蔬菜", "熟食凉菜"}:
                        waste_rate += 0.012
                    if _weather_for_day(period_end) in {"高温", "暴雨"}:
                        waste_rate += 0.01
                    waste_quantity = min(
                        max(0, available - sold_quantity),
                        round(received_quantity * waste_rate),
                    )
                    on_hand_quantity = max(
                        0,
                        available - sold_quantity - waste_quantity,
                    )
                    inventory_state[state_key] = on_hand_quantity
                    stockout_minutes = 0
                    if on_hand_quantity <= 8:
                        stockout_minutes = rng.randint(25, 720)
                    elif rng.random() < 0.08:
                        stockout_minutes = rng.randint(10, 120)
                    supplier_index = category_index * 3 + warehouse_index % 3
                    supplier_id = f"SUP-{supplier_index + 1:03d}"
                    supplier_name = f"{category}供应链{supplier_index % 3 + 1}号"
                    sourcing_type = _SOURCING_TYPES[
                        (category_index + warehouse_index) % len(_SOURCING_TYPES)
                    ]
                    lead_time_days = {
                        "产地直采": rng.randint(2, 5),
                        "区域供应商": rng.randint(1, 3),
                        "中心仓调拨": rng.randint(1, 2),
                        "品牌直供": rng.randint(4, 10),
                    }[sourcing_type]
                    temperature_breach_count = 0
                    if (
                        category
                        in {
                            "肉禽蛋品",
                            "海鲜水产",
                            "乳品烘焙",
                            "熟食凉菜",
                        }
                        and rng.random() < 0.08
                    ):
                        temperature_breach_count = rng.randint(1, 4)
                    rows.append(
                        (
                            f"SUP-{period_index:02d}-{warehouse_id}-{sku_id}",
                            period_end,
                            period_start,
                            period_end,
                            warehouse_id,
                            warehouse_name,
                            region,
                            city,
                            sku_id,
                            sku_name,
                            category,
                            subcategory,
                            supplier_id,
                            supplier_name,
                            sourcing_type,
                            purchase_price_cents,
                            sale_price_cents,
                            received_quantity,
                            sold_quantity,
                            on_hand_quantity,
                            waste_quantity,
                            float(on_hand_quantity * purchase_price_cents),
                            float(received_quantity * purchase_price_cents),
                            stockout_minutes,
                            shelf_life_by_category[category],
                            temperature_breach_count,
                            lead_time_days,
                            round(unit_weight_kg, 3),
                        )
                    )
        period_start += timedelta(days=28)
    return tuple(rows)


def demo_sales_rows() -> list[tuple[object, ...]]:
    """Return deterministic O2O order-item rows shared by demo databases."""
    return list(_build_demo_sales_rows())


def ensure_demo_database(database_path: Path) -> None:
    database_path.parent.mkdir(parents=True, exist_ok=True)
    with duckdb.connect(str(database_path)) as connection:
        expected_sales_rows = demo_sales_rows()
        connection.execute(_create_table_sql("sales_fact", temporary=False))
        existing_columns = tuple(
            str(row[0]) for row in connection.execute("DESCRIBE sales_fact").fetchall()
        )
        row_count = connection.execute("SELECT COUNT(*) FROM sales_fact").fetchone()
        if existing_columns != DEMO_COLUMN_NAMES or (
            row_count is not None and row_count[0] not in {0, len(expected_sales_rows)}
        ):
            connection.execute("DROP TABLE sales_fact")
            connection.execute(_create_table_sql("sales_fact", temporary=False))
            row_count = (0,)
        if row_count is not None and row_count[0] == 0:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                newline="",
                suffix=".csv",
                dir=database_path.parent,
                delete=False,
            ) as temporary:
                temporary_path = temporary.name
                csv.writer(temporary).writerows(expected_sales_rows)
            try:
                connection.execute(
                    "COPY sales_fact FROM ? (FORMAT CSV, HEADER false)",
                    [temporary_path],
                )
            finally:
                temporary_path_object = database_path.parent / temporary_path
                if temporary_path_object.exists():
                    temporary_path_object.unlink()
        _rebuild_supporting_tables(connection, database_path.parent)
        _ensure_domain_tables(connection, database_path.parent)


def _rebuild_supporting_tables(connection: Any, directory: Path) -> None:
    connection.execute(
        """
        CREATE OR REPLACE TABLE fact_order AS
        SELECT
            order_id,
            ANY_VALUE(order_date) AS order_date,
            ANY_VALUE(promised_date) AS promised_date,
            ANY_VALUE(delivery_date) AS delivery_date,
            ANY_VALUE(region) AS region,
            ANY_VALUE(city) AS city,
            ANY_VALUE(warehouse_id) AS warehouse_id,
            ANY_VALUE(warehouse_name) AS warehouse_name,
            ANY_VALUE(channel) AS channel,
            ANY_VALUE(customer_id) AS customer_id,
            ANY_VALUE(customer_segment) AS customer_segment,
            ANY_VALUE(household_type) AS household_type,
            ANY_VALUE(acquisition_channel) AS acquisition_channel,
            ANY_VALUE(order_status) AS order_status,
            ANY_VALUE(payment_status) AS payment_status,
            ANY_VALUE(fulfillment_status) AS fulfillment_status,
            ANY_VALUE(delivery_slot) AS delivery_slot,
            ANY_VALUE(delivery_minutes) AS delivery_minutes,
            ANY_VALUE(weather) AS weather,
            ANY_VALUE(is_weekend) AS is_weekend,
            ANY_VALUE(is_holiday) AS is_holiday,
            ANY_VALUE(campaign_type) AS campaign_type,
            ANY_VALUE(coupon_type) AS coupon_type,
            ANY_VALUE(payment_method) AS payment_method,
            ANY_VALUE(customer_order_sequence) AS customer_order_sequence,
            ANY_VALUE(quality_complaint_flag) AS quality_complaint_flag,
            ANY_VALUE(rating) AS rating,
            COUNT(DISTINCT sku_id) AS item_count,
            SUM(quantity) AS total_quantity,
            SUM(gross_item_amount_cents) AS gross_amount_cents,
            SUM(promotion_amount_cents) AS promotion_amount_cents,
            SUM(coupon_amount_cents) AS coupon_amount_cents,
            SUM(delivery_fee_cents) AS delivery_fee_cents,
            SUM(packaging_cost_cents) AS packaging_cost_cents,
            SUM(paid_amount_cents) AS paid_amount_cents,
            SUM(refund_amount_cents) AS refund_amount_cents,
            SUM(cost_amount_cents) AS cost_amount_cents,
            SUM(fulfillment_cost_cents) AS fulfillment_cost_cents
        FROM sales_fact
        GROUP BY order_id
        """
    )
    customer_columns = (
        "customer_id",
        "home_city",
        "home_region",
        "home_warehouse_id",
        "customer_segment",
        "household_type",
        "acquisition_channel",
    )
    customer_types = (
        "VARCHAR",
        "VARCHAR",
        "VARCHAR",
        "VARCHAR",
        "VARCHAR",
        "VARCHAR",
        "VARCHAR",
    )
    customer_rows = tuple(
        (
            profile["customer_id"],
            profile["warehouse"][1],
            profile["warehouse"][0],
            profile["warehouse"][2],
            profile["customer_segment"],
            profile["household_type"],
            profile["acquisition_channel"],
        )
        for profile in _CUSTOMER_PROFILES
    )
    _load_csv_table(
        connection,
        directory,
        "dim_customer",
        customer_columns,
        customer_types,
        customer_rows,
    )
    warehouse_columns = (
        "warehouse_id",
        "warehouse_name",
        "region",
        "city",
        "warehouse_type",
    )
    warehouse_types = ("VARCHAR", "VARCHAR", "VARCHAR", "VARCHAR", "VARCHAR")
    warehouse_rows = tuple(
        (
            warehouse_id,
            warehouse_name,
            region,
            city,
            _warehouse_type(warehouse_name),
        )
        for region, city, warehouse_id, warehouse_name in _WAREHOUSES
    )
    _load_csv_table(
        connection,
        directory,
        "dim_warehouse",
        warehouse_columns,
        warehouse_types,
        warehouse_rows,
    )
    sku_columns = (
        "sku_id",
        "sku_name",
        "product_category",
        "subcategory",
        "unit_price_cents",
        "cost_ratio",
        "unit_weight_kg",
    )
    sku_types = (
        "VARCHAR",
        "VARCHAR",
        "VARCHAR",
        "VARCHAR",
        "INTEGER",
        "DOUBLE",
        "DOUBLE",
    )
    _load_csv_table(
        connection,
        directory,
        "dim_sku",
        sku_columns,
        sku_types,
        _SKU_CATALOG,
    )


def _warehouse_type(warehouse_name: str) -> str:
    if "门店仓" in warehouse_name:
        return "门店仓"
    if "中心仓" in warehouse_name:
        return "中心仓"
    return "前置仓"


def _load_csv_table(
    connection: Any,
    directory: Path,
    table_name: str,
    columns: tuple[str, ...],
    types: tuple[str, ...],
    rows: tuple[tuple[object, ...], ...],
) -> None:
    with tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        newline="",
        suffix=".csv",
        dir=directory,
        delete=False,
    ) as temporary:
        temporary_path = temporary.name
        csv.writer(temporary).writerows(rows)
    try:
        definitions = ", ".join(
            f"{column} {column_type}"
            for column, column_type in zip(columns, types, strict=True)
        )
        connection.execute(f"DROP TABLE IF EXISTS {table_name}")
        connection.execute(f"CREATE TABLE {table_name} ({definitions})")
        connection.execute(
            f"COPY {table_name} FROM ? (FORMAT CSV, HEADER false)",
            [temporary_path],
        )
    finally:
        temporary_path_object = Path(temporary_path)
        if temporary_path_object.exists():
            temporary_path_object.unlink()


def _ensure_csv_table(
    connection: Any,
    directory: Path,
    table_name: str,
    columns: tuple[str, ...],
    types: tuple[str, ...],
    rows: tuple[tuple[object, ...], ...],
) -> None:
    try:
        existing_columns = tuple(
            str(row[0])
            for row in connection.execute(f"DESCRIBE {table_name}").fetchall()
        )
        row_count = connection.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()
    except duckdb.Error:
        existing_columns = ()
        row_count = None
    if (
        existing_columns == columns
        and row_count is not None
        and row_count[0] == len(rows)
    ):
        return
    _load_csv_table(
        connection,
        directory,
        table_name,
        columns,
        types,
        rows,
    )


def _ensure_domain_tables(connection: Any, directory: Path) -> None:
    _ensure_csv_table(
        connection,
        directory,
        "fact_marketing",
        MARKETING_COLUMN_NAMES,
        tuple(_MARKETING_COLUMN_TYPES[name] for name in MARKETING_COLUMN_NAMES),
        _build_marketing_rows(),
    )
    _ensure_csv_table(
        connection,
        directory,
        "fact_delivery",
        DELIVERY_COLUMN_NAMES,
        tuple(_DELIVERY_COLUMN_TYPES[name] for name in DELIVERY_COLUMN_NAMES),
        _build_delivery_rows(),
    )
    _ensure_csv_table(
        connection,
        directory,
        "fact_supply",
        SUPPLY_COLUMN_NAMES,
        tuple(_SUPPLY_COLUMN_TYPES[name] for name in SUPPLY_COLUMN_NAMES),
        _build_supply_rows(),
    )


def _create_table_sql(name: str, *, temporary: bool) -> str:
    prefix = "CREATE TEMPORARY TABLE" if temporary else "CREATE TABLE IF NOT EXISTS"
    suffix = "" if temporary else ""
    columns = ", ".join(
        f"{column} {_COLUMN_TYPES[column]}" for column in DEMO_COLUMN_NAMES
    )
    return f"{prefix} {name} ({columns}){suffix}"


def ensure_demo_catalog(catalog: SemanticCatalog) -> None:
    for desired_model in (
        _commerce_model(),
        _marketing_model(),
        _logistics_model(),
        _supply_chain_model(),
    ):
        try:
            current_model = catalog.get_model(desired_model.model_id)
        except NotFoundError:
            catalog.publish_model(desired_model, published_by="demo")
        else:
            if current_model.definition != desired_model:
                catalog.publish_model(desired_model, published_by="demo")

    for metric_id, definition in _demo_metric_definitions():
        try:
            current = catalog.get_metric(metric_id)
        except NotFoundError:
            _create_and_publish(catalog, metric_id, definition)
            continue
        desired_synonyms = list(
            dict.fromkeys(
                [
                    *current.definition.synonyms,
                    *definition.synonyms,
                ]
            )
        )
        if desired_synonyms == current.definition.synonyms:
            continue
        draft = catalog.get_metric_draft(metric_id)
        updated = draft.definition.model_copy(update={"synonyms": desired_synonyms})
        draft = catalog.update_metric_draft(
            metric_id,
            MetricDraftUpdate(
                definition=updated,
                expected_revision=draft.draft_revision,
            ),
        )
        catalog.publish_metric(
            metric_id,
            MetricPublishRequest(
                expected_revision=draft.draft_revision,
                published_by="demo",
                change_note="补充业务别名以触发不确定口径澄清",
            ),
        )


def _create_and_publish(
    catalog: SemanticCatalog,
    metric_id: str,
    definition: MetricDefinition,
) -> None:
    try:
        draft = catalog.get_metric_draft(metric_id)
    except NotFoundError:
        draft = catalog.create_metric(
            MetricCreateRequest(
                metric_id=metric_id,
                definition=definition,
                created_by="demo",
            )
        )
    catalog.publish_metric(
        draft.metric_id,
        MetricPublishRequest(
            expected_revision=draft.draft_revision,
            published_by="demo",
            change_note="Initial O2O fresh-retail demo metric",
        ),
    )


def _dimension(
    name: str,
    expression: str | None = None,
    *,
    data_type: DataType = DataType.STRING,
    description: str,
    synonyms: list[str] | None = None,
) -> DimensionDefinition:
    known_values = {
        "channel": tuple(item[0] for item in _CHANNEL_WEIGHTS),
        "region": tuple(dict.fromkeys(spec[0] for spec in _CITY_SPECS)),
        "city": _CITIES,
        "warehouse": tuple(item[3] for item in _WAREHOUSES),
        "device_platform": tuple(item[0] for item in _DEVICE_PLATFORMS),
        "customer_segment": _SEGMENTS,
        "household_type": _HOUSEHOLDS,
        "acquisition_channel": _ACQUISITIONS,
        "weather": _WEATHER,
        "campaign_type": _CAMPAIGNS,
        "coupon_type": _COUPONS,
        "payment_method": _PAYMENTS,
        "delivery_slot": tuple(item[0] for item in _SLOTS),
        "placement": _PLACEMENTS,
        "audience_type": _AUDIENCES,
        "rider_type": _RIDER_TYPES,
        "vehicle_type": _VEHICLES,
        "shift_name": _SHIFTS,
        "sourcing_type": _SOURCING_TYPES,
        "product_category": tuple(spec[0] for spec in _CATEGORY_SPECS),
        "subcategory": tuple(
            subcategory for spec in _CATEGORY_SPECS for subcategory in spec[1]
        ),
    }.get(name, ())
    return DimensionDefinition(
        name=name,
        expression=expression or name,
        data_type=data_type,
        description=description,
        synonyms=synonyms or [],
        values=[
            DimensionValueDefinition(
                value=value,
                aliases=(["华东大区"] if name == "region" and value == "华东" else []),
                hierarchy_path=(
                    ["区域", value] if name == "region" else [description, value]
                ),
            )
            for value in known_values
        ],
    )


def _commerce_model() -> SemanticModelDefinition:
    return SemanticModelDefinition(
        model_id="commerce",
        name="O2O 生鲜零售分析模型",
        description="覆盖订单、商品、客户、前置仓、营销和履约时效的合成 O2O 数据集",
        dataset_name="commerce",
        table_name="sales_fact",
        default_time_dimension="order_date",
        timezone="Asia/Shanghai",
        dimensions=[
            _dimension(
                "order_date",
                data_type=DataType.DATETIME,
                description="下单时间",
                synonyms=["日期", "下单日"],
            ),
            _dimension(
                "promised_date",
                data_type=DataType.DATETIME,
                description="承诺送达时间",
                synonyms=["承诺时效"],
            ),
            _dimension(
                "delivery_date",
                data_type=DataType.DATETIME,
                description="实际送达时间",
                synonyms=["送达时间"],
            ),
            _dimension(
                "channel",
                description="销售渠道",
                synonyms=["渠道", "订单渠道"],
            ),
            _dimension(
                "device_platform", description="下单设备平台", synonyms=["终端", "设备"]
            ),
            _dimension("region", description="业务大区", synonyms=["区域", "大区"]),
            _dimension("city", description="履约城市", synonyms=["城市"]),
            _dimension(
                "warehouse",
                "warehouse_name",
                description="前置仓、门店仓或中心仓",
                synonyms=["仓库", "站点"],
            ),
            _dimension(
                "fulfillment_type", description="履约仓类型", synonyms=["配送模式"]
            ),
            _dimension(
                "customer_segment",
                description="客户会员分层",
                synonyms=["会员等级", "客户分层"],
            ),
            _dimension(
                "customer_order_sequence",
                data_type=DataType.INTEGER,
                description="客户累计下单序号",
            ),
            _dimension("household_type", description="家庭结构", synonyms=["家庭画像"]),
            _dimension(
                "acquisition_channel", description="客户获客来源", synonyms=["拉新渠道"]
            ),
            _dimension("order_status", description="订单终态", synonyms=["订单状态"]),
            _dimension("payment_status", description="支付状态", synonyms=["付款状态"]),
            _dimension(
                "fulfillment_status", description="履约结果", synonyms=["配送状态"]
            ),
            _dimension("delivery_slot", description="配送时段", synonyms=["时效产品"]),
            _dimension("weather", description="下单日天气", synonyms=["天气"]),
            _dimension(
                "is_weekend", data_type=DataType.BOOLEAN, description="是否周末"
            ),
            _dimension(
                "is_holiday", data_type=DataType.BOOLEAN, description="是否节假日"
            ),
            _dimension("campaign_type", description="营销活动类型", synonyms=["活动"]),
            _dimension("coupon_type", description="优惠券类型", synonyms=["优惠"]),
            _dimension("payment_method", description="支付方式", synonyms=["付款方式"]),
            _dimension(
                "product_category", description="商品一级品类", synonyms=["品类"]
            ),
            _dimension("subcategory", description="商品二级品类", synonyms=["子类"]),
            _dimension("sku_id", description="商品 SKU 编码", synonyms=["商品编码"]),
            _dimension("sku_name", description="商品 SKU 名称", synonyms=["商品"]),
            _dimension(
                "quality_complaint_flag",
                data_type=DataType.INTEGER,
                description="是否发生质量或履约客诉",
            ),
            _dimension("rating", data_type=DataType.NUMBER, description="客户订单评分"),
        ],
    )


def _marketing_model() -> SemanticModelDefinition:
    return SemanticModelDefinition(
        model_id="marketing",
        name="营销增长分析模型",
        description="覆盖投放、访客、浏览、点击、注册、转化、营销 GMV 和投放成本",
        dataset_name="commerce",
        table_name="fact_marketing",
        default_time_dimension="stat_date",
        timezone="Asia/Shanghai",
        dimensions=[
            _dimension(
                "stat_date", data_type=DataType.DATE, description="营销统计日期"
            ),
            _dimension("region", description="业务大区"),
            _dimension("city", description="投放城市"),
            _dimension(
                "channel",
                description="触点渠道",
                synonyms=["渠道", "媒体渠道"],
            ),
            _dimension("campaign_type", description="营销活动类型"),
            _dimension("device_platform", description="访问设备平台"),
            _dimension(
                "placement", description="广告或运营资源位", synonyms=["资源位"]
            ),
            _dimension("audience_type", description="投放人群包", synonyms=["人群"]),
            _dimension("weather", description="当日天气"),
            _dimension(
                "is_weekend", data_type=DataType.BOOLEAN, description="是否周末"
            ),
            _dimension(
                "is_holiday", data_type=DataType.BOOLEAN, description="是否节假日"
            ),
        ],
    )


def _logistics_model() -> SemanticModelDefinition:
    return SemanticModelDefinition(
        model_id="logistics",
        name="物流履约分析模型",
        description="覆盖前置仓、骑手、配送单量、履约时长、准时率和履约成本",
        dataset_name="commerce",
        table_name="fact_delivery",
        default_time_dimension="order_date",
        timezone="Asia/Shanghai",
        dimensions=[
            _dimension(
                "order_date", data_type=DataType.DATETIME, description="下单时间"
            ),
            _dimension(
                "promised_date", data_type=DataType.DATETIME, description="承诺送达时间"
            ),
            _dimension(
                "delivery_date", data_type=DataType.DATETIME, description="实际送达时间"
            ),
            _dimension("region", description="业务大区"),
            _dimension("city", description="履约城市"),
            _dimension(
                "warehouse",
                "warehouse_name",
                description="履约仓",
                synonyms=["前置仓", "站点"],
            ),
            _dimension("fulfillment_type", description="履约仓类型"),
            _dimension("channel", description="订单渠道", synonyms=["渠道"]),
            _dimension("rider", "rider_id", description="骑手", synonyms=["配送员"]),
            _dimension("rider_type", description="骑手用工类型"),
            _dimension("vehicle_type", description="配送交通工具"),
            _dimension("shift_name", description="班次"),
            _dimension("weather", description="配送天气"),
            _dimension(
                "is_peak_hour", data_type=DataType.BOOLEAN, description="是否订单高峰"
            ),
            _dimension(
                "is_weekend", data_type=DataType.BOOLEAN, description="是否周末"
            ),
            _dimension(
                "is_holiday", data_type=DataType.BOOLEAN, description="是否节假日"
            ),
            _dimension("delivery_status", description="配送结果"),
            _dimension(
                "on_time_flag", data_type=DataType.INTEGER, description="准时标记"
            ),
            _dimension("late_flag", data_type=DataType.INTEGER, description="延迟标记"),
            _dimension(
                "failed_flag", data_type=DataType.INTEGER, description="履约异常标记"
            ),
        ],
    )


def _supply_chain_model() -> SemanticModelDefinition:
    return SemanticModelDefinition(
        model_id="supply_chain",
        name="供应链分析模型",
        description="覆盖 SKU、供应商、进价、售价、采购、库存、损耗、缺货和补货周期",
        dataset_name="commerce",
        table_name="fact_supply",
        default_time_dimension="snapshot_date",
        timezone="Asia/Shanghai",
        dimensions=[
            _dimension(
                "snapshot_date", data_type=DataType.DATE, description="库存快照日期"
            ),
            _dimension(
                "period_start", data_type=DataType.DATE, description="统计周期开始"
            ),
            _dimension(
                "period_end", data_type=DataType.DATE, description="统计周期结束"
            ),
            _dimension("warehouse", "warehouse_name", description="仓网节点"),
            _dimension("region", description="业务大区"),
            _dimension("city", description="仓网城市"),
            _dimension("sku_id", description="SKU 编码"),
            _dimension("sku_name", description="SKU 名称"),
            _dimension("product_category", description="一级品类"),
            _dimension("subcategory", description="二级品类"),
            _dimension("supplier_id", description="供应商编码"),
            _dimension("supplier_name", description="供应商名称"),
            _dimension("sourcing_type", description="采购模式"),
            _dimension(
                "stockout_minutes",
                data_type=DataType.INTEGER,
                description="SKU 不可售分钟数",
            ),
        ],
    )


def _filters(*items: tuple[str, FilterOperator, object]) -> list[FilterExpr]:
    return [
        FilterExpr(field=field, operator=operator, value=value)
        for field, operator, value in items
    ]


def _valid_order_filters() -> list[FilterExpr]:
    return _filters(
        ("order_status", FilterOperator.IN, ["completed", "refunded"]),
        ("payment_status", FilterOperator.EQ, "paid"),
    )


class _MetricModelContext(TypedDict):
    model_id: str
    time_dimension: str
    domain: str


def _atomic(
    metric_id: str,
    name: str,
    expression: str,
    aggregation: MetricAggregation,
    *,
    description: str,
    synonyms: list[str] | None = None,
    owner: str = "BI 数据团队",
    unit: str | None = None,
    currency: str | None = None,
    precision: int | None = None,
    additivity: str = "additive",
    filters: list[FilterExpr] | None = None,
    domain: str = "O2O 生鲜零售",
    model_id: str = "commerce",
    time_dimension: str = "order_date",
) -> MetricDefinition:
    return MetricDefinition(
        model_id=model_id,
        name=name,
        display_name=name,
        synonyms=synonyms or [],
        description=description,
        formula_description=description,
        aggregation=aggregation,
        expression=expression,
        filters=filters or [],
        time_dimension=time_dimension,
        timezone="Asia/Shanghai",
        unit=unit,
        currency=currency,
        owner=owner,
        approver="数据管理员",
        domain=domain,
        business_line="生鲜零售",
        tags=["O2O", "生鲜", domain],
        tier="核心",
        precision=precision,
        additivity=additivity,
    )


def _derived(
    metric_id: str,
    name: str,
    expression: str,
    base_metrics: list[str],
    *,
    description: str,
    synonyms: list[str] | None = None,
    unit: str | None = None,
    precision: int | None = None,
    model_id: str = "commerce",
    time_dimension: str = "order_date",
    domain: str = "O2O 生鲜零售",
) -> MetricDefinition:
    return MetricDefinition(
        model_id=model_id,
        name=name,
        display_name=name,
        synonyms=synonyms or [],
        description=description,
        formula_description=description,
        metric_type=MetricType.DERIVED,
        expression=expression,
        base_metrics=[MetricRef(metric_id=item) for item in base_metrics],
        time_dimension=time_dimension,
        timezone="Asia/Shanghai",
        unit=unit,
        owner="BI 数据团队",
        approver="数据管理员",
        domain=domain,
        business_line="生鲜零售",
        tags=["O2O", "生鲜", "派生指标"],
        tier="核心",
        precision=precision,
        additivity="non_additive",
    )


def _demo_metric_definitions() -> list[tuple[str, MetricDefinition]]:
    valid = _valid_order_filters()
    delivered = _filters(("fulfillment_status", FilterOperator.IN, ["on_time", "late"]))
    metrics: list[tuple[str, MetricDefinition]] = [
        (
            "paid_revenue",
            _atomic(
                "paid_revenue",
                "实收金额",
                "paid_amount_cents / 100.0",
                MetricAggregation.SUM,
                description="有效订单支付并扣除优惠后的实收金额，含配送与包装费用",
                synonyms=["销售额", "成交额", "订单金额"],
                owner="财务经营组",
                unit="元",
                currency="CNY",
                precision=2,
                filters=valid,
            ),
        ),
        (
            "refund_amount",
            _atomic(
                "refund_amount",
                "退款金额",
                "refund_amount_cents / 100.0",
                MetricAggregation.SUM,
                description="已退款订单产生的退款金额",
                owner="财务经营组",
                unit="元",
                currency="CNY",
                precision=2,
                filters=valid,
            ),
        ),
        (
            "net_revenue",
            _derived(
                "net_revenue",
                "净收入",
                "paid_revenue - refund_amount",
                ["paid_revenue", "refund_amount"],
                description="实收金额减去退款金额，净收入口径",
                synonyms=["净收入", "净销售额", "销售额"],
                unit="元",
                precision=2,
            ),
        ),
        (
            "gmv",
            _atomic(
                "gmv",
                "下单 GMV",
                "gross_item_amount_cents / 100.0",
                MetricAggregation.SUM,
                description="有效订单的商品标价成交总额，未扣优惠",
                synonyms=["gmv", "销售额", "成交额", "订单金额"],
                owner="经营分析组",
                unit="元",
                currency="CNY",
                precision=2,
                filters=valid,
            ),
        ),
        (
            "order_count",
            _atomic(
                "order_count",
                "下单订单数",
                "order_id",
                MetricAggregation.COUNT_DISTINCT,
                description="所有进入统计口径的订单去重数量",
                synonyms=["下单订单数", "订单数", "订单量", "order count"],
                owner="经营分析组",
                unit="单",
                precision=0,
            ),
        ),
        (
            "paid_order_count",
            _atomic(
                "paid_order_count",
                "有效订单数",
                "order_id",
                MetricAggregation.COUNT_DISTINCT,
                description="完成或退款订单的去重数量",
                synonyms=["有效订单数", "成交订单", "订单量"],
                owner="经营分析组",
                unit="单",
                precision=0,
                filters=valid,
            ),
        ),
        (
            "cancelled_order_count",
            _atomic(
                "cancelled_order_count",
                "取消订单数",
                "order_id",
                MetricAggregation.COUNT_DISTINCT,
                description="取消状态的去重订单数量",
                owner="经营分析组",
                unit="单",
                precision=0,
                filters=_filters(("order_status", FilterOperator.EQ, "cancelled")),
            ),
        ),
        (
            "customer_count",
            _atomic(
                "customer_count",
                "下单客户数",
                "customer_id",
                MetricAggregation.COUNT_DISTINCT,
                description="产生下单行为的去重客户数",
                owner="用户运营组",
                unit="人",
                precision=0,
                additivity="non_additive",
            ),
        ),
        (
            "paid_customer_count",
            _atomic(
                "paid_customer_count",
                "成交客户数",
                "customer_id",
                MetricAggregation.COUNT_DISTINCT,
                description="完成或退款订单对应的去重客户数",
                owner="用户运营组",
                unit="人",
                precision=0,
                additivity="non_additive",
                filters=valid,
            ),
        ),
        (
            "item_quantity",
            _atomic(
                "item_quantity",
                "销售件数",
                "quantity",
                MetricAggregation.SUM,
                description="有效订单的商品销售件数",
                owner="商品运营组",
                unit="件",
                precision=0,
                filters=valid,
            ),
        ),
        (
            "cost_amount",
            _atomic(
                "cost_amount",
                "商品成本",
                "cost_amount_cents / 100.0",
                MetricAggregation.SUM,
                description="有效订单对应的商品采购成本",
                owner="财务经营组",
                unit="元",
                currency="CNY",
                precision=2,
                filters=valid,
            ),
        ),
        (
            "gross_profit",
            _derived(
                "gross_profit",
                "毛利额",
                "net_revenue - cost_amount",
                ["net_revenue", "cost_amount"],
                description="净收入扣除商品成本",
                unit="元",
                precision=2,
            ),
        ),
        (
            "gross_margin_rate",
            _derived(
                "gross_margin_rate",
                "毛利率",
                "gross_profit / NULLIF(net_revenue, 0) * 100",
                ["gross_profit", "net_revenue"],
                description="毛利额占净收入的比例",
                unit="%",
                precision=2,
            ),
        ),
        (
            "average_order_value",
            _derived(
                "average_order_value",
                "客单价",
                "paid_revenue / NULLIF(paid_order_count, 0)",
                ["paid_revenue", "paid_order_count"],
                description="每笔有效订单的平均实收金额",
                unit="元",
                precision=2,
            ),
        ),
        (
            "orders_per_customer",
            _derived(
                "orders_per_customer",
                "人均订单数",
                "paid_order_count / NULLIF(paid_customer_count, 0)",
                ["paid_order_count", "paid_customer_count"],
                description="每名成交客户的平均有效订单数",
                unit="单",
                precision=2,
            ),
        ),
        (
            "average_basket_items",
            _derived(
                "average_basket_items",
                "笔均件数",
                "item_quantity / NULLIF(paid_order_count, 0)",
                ["item_quantity", "paid_order_count"],
                description="每笔有效订单的平均商品件数",
                unit="件",
                precision=2,
            ),
        ),
        (
            "promotion_amount",
            _atomic(
                "promotion_amount",
                "活动优惠金额",
                "promotion_amount_cents / 100.0",
                MetricAggregation.SUM,
                description="平台营销活动产生的优惠金额",
                owner="营销增长组",
                unit="元",
                currency="CNY",
                precision=2,
                filters=valid,
            ),
        ),
        (
            "coupon_amount",
            _atomic(
                "coupon_amount",
                "优惠券金额",
                "coupon_amount_cents / 100.0",
                MetricAggregation.SUM,
                description="满减、品类、会员和免运券的优惠金额",
                owner="营销增长组",
                unit="元",
                currency="CNY",
                precision=2,
                filters=valid,
            ),
        ),
        (
            "discount_rate",
            _derived(
                "discount_rate",
                "综合优惠率",
                "(promotion_amount + coupon_amount) / NULLIF(gmv, 0) * 100",
                ["promotion_amount", "coupon_amount", "gmv"],
                description="活动和优惠券金额合计占 GMV 的比例",
                unit="%",
                precision=2,
            ),
        ),
        (
            "delivery_fee",
            _atomic(
                "delivery_fee",
                "配送费收入",
                "delivery_fee_cents / 100.0",
                MetricAggregation.SUM,
                description="有效订单收取的配送费",
                owner="履约运营组",
                unit="元",
                currency="CNY",
                precision=2,
                filters=valid,
            ),
        ),
        (
            "fulfillment_cost",
            _atomic(
                "fulfillment_cost",
                "履约成本",
                "fulfillment_cost_cents / 100.0",
                MetricAggregation.SUM,
                description="仓内作业与末端配送履约成本",
                owner="履约运营组",
                unit="元",
                currency="CNY",
                precision=2,
                filters=valid,
            ),
        ),
        (
            "contribution_profit",
            _derived(
                "contribution_profit",
                "贡献毛利",
                "gross_profit - fulfillment_cost",
                ["gross_profit", "fulfillment_cost"],
                description="毛利额扣除履约成本",
                unit="元",
                precision=2,
            ),
        ),
        (
            "contribution_margin_rate",
            _derived(
                "contribution_margin_rate",
                "贡献毛利率",
                "contribution_profit / NULLIF(net_revenue, 0) * 100",
                ["contribution_profit", "net_revenue"],
                description="贡献毛利占净收入的比例",
                unit="%",
                precision=2,
            ),
        ),
        (
            "on_time_order_count",
            _atomic(
                "on_time_order_count",
                "准时订单数",
                "order_id",
                MetricAggregation.COUNT_DISTINCT,
                description="在承诺时间内送达的去重订单数",
                owner="履约运营组",
                unit="单",
                precision=0,
                filters=_filters(("fulfillment_status", FilterOperator.EQ, "on_time")),
            ),
        ),
        (
            "delivered_order_count",
            _atomic(
                "delivered_order_count",
                "已送达订单数",
                "order_id",
                MetricAggregation.COUNT_DISTINCT,
                description="准时或延迟送达的去重订单数",
                owner="履约运营组",
                unit="单",
                precision=0,
                filters=delivered,
            ),
        ),
        (
            "on_time_rate",
            _derived(
                "on_time_rate",
                "准时履约率",
                "on_time_order_count / NULLIF(delivered_order_count, 0) * 100",
                ["on_time_order_count", "delivered_order_count"],
                description="准时订单数占已送达订单数的比例",
                unit="%",
                precision=2,
            ),
        ),
        (
            "late_order_count",
            _atomic(
                "late_order_count",
                "延迟订单数",
                "order_id",
                MetricAggregation.COUNT_DISTINCT,
                description="超过承诺时间送达的去重订单数",
                owner="履约运营组",
                unit="单",
                precision=0,
                filters=_filters(("fulfillment_status", FilterOperator.EQ, "late")),
            ),
        ),
        (
            "late_rate",
            _derived(
                "late_rate",
                "延迟履约率",
                "late_order_count / NULLIF(delivered_order_count, 0) * 100",
                ["late_order_count", "delivered_order_count"],
                description="延迟订单数占已送达订单数的比例",
                unit="%",
                precision=2,
            ),
        ),
        (
            "average_delivery_minutes",
            _atomic(
                "average_delivery_minutes",
                "平均履约时长",
                "delivery_minutes",
                MetricAggregation.AVG,
                description="已送达订单从下单到送达的平均分钟数",
                owner="履约运营组",
                unit="分钟",
                precision=1,
                additivity="non_additive",
                filters=delivered,
            ),
        ),
        (
            "repeat_order_count",
            _atomic(
                "repeat_order_count",
                "复购订单数",
                "order_id",
                MetricAggregation.COUNT_DISTINCT,
                description="同一客户第二次及以后产生的有效订单数",
                owner="用户运营组",
                unit="单",
                precision=0,
                filters=[
                    *valid,
                    *_filters(("customer_order_sequence", FilterOperator.GTE, 2)),
                ],
            ),
        ),
        (
            "repeat_purchase_rate",
            _derived(
                "repeat_purchase_rate",
                "复购订单率",
                "repeat_order_count / NULLIF(paid_order_count, 0) * 100",
                ["repeat_order_count", "paid_order_count"],
                description="复购订单数占有效订单数的比例",
                unit="%",
                precision=2,
            ),
        ),
        (
            "new_customer_order_count",
            _atomic(
                "new_customer_order_count",
                "新客首单数",
                "order_id",
                MetricAggregation.COUNT_DISTINCT,
                description="客户首笔有效订单数",
                owner="用户运营组",
                unit="单",
                precision=0,
                filters=[
                    *valid,
                    *_filters(("customer_order_sequence", FilterOperator.EQ, 1)),
                ],
            ),
        ),
        (
            "quality_complaint_count",
            _atomic(
                "quality_complaint_count",
                "客诉订单数",
                "order_id",
                MetricAggregation.COUNT_DISTINCT,
                description="发生缺货、延迟或质量问题投诉的订单数",
                owner="客服体验组",
                unit="单",
                precision=0,
                filters=[
                    *valid,
                    *_filters(("quality_complaint_flag", FilterOperator.EQ, 1)),
                ],
            ),
        ),
        (
            "quality_complaint_rate",
            _derived(
                "quality_complaint_rate",
                "客诉率",
                "quality_complaint_count / NULLIF(paid_order_count, 0) * 100",
                ["quality_complaint_count", "paid_order_count"],
                description="客诉订单占有效订单的比例",
                unit="%",
                precision=2,
            ),
        ),
        (
            "cancellation_rate",
            _derived(
                "cancellation_rate",
                "订单取消率",
                "cancelled_order_count / NULLIF(order_count, 0) * 100",
                ["cancelled_order_count", "order_count"],
                description="取消订单占全部下单订单的比例",
                unit="%",
                precision=2,
            ),
        ),
        (
            "refund_rate",
            _derived(
                "refund_rate",
                "订单退款率",
                "refund_amount / NULLIF(paid_revenue, 0) * 100",
                ["refund_amount", "paid_revenue"],
                description="退款金额占实收金额的比例",
                unit="%",
                precision=2,
            ),
        ),
        (
            "average_rating",
            _atomic(
                "average_rating",
                "平均订单评分",
                "rating",
                MetricAggregation.AVG,
                description="有效订单的平均客户评分",
                owner="客服体验组",
                unit="分",
                precision=2,
                additivity="non_additive",
                filters=[*valid, *_filters(("rating", FilterOperator.GTE, 1))],
            ),
        ),
    ]
    marketing: _MetricModelContext = {
        "model_id": "marketing",
        "time_dimension": "stat_date",
        "domain": "营销增长",
    }
    metrics.extend(
        [
            (
                "visitor_count",
                _atomic(
                    "visitor_count",
                    "用户数",
                    "visitor_count",
                    MetricAggregation.SUM,
                    description="营销触达产生的去重访客用户数",
                    owner="营销增长组",
                    unit="人",
                    precision=0,
                    additivity="non_additive",
                    **marketing,
                ),
            ),
            (
                "new_visitor_count",
                _atomic(
                    "new_visitor_count",
                    "新用户数",
                    "new_visitor_count",
                    MetricAggregation.SUM,
                    description="首次访问平台的新用户规模",
                    owner="营销增长组",
                    unit="人",
                    precision=0,
                    **marketing,
                ),
            ),
            (
                "new_visitor_rate",
                _derived(
                    "new_visitor_rate",
                    "新用户占比",
                    "new_visitor_count / NULLIF(visitor_count, 0) * 100",
                    ["new_visitor_count", "visitor_count"],
                    description="新用户占访问用户的比例",
                    unit="%",
                    precision=2,
                    **marketing,
                ),
            ),
            (
                "session_count",
                _atomic(
                    "session_count",
                    "访问次数",
                    "session_count",
                    MetricAggregation.SUM,
                    description="用户访问应用产生的会话次数",
                    owner="营销增长组",
                    unit="次",
                    precision=0,
                    **marketing,
                ),
            ),
            (
                "page_view_count",
                _atomic(
                    "page_view_count",
                    "浏览数",
                    "page_view_count",
                    MetricAggregation.SUM,
                    description="应用、频道和商品详情页的浏览次数",
                    owner="营销增长组",
                    unit="次",
                    precision=0,
                    **marketing,
                ),
            ),
            (
                "pages_per_session",
                _derived(
                    "pages_per_session",
                    "人均浏览页数",
                    "page_view_count / NULLIF(session_count, 0)",
                    ["page_view_count", "session_count"],
                    description="平均每次访问浏览的页面数",
                    unit="页",
                    precision=2,
                    **marketing,
                ),
            ),
            (
                "click_count",
                _atomic(
                    "click_count",
                    "点击数",
                    "click_count",
                    MetricAggregation.SUM,
                    description="营销资源位产生的点击次数",
                    owner="营销增长组",
                    unit="次",
                    precision=0,
                    **marketing,
                ),
            ),
            (
                "click_through_rate",
                _derived(
                    "click_through_rate",
                    "页面点击率",
                    "click_count / NULLIF(page_view_count, 0) * 100",
                    ["click_count", "page_view_count"],
                    description="点击数占浏览数的比例",
                    unit="%",
                    precision=2,
                    **marketing,
                ),
            ),
            (
                "registration_count",
                _atomic(
                    "registration_count",
                    "注册数",
                    "registration_count",
                    MetricAggregation.SUM,
                    description="营销触达带来的注册用户数",
                    owner="营销增长组",
                    unit="人",
                    precision=0,
                    **marketing,
                ),
            ),
            (
                "marketing_order_count",
                _atomic(
                    "marketing_order_count",
                    "营销订单数",
                    "order_count",
                    MetricAggregation.SUM,
                    description="营销归因窗口内产生的订单数",
                    owner="营销增长组",
                    unit="单",
                    precision=0,
                    **marketing,
                ),
            ),
            (
                "marketing_gmv",
                _atomic(
                    "marketing_gmv",
                    "营销 GMV",
                    "gmv_amount_cents / 100.0",
                    MetricAggregation.SUM,
                    description="营销归因订单的总 GMV",
                    owner="营销增长组",
                    unit="元",
                    currency="CNY",
                    precision=2,
                    **marketing,
                ),
            ),
            (
                "marketing_average_order_value",
                _derived(
                    "marketing_average_order_value",
                    "营销订单均价",
                    "marketing_gmv / NULLIF(marketing_order_count, 0)",
                    ["marketing_gmv", "marketing_order_count"],
                    description="营销归因订单的平均 GMV",
                    unit="元",
                    precision=2,
                    **marketing,
                ),
            ),
            (
                "marketing_conversion_rate",
                _derived(
                    "marketing_conversion_rate",
                    "访问转化率",
                    "marketing_order_count / NULLIF(session_count, 0) * 100",
                    ["marketing_order_count", "session_count"],
                    description="营销订单数占访问次数的比例",
                    unit="%",
                    precision=2,
                    **marketing,
                ),
            ),
            (
                "ad_spend",
                _atomic(
                    "ad_spend",
                    "投放费用",
                    "ad_spend_cents / 100.0",
                    MetricAggregation.SUM,
                    description="媒体投放和运营资源的归因费用",
                    owner="营销增长组",
                    unit="元",
                    currency="CNY",
                    precision=2,
                    **marketing,
                ),
            ),
            (
                "cost_per_click",
                _derived(
                    "cost_per_click",
                    "单次点击成本",
                    "ad_spend / NULLIF(click_count, 0)",
                    ["ad_spend", "click_count"],
                    description="每次点击对应的投放成本",
                    unit="元",
                    precision=2,
                    **marketing,
                ),
            ),
            (
                "customer_acquisition_cost",
                _derived(
                    "customer_acquisition_cost",
                    "获客成本",
                    "ad_spend / NULLIF(new_visitor_count, 0)",
                    ["ad_spend", "new_visitor_count"],
                    description="每个新访客对应的投放成本",
                    unit="元",
                    precision=2,
                    **marketing,
                ),
            ),
            (
                "marketing_roi",
                _derived(
                    "marketing_roi",
                    "营销投放 ROI",
                    "marketing_gmv / NULLIF(ad_spend, 0)",
                    ["marketing_gmv", "ad_spend"],
                    description="营销 GMV 与投放费用的比值",
                    unit="倍",
                    precision=2,
                    **marketing,
                ),
            ),
            (
                "marketing_coupon_amount",
                _atomic(
                    "marketing_coupon_amount",
                    "营销优惠金额",
                    "coupon_amount_cents / 100.0",
                    MetricAggregation.SUM,
                    description="营销活动发放并核销的优惠金额",
                    owner="营销增长组",
                    unit="元",
                    currency="CNY",
                    precision=2,
                    **marketing,
                ),
            ),
        ]
    )

    logistics: _MetricModelContext = {
        "model_id": "logistics",
        "time_dimension": "order_date",
        "domain": "物流履约",
    }
    delivered_delivery = _filters(
        (
            "delivery_status",
            FilterOperator.IN,
            ["on_time", "late", "shortage"],
        )
    )
    metrics.extend(
        [
            (
                "active_warehouse_count",
                _atomic(
                    "active_warehouse_count",
                    "前置仓数",
                    "warehouse_id",
                    MetricAggregation.COUNT_DISTINCT,
                    description="统计周期内有配送单量的履约仓数量",
                    owner="履约运营组",
                    unit="个",
                    precision=0,
                    additivity="non_additive",
                    **logistics,
                ),
            ),
            (
                "active_rider_count",
                _atomic(
                    "active_rider_count",
                    "骑手数",
                    "rider_id",
                    MetricAggregation.COUNT_DISTINCT,
                    description="统计周期内产生配送的活跃骑手数",
                    owner="履约运营组",
                    unit="人",
                    precision=0,
                    additivity="non_additive",
                    **logistics,
                ),
            ),
            (
                "delivery_count",
                _atomic(
                    "delivery_count",
                    "配送单量",
                    "delivery_id",
                    MetricAggregation.COUNT_DISTINCT,
                    description="进入履约系统的配送单数量",
                    owner="履约运营组",
                    unit="单",
                    precision=0,
                    **logistics,
                ),
            ),
            (
                "delivered_count",
                _atomic(
                    "delivered_count",
                    "完成配送单量",
                    "delivery_id",
                    MetricAggregation.COUNT_DISTINCT,
                    description="实际完成送达的配送单数量",
                    owner="履约运营组",
                    unit="单",
                    precision=0,
                    filters=delivered_delivery,
                    **logistics,
                ),
            ),
            (
                "on_time_delivery_count",
                _atomic(
                    "on_time_delivery_count",
                    "准时配送单量",
                    "delivery_id",
                    MetricAggregation.COUNT_DISTINCT,
                    description="在承诺时效内送达的配送单数量",
                    owner="履约运营组",
                    unit="单",
                    precision=0,
                    filters=_filters(("on_time_flag", FilterOperator.EQ, 1)),
                    **logistics,
                ),
            ),
            (
                "late_delivery_count",
                _atomic(
                    "late_delivery_count",
                    "延迟配送单量",
                    "delivery_id",
                    MetricAggregation.COUNT_DISTINCT,
                    description="超过承诺时效送达的配送单数量",
                    owner="履约运营组",
                    unit="单",
                    precision=0,
                    filters=_filters(("late_flag", FilterOperator.EQ, 1)),
                    **logistics,
                ),
            ),
            (
                "failed_delivery_count",
                _atomic(
                    "failed_delivery_count",
                    "履约异常单量",
                    "delivery_id",
                    MetricAggregation.COUNT_DISTINCT,
                    description="缺货、取消等异常履约的配送单数量",
                    owner="履约运营组",
                    unit="单",
                    precision=0,
                    filters=_filters(("failed_flag", FilterOperator.EQ, 1)),
                    **logistics,
                ),
            ),
            (
                "logistics_on_time_rate",
                _derived(
                    "logistics_on_time_rate",
                    "履约准时率",
                    "on_time_delivery_count / NULLIF(delivered_count, 0) * 100",
                    ["on_time_delivery_count", "delivered_count"],
                    description="准时配送单量占完成配送单量的比例",
                    unit="%",
                    precision=2,
                    **logistics,
                ),
            ),
            (
                "logistics_late_rate",
                _derived(
                    "logistics_late_rate",
                    "履约延迟率",
                    "late_delivery_count / NULLIF(delivered_count, 0) * 100",
                    ["late_delivery_count", "delivered_count"],
                    description="延迟配送单量占完成配送单量的比例",
                    unit="%",
                    precision=2,
                    **logistics,
                ),
            ),
            (
                "average_fulfillment_minutes",
                _atomic(
                    "average_fulfillment_minutes",
                    "平均履约时间",
                    "total_minutes",
                    MetricAggregation.AVG,
                    description="从下单到送达的平均履约分钟数",
                    owner="履约运营组",
                    unit="分钟",
                    precision=1,
                    additivity="non_additive",
                    filters=delivered_delivery,
                    **logistics,
                ),
            ),
            (
                "average_pick_minutes",
                _atomic(
                    "average_pick_minutes",
                    "平均拣货时间",
                    "pick_minutes",
                    MetricAggregation.AVG,
                    description="仓内完成拣货的平均分钟数",
                    owner="履约运营组",
                    unit="分钟",
                    precision=1,
                    additivity="non_additive",
                    filters=delivered_delivery,
                    **logistics,
                ),
            ),
            (
                "average_dispatch_wait_minutes",
                _atomic(
                    "average_dispatch_wait_minutes",
                    "平均待配送时间",
                    "dispatch_wait_minutes",
                    MetricAggregation.AVG,
                    description="订单出库后等待骑手接单的平均分钟数",
                    owner="履约运营组",
                    unit="分钟",
                    precision=1,
                    additivity="non_additive",
                    filters=delivered_delivery,
                    **logistics,
                ),
            ),
            (
                "average_travel_minutes",
                _atomic(
                    "average_travel_minutes",
                    "平均配送时间",
                    "travel_minutes",
                    MetricAggregation.AVG,
                    description="骑手从接单到送达的平均分钟数",
                    owner="履约运营组",
                    unit="分钟",
                    precision=1,
                    additivity="non_additive",
                    filters=delivered_delivery,
                    **logistics,
                ),
            ),
            (
                "delivery_cost",
                _atomic(
                    "delivery_cost",
                    "配送履约成本",
                    "delivery_cost_cents / 100.0",
                    MetricAggregation.SUM,
                    description="仓内作业和骑手配送产生的履约成本",
                    owner="履约运营组",
                    unit="元",
                    currency="CNY",
                    precision=2,
                    **logistics,
                ),
            ),
            (
                "delivery_cost_per_order",
                _derived(
                    "delivery_cost_per_order",
                    "单均履约成本",
                    "delivery_cost / NULLIF(delivered_count, 0)",
                    ["delivery_cost", "delivered_count"],
                    description="每笔完成配送订单的平均履约成本",
                    unit="元",
                    precision=2,
                    **logistics,
                ),
            ),
            (
                "deliveries_per_rider",
                _derived(
                    "deliveries_per_rider",
                    "骑手人均单量",
                    "delivery_count / NULLIF(active_rider_count, 0)",
                    ["delivery_count", "active_rider_count"],
                    description="每名活跃骑手的平均配送单量",
                    unit="单",
                    precision=2,
                    **logistics,
                ),
            ),
            (
                "average_delivery_distance",
                _atomic(
                    "average_delivery_distance",
                    "平均配送距离",
                    "distance_km",
                    MetricAggregation.AVG,
                    description="每笔配送的平均骑行或行驶距离",
                    owner="履约运营组",
                    unit="公里",
                    precision=2,
                    additivity="non_additive",
                    **logistics,
                ),
            ),
            (
                "average_package_weight",
                _atomic(
                    "average_package_weight",
                    "平均包裹重量",
                    "package_weight_kg",
                    MetricAggregation.AVG,
                    description="每笔配送包裹的平均重量",
                    owner="履约运营组",
                    unit="公斤",
                    precision=2,
                    additivity="non_additive",
                    **logistics,
                ),
            ),
        ]
    )

    supply: _MetricModelContext = {
        "model_id": "supply_chain",
        "time_dimension": "snapshot_date",
        "domain": "供应链",
    }
    metrics.extend(
        [
            (
                "active_sku_count",
                _atomic(
                    "active_sku_count",
                    "在架商品数",
                    "sku_id",
                    MetricAggregation.COUNT_DISTINCT,
                    description="统计范围内有库存或销量的 SKU 数量",
                    owner="商品供应链组",
                    unit="个",
                    precision=0,
                    additivity="non_additive",
                    **supply,
                ),
            ),
            (
                "active_supplier_count",
                _atomic(
                    "active_supplier_count",
                    "供应商数",
                    "supplier_id",
                    MetricAggregation.COUNT_DISTINCT,
                    description="参与供货的去重供应商数量",
                    owner="商品供应链组",
                    unit="家",
                    precision=0,
                    additivity="non_additive",
                    **supply,
                ),
            ),
            (
                "received_quantity",
                _atomic(
                    "received_quantity",
                    "采购到货件数",
                    "received_quantity",
                    MetricAggregation.SUM,
                    description="统计周期内实际到仓的商品件数",
                    owner="商品供应链组",
                    unit="件",
                    precision=0,
                    **supply,
                ),
            ),
            (
                "sold_quantity",
                _atomic(
                    "sold_quantity",
                    "供应链出库件数",
                    "sold_quantity",
                    MetricAggregation.SUM,
                    description="统计周期内从仓网售出的商品件数",
                    owner="商品供应链组",
                    unit="件",
                    precision=0,
                    **supply,
                ),
            ),
            (
                "inventory_quantity",
                _atomic(
                    "inventory_quantity",
                    "库存件数",
                    "on_hand_quantity",
                    MetricAggregation.SUM,
                    description="快照日期仓网在手库存件数",
                    owner="商品供应链组",
                    unit="件",
                    precision=0,
                    **supply,
                ),
            ),
            (
                "inventory_value",
                _atomic(
                    "inventory_value",
                    "库存金额",
                    "inventory_value_cents / 100.0",
                    MetricAggregation.SUM,
                    description="按进价计算的在手库存金额",
                    owner="商品供应链组",
                    unit="元",
                    currency="CNY",
                    precision=2,
                    **supply,
                ),
            ),
            (
                "purchase_amount",
                _atomic(
                    "purchase_amount",
                    "采购金额",
                    "purchase_amount_cents / 100.0",
                    MetricAggregation.SUM,
                    description="统计周期内的采购到货金额",
                    owner="商品供应链组",
                    unit="元",
                    currency="CNY",
                    precision=2,
                    **supply,
                ),
            ),
            (
                "average_purchase_price",
                _atomic(
                    "average_purchase_price",
                    "平均进价",
                    "purchase_price_cents / 100.0",
                    MetricAggregation.AVG,
                    description="SKU 平均采购进价",
                    owner="商品供应链组",
                    unit="元",
                    currency="CNY",
                    precision=2,
                    additivity="non_additive",
                    **supply,
                ),
            ),
            (
                "average_sale_price",
                _atomic(
                    "average_sale_price",
                    "平均售价",
                    "sale_price_cents / 100.0",
                    MetricAggregation.AVG,
                    description="SKU 平均销售标价",
                    owner="商品供应链组",
                    unit="元",
                    currency="CNY",
                    precision=2,
                    additivity="non_additive",
                    **supply,
                ),
            ),
            (
                "gross_markup_rate",
                _derived(
                    "gross_markup_rate",
                    "商品加价率",
                    "(average_sale_price - average_purchase_price) / "
                    "NULLIF(average_sale_price, 0) * 100",
                    ["average_sale_price", "average_purchase_price"],
                    description="售价与进价之间的平均加价比例",
                    unit="%",
                    precision=2,
                    **supply,
                ),
            ),
            (
                "waste_quantity",
                _atomic(
                    "waste_quantity",
                    "损耗件数",
                    "waste_quantity",
                    MetricAggregation.SUM,
                    description="过期、破损和品质不合格导致的损耗件数",
                    owner="商品供应链组",
                    unit="件",
                    precision=0,
                    **supply,
                ),
            ),
            (
                "waste_rate",
                _derived(
                    "waste_rate",
                    "库存损耗率",
                    "waste_quantity / NULLIF(received_quantity, 0) * 100",
                    ["waste_quantity", "received_quantity"],
                    description="损耗件数占采购到货件数的比例",
                    unit="%",
                    precision=2,
                    **supply,
                ),
            ),
            (
                "stockout_minutes",
                _atomic(
                    "stockout_minutes",
                    "缺货分钟数",
                    "stockout_minutes",
                    MetricAggregation.SUM,
                    description="SKU 在仓网处于不可售状态的总分钟数",
                    owner="商品供应链组",
                    unit="分钟",
                    precision=0,
                    **supply,
                ),
            ),
            (
                "supply_snapshot_count",
                _atomic(
                    "supply_snapshot_count",
                    "库存快照数",
                    "supply_snapshot_id",
                    MetricAggregation.COUNT,
                    description="SKU 与仓网组合的库存快照记录数",
                    owner="商品供应链组",
                    unit="条",
                    precision=0,
                    **supply,
                ),
            ),
            (
                "stockout_snapshot_count",
                _atomic(
                    "stockout_snapshot_count",
                    "缺货快照数",
                    "supply_snapshot_id",
                    MetricAggregation.COUNT,
                    description="发生缺货的库存快照记录数",
                    owner="商品供应链组",
                    unit="条",
                    precision=0,
                    filters=_filters(("stockout_minutes", FilterOperator.GT, 0)),
                    **supply,
                ),
            ),
            (
                "stockout_rate",
                _derived(
                    "stockout_rate",
                    "缺货快照率",
                    "stockout_snapshot_count / NULLIF(supply_snapshot_count, 0) * 100",
                    ["stockout_snapshot_count", "supply_snapshot_count"],
                    description="发生缺货的 SKU 仓网快照比例",
                    unit="%",
                    precision=2,
                    **supply,
                ),
            ),
            (
                "average_lead_time_days",
                _atomic(
                    "average_lead_time_days",
                    "平均补货周期",
                    "lead_time_days",
                    MetricAggregation.AVG,
                    description="供应商从下单到到货的平均天数",
                    owner="商品供应链组",
                    unit="天",
                    precision=1,
                    additivity="non_additive",
                    **supply,
                ),
            ),
            (
                "temperature_breach_count",
                _atomic(
                    "temperature_breach_count",
                    "温控异常次数",
                    "temperature_breach_count",
                    MetricAggregation.SUM,
                    description="冷链商品在仓储和运输中的温控异常次数",
                    owner="商品供应链组",
                    unit="次",
                    precision=0,
                    **supply,
                ),
            ),
            (
                "inventory_turnover_days",
                _derived(
                    "inventory_turnover_days",
                    "库存周转天数",
                    "inventory_quantity / NULLIF(sold_quantity, 0) * 28",
                    ["inventory_quantity", "sold_quantity"],
                    description="按 28 天统计周期折算的库存可售天数",
                    unit="天",
                    precision=1,
                    **supply,
                ),
            ),
        ]
    )
    return metrics

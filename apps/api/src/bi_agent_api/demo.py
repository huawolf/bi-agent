"""Synthetic O2O fresh-retail dataset for realistic BI validation."""

import csv
import tempfile
from collections.abc import Sequence
from datetime import date, datetime, time, timedelta
from functools import lru_cache
from pathlib import Path
from random import Random
from typing import Any
from zoneinfo import ZoneInfo

import duckdb
from bi_contracts import (
    DataType,
    DimensionDefinition,
    FilterExpr,
    FilterOperator,
    MetricAggregation,
    MetricCreateRequest,
    MetricDefinition,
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

_START_DATE = date(2026, 1, 1)
_END_DATE = date(2026, 12, 27)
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
    ("华东", "杭州", ("杭州滨江前置仓", "杭州西湖门店仓")),
    ("华东", "苏州", ("苏州工业园前置仓", "苏州姑苏门店仓")),
    ("华北", "北京", ("北京通州前置仓", "北京朝阳前置仓", "北京海淀门店仓")),
    ("华北", "天津", ("天津南开前置仓", "天津滨海中心仓")),
    ("华南", "深圳", ("深圳南山前置仓", "深圳福田门店仓")),
    ("华南", "广州", ("广州天河前置仓", "广州番禺中心仓")),
    ("华中", "武汉", ("武汉光谷前置仓", "武汉汉口门店仓")),
    ("华中", "长沙", ("长沙岳麓前置仓", "长沙雨花中心仓")),
    ("西南", "成都", ("成都高新前置仓", "成都锦江门店仓")),
    ("西南", "重庆", ("重庆渝北前置仓", "重庆九龙坡中心仓")),
    ("西北", "西安", ("西安雁塔前置仓", "西安高新区中心仓")),
    ("东北", "沈阳", ("沈阳和平前置仓", "沈阳浑南中心仓")),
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

_CATEGORY_SPECS = (
    ("新鲜水果", ("国产水果", "进口水果", "果切果盘"), 2400, 0.66, 0.8),
    ("时令蔬菜", ("叶菜豆类", "根茎菌菇", "净菜预制"), 1100, 0.62, 0.5),
    ("肉禽蛋品", ("猪肉牛肉", "禽类蛋品", "火锅肉卷"), 3900, 0.74, 0.7),
    ("海鲜水产", ("鲜活鱼虾", "冷冻海产", "刺身即食"), 6200, 0.76, 0.6),
    ("乳品烘焙", ("低温乳品", "常温乳品", "面包烘焙"), 2300, 0.70, 0.9),
    ("酒水饮料", ("饮用水", "果汁茶饮", "啤酒低度酒"), 1800, 0.68, 1.2),
    ("粮油调味", ("米面粮油", "厨房调味", "方便速食"), 2700, 0.72, 1.0),
    ("日用百货", ("清洁用品", "纸品湿巾", "厨房用品"), 2100, 0.65, 0.6),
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
    for index in range(720):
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
                "warehouse": warehouses[(index * 11) % len(warehouses)],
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
        daily_orders = 11 if is_holiday else 9 if is_weekend else 8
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


def demo_sales_rows() -> list[tuple[object, ...]]:
    """Return deterministic O2O order-item rows shared by demo databases."""
    return list(_build_demo_sales_rows())


def ensure_demo_database(database_path: Path) -> None:
    database_path.parent.mkdir(parents=True, exist_ok=True)
    with duckdb.connect(str(database_path)) as connection:
        connection.execute(_create_table_sql("sales_fact", temporary=False))
        existing_columns = tuple(
            str(row[0]) for row in connection.execute("DESCRIBE sales_fact").fetchall()
        )
        if existing_columns != DEMO_COLUMN_NAMES:
            connection.execute("DROP TABLE sales_fact")
            connection.execute(_create_table_sql("sales_fact", temporary=False))
        row_count = connection.execute("SELECT COUNT(*) FROM sales_fact").fetchone()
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
                csv.writer(temporary).writerows(demo_sales_rows())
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
    connection.execute(
        """
        CREATE OR REPLACE TABLE dim_customer AS
        SELECT
            customer_id,
            ANY_VALUE(city) AS home_city,
            ANY_VALUE(region) AS home_region,
            ANY_VALUE(warehouse_id) AS home_warehouse_id,
            ANY_VALUE(customer_segment) AS customer_segment,
            ANY_VALUE(household_type) AS household_type,
            ANY_VALUE(acquisition_channel) AS acquisition_channel
        FROM sales_fact
        GROUP BY customer_id
        """
    )
    connection.execute(
        """
        CREATE OR REPLACE TABLE dim_warehouse AS
        SELECT
            warehouse_id,
            warehouse_name,
            ANY_VALUE(region) AS region,
            ANY_VALUE(city) AS city,
            CASE
                WHEN warehouse_name LIKE '%门店仓%' THEN '门店仓'
                WHEN warehouse_name LIKE '%中心仓%' THEN '中心仓'
                ELSE '前置仓'
            END AS warehouse_type
        FROM sales_fact
        GROUP BY warehouse_id, warehouse_name
        """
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


def _create_table_sql(name: str, *, temporary: bool) -> str:
    prefix = "CREATE TEMPORARY TABLE" if temporary else "CREATE TABLE IF NOT EXISTS"
    suffix = "" if temporary else ""
    columns = ", ".join(
        f"{column} {_COLUMN_TYPES[column]}" for column in DEMO_COLUMN_NAMES
    )
    return f"{prefix} {name} ({columns}){suffix}"


def ensure_demo_catalog(catalog: SemanticCatalog) -> None:
    desired_model = _commerce_model()
    try:
        current_model = catalog.get_model("commerce")
    except NotFoundError:
        catalog.publish_model(desired_model, published_by="demo")
    else:
        if current_model.definition != desired_model:
            catalog.publish_model(desired_model, published_by="demo")

    for metric_id, definition in _demo_metric_definitions():
        try:
            catalog.get_metric(metric_id)
        except NotFoundError:
            _create_and_publish(catalog, metric_id, definition)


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
    return DimensionDefinition(
        name=name,
        expression=expression or name,
        data_type=data_type,
        description=description,
        synonyms=synonyms or [],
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
            _dimension("channel", description="销售渠道", synonyms=["订单渠道"]),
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


def _atomic(
    metric_id: str,
    name: str,
    expression: str,
    aggregation: MetricAggregation,
    *,
    description: str,
    owner: str = "BI 数据团队",
    unit: str | None = None,
    currency: str | None = None,
    precision: int | None = None,
    additivity: str = "additive",
    filters: list[FilterExpr] | None = None,
    domain: str = "O2O 生鲜零售",
) -> MetricDefinition:
    return MetricDefinition(
        model_id="commerce",
        name=name,
        display_name=name,
        description=description,
        formula_description=description,
        aggregation=aggregation,
        expression=expression,
        filters=filters or [],
        time_dimension="order_date",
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
    unit: str | None = None,
    precision: int | None = None,
) -> MetricDefinition:
    return MetricDefinition(
        model_id="commerce",
        name=name,
        display_name=name,
        description=description,
        formula_description=description,
        metric_type=MetricType.DERIVED,
        expression=expression,
        base_metrics=[MetricRef(metric_id=item) for item in base_metrics],
        time_dimension="order_date",
        timezone="Asia/Shanghai",
        unit=unit,
        owner="BI 数据团队",
        approver="数据管理员",
        domain="O2O 生鲜零售",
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
    return metrics

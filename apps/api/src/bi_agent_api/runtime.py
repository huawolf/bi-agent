"""Composition root for domain services used by API and workers."""

from dataclasses import dataclass
from datetime import datetime, timezone

from bi_agent import (
    ChatService,
    DeterministicQuestionPlanner,
    QuestionPlanner,
    RobotRuntime,
)
from bi_analysis import AnalysisService, ReportService
from bi_catalog import CatalogService, WarehouseService
from bi_contracts import (
    AccessCapability,
    AccessGrantEffect,
    AccessGroupCreateRequest,
    AccessGroupMemberCreateRequest,
    AccessSubjectType,
    ConflictError,
    DashboardAudience,
    DashboardCreateRequest,
    DashboardPublishRequest,
    DashboardVisibility,
    DashboardWidget,
    DataAccessGrantCreateRequest,
    DataProductCreateRequest,
    DataProductDefinition,
    DataProductPublishRequest,
    DataProductStatus,
    KnowledgeDocumentCreateRequest,
    LineageEdge,
    LineageEvidenceType,
    PolicyEffect,
    PolicyResourceType,
    Principal,
    ResourcePolicyCreateRequest,
    ResourceReference,
    RobotCapability,
    RobotCreateRequest,
    RobotDefinition,
    SavedView,
    SaveViewRequest,
)
from bi_governance import GovernanceService
from bi_knowledge import KnowledgeService
from bi_lineage import LineageService
from bi_platform import AuthService, LlmConnection, PlatformSettingsService
from bi_products import DataProductService, RobotService
from bi_query import (
    ClickHouseExecutor,
    DuckDBExecutor,
    PostgresExecutor,
    QueryExecutor,
    QueryService,
)
from bi_query.storage import QueryRunStore
from bi_semantic import SemanticCatalog, SemanticCompiler
from bi_visual import (
    ChartBuilder,
    CustomDashboardService,
    DashboardService,
    PersonalDashboardSettingsService,
    SavedViewService,
)
from sqlalchemy import Engine, create_engine

from bi_agent_api.demo import ensure_demo_catalog, ensure_demo_database
from bi_agent_api.embedding_runtime import ConfiguredEmbeddingProvider
from bi_agent_api.planner_runtime import ConfiguredQuestionPlanner
from bi_agent_api.settings import Settings


@dataclass
class Runtime:
    settings: Settings
    engine: Engine
    catalog_service: CatalogService
    semantic_catalog: SemanticCatalog
    warehouse_service: WarehouseService
    governance_service: GovernanceService
    auth_service: AuthService
    platform_settings_service: PlatformSettingsService
    lineage_service: LineageService
    query_service: QueryService
    query_run_store: QueryRunStore
    saved_view_service: SavedViewService
    dashboard_service: DashboardService
    custom_dashboard_service: CustomDashboardService
    personal_dashboard_settings_service: PersonalDashboardSettingsService
    knowledge_service: KnowledgeService
    analysis_service: AnalysisService
    report_service: ReportService
    product_service: DataProductService
    robot_service: RobotService
    robot_runtime: RobotRuntime
    chat_service: ChatService

    def close(self) -> None:
        self.query_service.close()
        self.engine.dispose()


@dataclass(frozen=True)
class _QueryBackend:
    dialect: str
    executor: QueryExecutor
    source_snapshot: str


def build_runtime(
    settings: Settings,
    planner: QuestionPlanner | None = None,
) -> Runtime:
    _ensure_sqlite_parent(settings.control_database_url)
    engine = create_engine(settings.control_database_url)
    demo_planner = DeterministicQuestionPlanner()

    catalog_service = CatalogService(engine)
    semantic_catalog = SemanticCatalog(engine)
    warehouse_service = WarehouseService(engine)
    auth_service = AuthService(
        engine,
        token_secret=settings.auth_secret,
        token_ttl_seconds=settings.auth_token_ttl_seconds,
    )
    platform_settings_service = PlatformSettingsService(
        engine,
        secret=settings.platform_secret or settings.auth_secret,
    )
    governance_service = GovernanceService(
        engine,
        dimension_resolver=semantic_catalog.resolve_dimension_id,
    )
    lineage_service = LineageService(engine)
    saved_view_service = SavedViewService(engine)
    dashboard_service = DashboardService(engine)
    personal_dashboard_settings_service = PersonalDashboardSettingsService(engine)
    custom_dashboard_service = CustomDashboardService(
        dashboard_service,
        saved_view_service,
        governance_service,
    )
    bootstrap_connection = None
    if settings.llm_base_url and settings.llm_model:
        bootstrap_connection = LlmConnection(
            endpoint=settings.llm_base_url,
            model=settings.llm_model,
            api_key=settings.llm_api_key,
            timeout_seconds=settings.llm_timeout_seconds,
        )
    embedding_provider = ConfiguredEmbeddingProvider(
        settings_service=platform_settings_service,
        tenant_id="platform",
        bootstrap_connection=bootstrap_connection,
        fallback_api_key=settings.llm_api_key,
        base_url=settings.embedding_base_url,
        model=settings.embedding_model,
        revision=settings.embedding_revision,
        dimension=settings.embedding_dimension,
        timeout_seconds=settings.embedding_timeout_seconds,
        batch_size=settings.embedding_batch_size,
        max_concurrency=settings.embedding_max_concurrency,
    )
    knowledge_service = KnowledgeService(
        engine,
        embedding_provider=embedding_provider,
    )
    product_service = DataProductService(engine)
    robot_service = RobotService(engine)

    query_backend = _build_query_backend(settings)
    bootstrap_demo = (
        settings.bootstrap_demo
        and settings.analytics_backend.strip().lower() == "duckdb"
    )

    if bootstrap_demo:
        ensure_demo_database(settings.duckdb_path)
        catalog_service.register_duckdb(
            "commerce",
            "电商演示库",
            settings.duckdb_path,
        )
        catalog_service.sync("commerce")
        ensure_demo_catalog(semantic_catalog)

    compiler = SemanticCompiler(semantic_catalog, dialect=query_backend.dialect)
    query_run_store = QueryRunStore(engine)
    query_service = QueryService(
        compiler=compiler,
        executor=query_backend.executor,
        store=query_run_store,
        source_snapshot=query_backend.source_snapshot,
        policy_controller=governance_service,
    )
    analysis_service = AnalysisService(query_service, semantic_catalog)
    report_service = ReportService(engine, analysis_service)
    chart_builder = ChartBuilder()
    configured_planner: ConfiguredQuestionPlanner | None = None
    if planner is not None:
        chat_planner: QuestionPlanner = planner
    else:
        configured_planner = ConfiguredQuestionPlanner(
            semantic_catalog=semantic_catalog,
            settings_service=platform_settings_service,
            bootstrap_connection=bootstrap_connection,
            tenant_id="platform",
            embedding_provider=embedding_provider,
            retrieval_engine=engine,
            governance_service=governance_service,
        )
        chat_planner = configured_planner
    chat_service = ChatService(
        engine=engine,
        semantic_catalog=semantic_catalog,
        query_service=query_service,
        saved_views=saved_view_service,
        planner=chat_planner,
        chart_builder=chart_builder,
        knowledge_service=knowledge_service,
        analysis_service=analysis_service,
        report_service=report_service,
        on_view_saved=lineage_service.record_saved_view,
        availability_provider=(
            configured_planner.availability if configured_planner is not None else None
        ),
    )
    robot_runtime = RobotRuntime(
        chat_service=chat_service,
        analysis_service=analysis_service,
        report_service=report_service,
        knowledge_service=knowledge_service,
    )

    if bootstrap_demo:
        _seed_auth(auth_service, settings.demo_password)
        _seed_governance(governance_service, semantic_catalog)
        _seed_access_controls(governance_service, semantic_catalog)
        _seed_lineage(
            lineage_service,
            catalog_service,
            semantic_catalog,
        )
        _seed_knowledge(knowledge_service)
        demo_view = _seed_workspace_and_dashboard(
            planner=demo_planner,
            query_service=query_service,
            saved_view_service=saved_view_service,
            dashboard_service=dashboard_service,
            lineage_service=lineage_service,
            chart_builder=chart_builder,
        )
        _seed_custom_dashboards(
            saved_view_service=saved_view_service,
            dashboard_service=dashboard_service,
            lineage_service=lineage_service,
        )
        _seed_products_and_robots(
            planner=demo_planner,
            product_service=product_service,
            robot_service=robot_service,
            lineage_service=lineage_service,
            dashboard_id=("commerce_overview" if demo_view is not None else None),
        )

    return Runtime(
        settings=settings,
        engine=engine,
        catalog_service=catalog_service,
        semantic_catalog=semantic_catalog,
        warehouse_service=warehouse_service,
        governance_service=governance_service,
        auth_service=auth_service,
        platform_settings_service=platform_settings_service,
        lineage_service=lineage_service,
        query_service=query_service,
        query_run_store=query_run_store,
        saved_view_service=saved_view_service,
        dashboard_service=dashboard_service,
        custom_dashboard_service=custom_dashboard_service,
        personal_dashboard_settings_service=personal_dashboard_settings_service,
        knowledge_service=knowledge_service,
        analysis_service=analysis_service,
        report_service=report_service,
        product_service=product_service,
        robot_service=robot_service,
        robot_runtime=robot_runtime,
        chat_service=chat_service,
    )


def _build_query_backend(settings: Settings) -> _QueryBackend:
    backend = settings.analytics_backend.strip().lower()
    if backend == "duckdb":
        return _QueryBackend(
            dialect="duckdb",
            executor=DuckDBExecutor(settings.duckdb_path),
            source_snapshot=f"duckdb:{settings.duckdb_path.name}",
        )
    if backend == "postgres":
        if not settings.postgres_dsn:
            raise ValueError(
                "BI_POSTGRES_DSN is required when BI_ANALYTICS_BACKEND=postgres"
            )
        postgres_executor = PostgresExecutor(
            settings.postgres_dsn,
            query_timeout_seconds=settings.analytics_query_timeout_seconds,
            connect_timeout_seconds=settings.analytics_connect_timeout_seconds,
        )
        return _QueryBackend(
            dialect="postgres",
            executor=postgres_executor,
            source_snapshot=postgres_executor.source_snapshot,
        )
    if backend == "clickhouse":
        if not settings.clickhouse_dsn:
            raise ValueError(
                "BI_CLICKHOUSE_DSN is required when BI_ANALYTICS_BACKEND=clickhouse"
            )
        clickhouse_executor = ClickHouseExecutor(
            settings.clickhouse_dsn,
            query_timeout_seconds=settings.analytics_query_timeout_seconds,
            connect_timeout_seconds=settings.analytics_connect_timeout_seconds,
        )
        return _QueryBackend(
            dialect="clickhouse",
            executor=clickhouse_executor,
            source_snapshot=clickhouse_executor.source_snapshot,
        )
    raise ValueError(
        "BI_ANALYTICS_BACKEND must be one of: duckdb, postgres, clickhouse"
    )


def _seed_auth(auth_service: AuthService, demo_password: str) -> None:
    accounts = [
        (
            "portal@bi-agent.local",
            "分析门户演示管理员",
            ["admin", "analyst"],
        ),
        ("ops-east@bi-agent.local", "华东经营运营", ["business_user"]),
        ("marketing@bi-agent.local", "营销增长分析师", ["business_user"]),
        ("logistics@bi-agent.local", "履约运营专员", ["business_user"]),
        ("supply@bi-agent.local", "商品供应链专员", ["business_user"]),
        ("regional-viewer@bi-agent.local", "区域经营观察员", ["business_user"]),
    ]
    for user_id, display_name, roles in accounts:
        try:
            auth_service.create_user(
                user_id=user_id,
                password=demo_password,
                roles=roles,
                display_name=display_name,
            )
        except ConflictError:
            continue


def _seed_governance(
    service: GovernanceService,
    semantic_catalog: SemanticCatalog,
) -> None:
    existing = {
        (policy.resource_type, policy.resource_id, policy.role)
        for policy in service.list_resource_policies()
    }
    models = semantic_catalog.list_models()
    resources = [
        *(
            (PolicyResourceType.SEMANTIC_MODEL, model.definition.model_id)
            for model in models
        ),
        *(
            (PolicyResourceType.METRIC, metric.metric_id)
            for metric in semantic_catalog.list_metrics()
        ),
        *(
            (PolicyResourceType.DIMENSION, dimension.resource_id)
            for model in models
            for dimension in model.definition.dimensions
        ),
    ]
    resources = list(dict.fromkeys(resources))
    for resource_type, resource_id in resources:
        for role in ("admin", "analyst", "operator"):
            if (resource_type, resource_id, role) in existing:
                continue
            service.create_resource_policy(
                ResourcePolicyCreateRequest(
                    name=f"Demo access {resource_type.value}:{resource_id} for {role}",
                    resource_type=resource_type,
                    resource_id=resource_id,
                    role=role,
                    effect=PolicyEffect.ALLOW,
                )
            )


def _seed_access_controls(
    service: GovernanceService,
    semantic_catalog: SemanticCatalog,
) -> None:
    groups = [
        (
            "east_operations",
            "华东经营组",
            "负责华东日常经营分析，可查看收入、毛利及跨域概况",
        ),
        (
            "marketing_growth",
            "营销增长组",
            "负责投放、访客、转化和营销活动分析",
        ),
        (
            "fulfillment_operations",
            "履约运营组",
            "负责前置仓、骑手、配送时效与履约成本分析",
        ),
        (
            "supply_chain_operations",
            "商品供应链组",
            "负责商品、采购、库存、损耗与补货分析",
        ),
        (
            "regional_viewers",
            "区域经营观察组",
            "跨业务域查看有限的核心指标，用于演示最小权限访问",
        ),
    ]
    for group_id, name, description in groups:
        try:
            service.create_group(
                AccessGroupCreateRequest(
                    group_id=group_id,
                    name=name,
                    description=description,
                ),
                tenant_id="default",
            )
        except ConflictError:
            continue

    memberships = {
        "east_operations": [
            "ops-east@bi-agent.local",
            "regional-viewer@bi-agent.local",
        ],
        "marketing_growth": [
            "marketing@bi-agent.local",
            "regional-viewer@bi-agent.local",
        ],
        "fulfillment_operations": [
            "logistics@bi-agent.local",
            "ops-east@bi-agent.local",
        ],
        "supply_chain_operations": ["supply@bi-agent.local", "ops-east@bi-agent.local"],
        "regional_viewers": ["regional-viewer@bi-agent.local"],
    }
    for group_id, user_ids in memberships.items():
        for user_id in user_ids:
            service.add_group_member(
                group_id,
                AccessGroupMemberCreateRequest(user_id=user_id),
                tenant_id="default",
            )

    existing_grants = {
        (
            grant.subject_type.value,
            grant.subject_id,
            grant.resource_type.value,
            grant.resource_id,
            grant.capability.value,
            grant.effect.value,
        )
        for grant in service.list_access_grants(tenant_id="default")
    }

    def grant(
        subject_type: AccessSubjectType,
        subject_id: str,
        resource_type: PolicyResourceType,
        resource_id: str,
        *,
        effect: AccessGrantEffect = AccessGrantEffect.ALLOW,
        expires_at: datetime | None = None,
    ) -> None:
        key = (
            subject_type.value,
            subject_id,
            resource_type.value,
            resource_id,
            AccessCapability.USE.value,
            effect.value,
        )
        if key in existing_grants:
            return
        service.create_access_grant(
            DataAccessGrantCreateRequest(
                subject_type=subject_type,
                subject_id=subject_id,
                resource_type=resource_type,
                resource_id=resource_id,
                capability=AccessCapability.USE,
                effect=effect,
                expires_at=expires_at,
            ),
            tenant_id="default",
            created_by="demo",
        )
        existing_grants.add(key)

    group_grants: dict[str, dict[PolicyResourceType, list[str]]] = {
        "east_operations": {
            PolicyResourceType.SEMANTIC_MODEL: ["commerce"],
            PolicyResourceType.METRIC: [
                "net_revenue",
                "gmv",
                "order_count",
                "average_order_value",
                "gross_profit",
                "gross_margin_rate",
                "inventory_value",
                "logistics_on_time_rate",
            ],
            PolicyResourceType.DIMENSION: [
                "order_date",
                "channel",
                "region",
                "city",
                "warehouse",
                "customer_segment",
                "product_category",
            ],
        },
        "marketing_growth": {
            PolicyResourceType.SEMANTIC_MODEL: ["marketing"],
            PolicyResourceType.METRIC: [
                "visitor_count",
                "new_visitor_count",
                "new_visitor_rate",
                "session_count",
                "page_view_count",
                "registration_count",
                "marketing_order_count",
                "marketing_average_order_value",
                "marketing_gmv",
                "marketing_conversion_rate",
                "ad_spend",
                "marketing_roi",
            ],
            PolicyResourceType.DIMENSION: [
                "stat_date",
                "city",
                "channel",
                "campaign_type",
                "device_platform",
                "placement",
                "audience_type",
            ],
        },
        "fulfillment_operations": {
            PolicyResourceType.SEMANTIC_MODEL: ["logistics"],
            PolicyResourceType.METRIC: [
                "active_warehouse_count",
                "active_rider_count",
                "delivery_count",
                "average_fulfillment_minutes",
                "average_pick_minutes",
                "average_dispatch_wait_minutes",
                "average_travel_minutes",
                "delivery_cost_per_order",
                "logistics_on_time_rate",
                "logistics_late_rate",
            ],
            PolicyResourceType.DIMENSION: [
                "order_date",
                "city",
                "warehouse",
                "rider_type",
                "vehicle_type",
                "shift_name",
                "weather",
            ],
        },
        "supply_chain_operations": {
            PolicyResourceType.SEMANTIC_MODEL: ["supply_chain"],
            PolicyResourceType.METRIC: [
                "active_sku_count",
                "active_supplier_count",
                "purchase_amount",
                "inventory_quantity",
                "inventory_value",
                "average_purchase_price",
                "average_sale_price",
                "gross_markup_rate",
                "waste_rate",
                "stockout_rate",
                "average_lead_time_days",
                "inventory_turnover_days",
            ],
            PolicyResourceType.DIMENSION: [
                "snapshot_date",
                "city",
                "warehouse",
                "product_category",
                "subcategory",
                "sku_name",
                "supplier_name",
                "sourcing_type",
            ],
        },
        "regional_viewers": {
            PolicyResourceType.SEMANTIC_MODEL: [
                "commerce",
                "marketing",
                "logistics",
                "supply_chain",
            ],
            PolicyResourceType.METRIC: [
                "net_revenue",
                "order_count",
                "average_order_value",
                "gross_margin_rate",
                "marketing_gmv",
                "marketing_conversion_rate",
                "logistics_on_time_rate",
                "average_fulfillment_minutes",
                "inventory_value",
                "waste_rate",
            ],
            PolicyResourceType.DIMENSION: [
                "channel",
                "city",
                "warehouse",
                "product_category",
                "campaign_type",
            ],
        },
    }
    model_ids = {model.definition.model_id for model in semantic_catalog.list_models()}
    metric_ids = {metric.metric_id for metric in semantic_catalog.list_metrics()}
    dimension_ids = {
        dimension.resource_id
        for model in semantic_catalog.list_models()
        for dimension in model.definition.dimensions
    }
    known_resources = {
        PolicyResourceType.SEMANTIC_MODEL: model_ids,
        PolicyResourceType.METRIC: metric_ids,
        PolicyResourceType.DIMENSION: dimension_ids,
    }
    for group_id, resources in group_grants.items():
        for resource_type, resource_ids in resources.items():
            for resource_id in resource_ids:
                if resource_id in known_resources[resource_type]:
                    grant(
                        AccessSubjectType.GROUP,
                        group_id,
                        resource_type,
                        resource_id,
                    )

    grant(
        AccessSubjectType.USER,
        "ops-east@bi-agent.local",
        PolicyResourceType.METRIC,
        "waste_rate",
    )
    grant(
        AccessSubjectType.USER,
        "regional-viewer@bi-agent.local",
        PolicyResourceType.METRIC,
        "page_view_count",
        expires_at=datetime(2027, 12, 31, tzinfo=timezone.utc),
    )
    grant(
        AccessSubjectType.USER,
        "regional-viewer@bi-agent.local",
        PolicyResourceType.METRIC,
        "gross_margin_rate",
        effect=AccessGrantEffect.DENY,
    )


def _seed_lineage(
    lineage: LineageService,
    catalog: CatalogService,
    semantic_catalog: SemanticCatalog,
) -> None:
    source = catalog.get_data_source("commerce")
    snapshot = catalog.get_snapshot(source.data_source_id)
    lineage.record_catalog_snapshot(source, snapshot)
    lineage.add_edge(
        LineageEdge(
            source_id="table:sales_fact",
            target_id="table:fact_order",
            evidence_type=LineageEvidenceType.SQL_PARSED,
            evidence="demo_materialization:fact_order",
        )
    )
    for model in semantic_catalog.list_models():
        lineage.record_semantic_model(model)
    for metric in semantic_catalog.list_metrics():
        lineage.record_metric(metric)


def _seed_knowledge(service: KnowledgeService) -> None:
    existing = {document.title: document for document in service.list_documents()}
    documents = [
        KnowledgeDocumentCreateRequest(
            title="净收入指标口径",
            content=(
                "净收入等于支付金额减去退款金额。这里的支付金额对应有效订单的实收金额，"
                "仅统计状态为 completed 或 refunded 且 payment_status 为 paid 的订单，"
                "金额单位为人民币元。净收入是派生指标，依赖 paid_revenue 和 "
                "refund_amount 两个已发布原子指标。"
            ),
            domain="commerce",
            tags=["净收入", "指标口径"],
            source_ref="metric:net_revenue",
            version="3",
        ),
        KnowledgeDocumentCreateRequest(
            title="销售额、成交额与订单金额口径说明",
            content=(
                "销售额、成交额和订单金额是业务口语，不是唯一的已发布指标名。"
                "下单 GMV 等于有效订单商品标价成交总额，未扣优惠。"
                "实收金额等于有效订单支付并扣除优惠后的金额，包含配送与包装费用。"
                "净收入等于实收金额减去退款金额。"
                "因此，成交额和订单金额可能分别指向下单 GMV、实收金额或净收入，"
                "查询前必须按业务确认统计范围、订单状态、优惠和退款处理方式。"
            ),
            domain="commerce",
            tags=[
                "销售额",
                "成交额",
                "订单金额",
                "GMV",
                "实收金额",
                "净收入",
                "指标口径",
            ],
            source_ref="metric:gmv,paid_revenue,net_revenue",
            version="1",
        ),
        KnowledgeDocumentCreateRequest(
            title="O2O 生鲜经营指标说明",
            content=(
                "示例数据分为销售、营销、物流和供应链四个语义模型，共发布 92 个指标。"
                "销售域覆盖 GMV、实收金额、退款金额、净收入、商品成本、毛利额、毛利率、"
                "客单价、综合优惠率、贡献毛利、取消率、退款率、复购率和客诉率。"
                "营销域覆盖访客、浏览、点击、注册、营销订单、营销 GMV、订单均价、"
                "访问转化率、投放费用、单次点击成本、获客成本和营销 ROI。"
                "物流域覆盖前置仓数、骑手数、配送单量、履约时间、准时率、延迟率、"
                "异常率、履约成本和骑手人效。供应链域覆盖商品数、供应商数、采购、"
                "库存、进价、售价、加价率、损耗率、缺货率、补货周期和周转天数。"
                "比率指标均由已发布原子指标通过公式派生，查询时必须经过语义编译和权限校验。"
            ),
            domain="commerce",
            tags=["GMV", "毛利率", "履约", "营销", "指标"],
            source_ref="model:commerce",
            version="4",
        ),
        KnowledgeDocumentCreateRequest(
            title="O2O 生鲜经营维度说明",
            content=(
                "销售渠道包括线上、门店、分销和第三方外卖。履约网络覆盖华东、华北、"
                "华南、华中、西南、西北和东北，并细分到北京、上海、深圳等城市以及前置仓、"
                "门店仓和中心仓，共 21 个城市、63 个前置仓。商品包含新鲜水果、"
                "时令蔬菜、肉禽蛋品、海鲜水产、乳品烘焙、酒水饮料、粮油调味、"
                "休闲零食、冷冻食品和"
                "日用百货十个一级品类及 40 个二级品类，共 120 个 SKU。"
                "客户可按新客、普通会员、银卡、金卡、黑金以及家庭结构、获客渠道分析。"
                "营销和履约维度包括活动类型、优惠券类型、支付方式、配送时段、天气、"
                "节假日、履约状态、骑手类型、交通工具、班次、设备平台、供应商和采购模式。"
            ),
            domain="commerce",
            tags=["渠道", "城市", "前置仓", "品类", "SKU", "客户分层", "履约"],
            source_ref="model:commerce",
            version="4",
        ),
        KnowledgeDocumentCreateRequest(
            title="合成 O2O 示例数据集说明",
            content=(
                "sales_fact 为订单商品明细粒度，每行代表一个订单中的一件 SKU。"
                "订单级指标使用 COUNT DISTINCT order_id 或 customer_id，数量和金额指标"
                "可按 order_id 去重后避免重复计算。数据为确定性合成数据，覆盖"
                "2026-01-01 至 2026-12-27，包含 23,639 行销售明细、8,714 个订单、"
                "3,000 个客户、"
                "63 个前置仓、120 个 SKU、13,288 行营销事实、8,714 行配送事实和"
                "29,484 行供应链快照。"
                "可用于权限、口径、时间趋势、维度下钻、异常和定制看板测试。"
            ),
            domain="commerce",
            tags=["数据集", "sales_fact", "测试"],
            source_ref="dataset:commerce",
            version="4",
        ),
    ]
    for document in documents:
        stored = existing.get(document.title)
        if stored is None:
            service.create_document(document)
        elif stored.version != document.version:
            service.replace_document(stored.document_id, document)


def _seed_workspace_and_dashboard(
    *,
    planner: DeterministicQuestionPlanner,
    query_service: QueryService,
    saved_view_service: SavedViewService,
    dashboard_service: DashboardService,
    lineage_service: LineageService,
    chart_builder: ChartBuilder,
) -> SavedView | None:
    if saved_view_service.list():
        return None
    principal = Principal(
        user_id="portal@bi-agent.local",
        roles=["analyst"],
    )
    seeds = [
        (
            "按渠道查看上周净收入",
            {"net_revenue": "净收入", "channel": "销售渠道"},
            "按销售渠道观察净收入贡献",
        ),
        (
            "按城市查看上周毛利率",
            {"gross_margin_rate": "毛利率", "city": "履约城市"},
            "比较不同城市的商品毛利表现",
        ),
        (
            "查看最近7天有效订单数趋势",
            {"paid_order_count": "有效订单数", "order_date": "日期"},
            "跟踪近期有效订单规模变化",
        ),
        (
            "按品类查看上周准时率",
            {"on_time_rate": "准时履约率", "product_category": "商品品类"},
            "识别履约体验较弱的商品品类",
        ),
        (
            "查看最近7天每天用户数趋势",
            {"visitor_count": "用户数", "stat_date": "日期"},
            "跟踪营销触达用户规模变化",
        ),
        (
            "按活动类型查看上周营销GMV",
            {"marketing_gmv": "营销 GMV", "campaign_type": "活动类型"},
            "比较不同营销活动带来的 GMV",
        ),
        (
            "按仓库查看上周平均履约时间",
            {
                "average_fulfillment_minutes": "平均履约时间",
                "warehouse": "履约仓",
            },
            "识别履约时长较高的仓网节点",
        ),
        (
            "按城市查看上周配送准时率",
            {"logistics_on_time_rate": "履约准时率", "city": "城市"},
            "比较各城市配送准时表现",
        ),
        (
            "按品类查看上周损耗率",
            {"waste_rate": "库存损耗率", "product_category": "商品品类"},
            "识别损耗压力较大的商品品类",
        ),
        (
            "按仓库查看上周库存金额",
            {"inventory_value": "库存金额", "warehouse": "仓网节点"},
            "查看各履约仓在手库存金额",
        ),
    ]
    views: list[SavedView] = []
    for question, labels, description in seeds:
        spec = planner.plan(question)
        result = query_service.execute(
            spec,
            requested_by=principal.user_id,
            principal=principal,
        )
        chart = chart_builder.build(
            spec,
            result,
            metric_labels=labels,
        )
        view = saved_view_service.save(
            SaveViewRequest(
                name=chart.title,
                description=description,
                query_spec=spec,
                chart_spec=chart,
                query_run_id=result.query_run_id,
            ),
            owner=principal.user_id,
            metric_versions=result.metric_versions,
        )
        lineage_service.record_saved_view(view)
        views.append(view)
    dashboard = dashboard_service.create(
        DashboardCreateRequest(
            dashboard_id="commerce_overview",
            name="O2O 经营驾驶舱",
            description="覆盖收入、毛利、订单与履约体验的合成经营看板",
            visibility=DashboardVisibility.TENANT,
            widgets=[
                DashboardWidget(
                    view_id=view.view_id,
                    title=view.name,
                    column=(index % 2) * 6,
                    row=(index // 2) * 5,
                    width=6,
                    height=5,
                )
                for index, view in enumerate(views)
            ],
        ),
        owner=principal.user_id,
        tenant_id="default",
    )
    published = dashboard_service.publish(
        dashboard.dashboard_id,
        DashboardPublishRequest(published_by="demo"),
    )
    lineage_service.record_dashboard(published)
    return views[0]


def _seed_custom_dashboards(
    *,
    saved_view_service: SavedViewService,
    dashboard_service: DashboardService,
    lineage_service: LineageService,
) -> None:
    """Seed team dashboards after the reusable demo views are available."""
    views_by_metric: dict[str, SavedView] = {}
    for view in saved_view_service.list():
        for metric in view.query_spec.metrics:
            views_by_metric.setdefault(metric.metric_id, view)

    existing_ids = {
        dashboard.dashboard_id
        for dashboard in dashboard_service.list_latest(tenant_id="default")
    }
    seeds = [
        (
            "east_operations_custom",
            "华东经营定制看板",
            "华东经营组共享的收入与毛利看板",
            "团队定制",
            "ops-east@bi-agent.local",
            DashboardVisibility.RESTRICTED,
            [DashboardAudience(subject_type="group", subject_id="east_operations")],
            ["net_revenue", "gross_margin_rate"],
        ),
        (
            "marketing_growth_custom",
            "营销增长定制看板",
            "覆盖用户触达、活动 GMV 与渠道增长的共享看板",
            "团队定制",
            "marketing@bi-agent.local",
            DashboardVisibility.TENANT,
            [],
            ["visitor_count", "marketing_gmv"],
        ),
        (
            "fulfillment_operations_custom",
            "履约运营定制看板",
            "履约运营组共享的仓网时效与准时率看板",
            "团队定制",
            "logistics@bi-agent.local",
            DashboardVisibility.RESTRICTED,
            [
                DashboardAudience(
                    subject_type="group", subject_id="fulfillment_operations"
                )
            ],
            ["average_fulfillment_minutes", "logistics_on_time_rate"],
        ),
        (
            "supply_chain_custom",
            "商品供应链定制看板",
            "商品供应链组共享的库存与损耗看板",
            "团队定制",
            "supply@bi-agent.local",
            DashboardVisibility.RESTRICTED,
            [
                DashboardAudience(
                    subject_type="group", subject_id="supply_chain_operations"
                )
            ],
            ["inventory_value", "waste_rate"],
        ),
    ]

    for (
        dashboard_id,
        name,
        description,
        folder,
        owner,
        visibility,
        audiences,
        metric_ids,
    ) in seeds:
        if dashboard_id in existing_ids:
            continue
        selected_views = [views_by_metric.get(metric_id) for metric_id in metric_ids]
        if any(view is None for view in selected_views):
            continue
        dashboard = dashboard_service.create(
            DashboardCreateRequest(
                dashboard_id=dashboard_id,
                name=name,
                description=description,
                folder=folder,
                visibility=visibility,
                audiences=audiences,
                widgets=[
                    DashboardWidget(
                        view_id=view.view_id,
                        title=view.name,
                        column=index * 6,
                        row=0,
                        width=6,
                        height=6,
                    )
                    for index, view in enumerate(selected_views)
                    if view is not None
                ],
            ),
            owner=owner,
            tenant_id="default",
        )
        published = dashboard_service.publish(
            dashboard.dashboard_id,
            DashboardPublishRequest(published_by="demo"),
        )
        lineage_service.record_dashboard(published)


def _seed_products_and_robots(
    *,
    planner: DeterministicQuestionPlanner,
    product_service: DataProductService,
    robot_service: RobotService,
    lineage_service: LineageService,
    dashboard_id: str | None,
) -> None:
    if robot_service.list():
        return
    query_spec = planner.plan("按渠道查看上周净收入")
    comparison = planner.plan_comparison("为什么上周净收入变化")
    robot_definitions = [
        (
            "weekly_revenue_query",
            RobotDefinition(
                name="周度净收入查询",
                description="按渠道获取上周净收入",
                capability=RobotCapability.QUERY,
                instruction="按渠道查看上周净收入",
                query_spec=query_spec,
            ),
        ),
        (
            "weekly_revenue_analysis",
            RobotDefinition(
                name="周度净收入归因",
                description="对比上周与上一周净收入变化",
                capability=RobotCapability.ANALYSIS,
                comparison_request=comparison,
            ),
        ),
        (
            "weekly_revenue_report",
            RobotDefinition(
                name="周度经营简报",
                description="生成净收入变化简报",
                capability=RobotCapability.REPORT,
                comparison_request=comparison,
            ),
        ),
    ]
    robot_ids: list[str] = []
    for robot_id, definition in robot_definitions:
        robot = robot_service.create(
            RobotCreateRequest(robot_id=robot_id, definition=definition),
            owner="portal@bi-agent.local",
        )
        lineage_service.record_robot(robot)
        robot_ids.append(robot.robot_id)

    if product_service.list_latest():
        return
    resource_references = [
        ResourceReference(resource_type="semantic_model", resource_id="commerce"),
        ResourceReference(resource_type="metric", resource_id="net_revenue"),
        *(
            ResourceReference(resource_type="robot", resource_id=item)
            for item in robot_ids
        ),
    ]
    if dashboard_id is not None:
        resource_references.append(
            ResourceReference(resource_type="dashboard", resource_id=dashboard_id)
        )
    draft = product_service.create(
        DataProductCreateRequest(
            product_id="commerce_analytics",
            definition=DataProductDefinition(
                name="O2O 生鲜经营分析产品",
                description="组合 O2O 语义模型、核心指标、履约看板和数字 Agent",
                domain="commerce",
                owner="portal@bi-agent.local",
                resources=resource_references,
            ),
        )
    )
    if draft.status is DataProductStatus.DRAFT:
        product = product_service.publish(
            draft.product_id,
            DataProductPublishRequest(published_by="demo"),
        )
        lineage_service.record_data_product(product)


def _ensure_sqlite_parent(database_url: str) -> None:
    prefix = "sqlite:///"
    if not database_url.startswith(prefix):
        return
    database_path = database_url.removeprefix(prefix)
    if database_path == ":memory:":
        return
    from pathlib import Path

    Path(database_path).parent.mkdir(parents=True, exist_ok=True)
